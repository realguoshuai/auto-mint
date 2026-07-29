import json
import pandas as pd
from rest_framework import viewsets, filters, status
from rest_framework.decorators import action
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend
from django.utils import timezone
from .models import Strategy, StrategyStock, Signal
from .serializers import StrategySerializer, StrategyStockSerializer, SignalSerializer
from .engine import generate_signals, STRATEGY_REGISTRY
from data.models import MinuteBar, Stock
from trading.models import Account, Order
from trading.risk import assess_order
from trading.broker import get_broker


class StrategyViewSet(viewsets.ModelViewSet):
    """策略管理"""
    queryset = Strategy.objects.all()
    serializer_class = StrategySerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['type', 'status', 'is_active']
    search_fields = ['name', 'description']
    ordering_fields = ['name', 'created_at', 'updated_at']

    def perform_create(self, serializer):
        params = self.request.data.get('parameters', '{}')
        if isinstance(params, dict):
            params = json.dumps(params, ensure_ascii=False)
        serializer.save(parameters=params)

    def perform_update(self, serializer):
        params = self.request.data.get('parameters')
        if params is not None:
            if isinstance(params, dict):
                params = json.dumps(params, ensure_ascii=False)
            serializer.save(parameters=params)
        else:
            serializer.save()

    @action(detail=True, methods=['post'])
    def start(self, request, pk=None):
        strategy = self.get_object()
        strategy.status = 'running'
        strategy.save()
        return Response({'message': '策略已启动'})

    @action(detail=True, methods=['post'])
    def stop(self, request, pk=None):
        strategy = self.get_object()
        strategy.status = 'stopped'
        strategy.save()
        return Response({'message': '策略已停止'})

    @action(detail=True, methods=['post'])
    def pause(self, request, pk=None):
        strategy = self.get_object()
        strategy.status = 'paused'
        strategy.save()
        return Response({'message': '策略已暂停'})

    @action(detail=True, methods=['get'])
    def signals(self, request, pk=None):
        """运行策略生成信号"""
        strategy = self.get_object()
        stock_id = request.query_params.get('stock_id')
        limit = int(request.query_params.get('limit', 200))

        # 获取K线数据
        bars_query = MinuteBar.objects.all().order_by('-timestamp')
        if stock_id:
            bars_query = bars_query.filter(stock_id=stock_id)
        else:
            stocks = StrategyStock.objects.filter(strategy=strategy)
            stock_ids = stocks.values_list('stock_id', flat=True)
            if not stock_ids.exists():
                return Response({'message': '策略未关联股票', 'signals': []})
            bars_query = bars_query.filter(stock_id__in=stock_ids)

        bars = bars_query[:limit * 5]
        if not bars.exists():
            return Response({'message': '无K线数据', 'signals': []})

        df = pd.DataFrame(list(bars.values('stock_id', 'timestamp', 'open', 'high', 'low', 'close', 'volume')))
        df = df.sort_values('timestamp').reset_index(drop=True)

        # 解析策略参数
        params = {}
        try:
            params = json.loads(strategy.parameters) if isinstance(strategy.parameters, str) else strategy.parameters
        except (json.JSONDecodeError, TypeError):
            pass

        # 生成信号
        signals = generate_signals(strategy.type, df, params)

        # 保存信号到数据库
        saved = []
        for sig in signals:
            stock_code = None
            if stock_id:
                stock = Stock.objects.filter(id=stock_id).first()
                stock_code = stock.code if stock else None
            else:
                row_idx = df[df['timestamp'] == sig['timestamp']].index
                if len(row_idx) > 0:
                    stk_id = df.iloc[row_idx[0]]['stock_id']
                    stock = Stock.objects.filter(id=stk_id).first()
                    stock_code = stock.code if stock else None

            if stock_code:
                stock_obj = Stock.objects.filter(code=stock_code).first()
                if stock_obj:
                    signal, created = Signal.objects.get_or_create(
                        strategy=strategy,
                        stock=stock_obj,
                        timestamp=sig['timestamp'],
                        defaults={
                            'signal_type': sig['type'],
                            'price': sig['price'],
                            'strength': sig.get('strength', 1.0),
                        }
                    )
                    saved.append(SignalSerializer(signal).data)

        return Response({
            'strategy': strategy.name,
            'strategy_type': strategy.type,
            'total_signals': len(signals),
            'signals': saved[:50],
        })

    @action(detail=False, methods=['get'])
    def types(self, request):
        """获取可用的策略类型"""
        return Response({
            'types': [
                {'key': k, 'name': v.__name__}
                for k, v in STRATEGY_REGISTRY.items()
            ]
        })


class StrategyStockViewSet(viewsets.ModelViewSet):
    """策略关联股票"""
    queryset = StrategyStock.objects.all()
    serializer_class = StrategyStockSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['strategy', 'stock']


class SignalViewSet(viewsets.ReadOnlyModelViewSet):
    """交易信号"""
    queryset = Signal.objects.all()
    serializer_class = SignalSerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['strategy', 'stock', 'signal_type', 'is_executed', 'status']
    ordering_fields = ['timestamp', 'strength']

    def get_queryset(self):
        queryset = super().get_queryset()
        start_time = self.request.query_params.get('start_time')
        end_time = self.request.query_params.get('end_time')

        if start_time:
            queryset = queryset.filter(timestamp__gte=start_time)
        if end_time:
            queryset = queryset.filter(timestamp__lte=end_time)

        return queryset

    @action(detail=False, methods=['post'])
    def scan(self, request):
        """触发一次信号扫描（实时拉当日分钟K -> 生成待执行信号）"""
        from strategy.scanner import scan_all
        from django.utils import timezone
        summary = scan_all(trade_date=timezone.localdate(), save=True)
        total_created = sum(s.get('created', 0) for s in summary)
        return Response({
            'code': 200,
            'message': f'扫描完成，新增 {total_created} 条信号',
            'summary': summary,
        })

    @action(detail=True, methods=['post'])
    def execute(self, request, pk=None):
        """从信号一键下单（半自动：先风控，再调券商实盘/Mock）。

        请求体：{account_id?, quantity?, price?}
        """
        signal = self.get_object()
        if signal.status == 'executed':
            return Response({'code': 400, 'message': '该信号已执行'}, status=status.HTTP_400_BAD_REQUEST)
        if signal.signal_type not in ('buy', 'sell'):
            return Response({'code': 400, 'message': '该信号类型不可下单'}, status=status.HTTP_400_BAD_REQUEST)

        # 选定执行账户：优先参数，否则首个启用账户，再退化 mock_001
        account_id = request.data.get('account_id')
        if account_id:
            account = Account.objects.filter(account_id=account_id).first()
        else:
            account = Account.objects.filter(is_active=True).first()
        if not account:
            account = Account.objects.filter(account_id='mock_001').first()
        if not account:
            return Response({'code': 400, 'message': '无可用交易账户，请先在账户中心添加'},
                            status=status.HTTP_400_BAD_REQUEST)

        stock_code = signal.stock.code
        direction = signal.signal_type
        price = request.data.get('price') or float(signal.price)
        quantity = request.data.get('quantity')

        # 风控校验
        ok, reason, qty = assess_order(account, stock_code, direction, price, quantity)
        if not ok:
            return Response({'code': 400, 'message': f'风控未通过：{reason}'},
                            status=status.HTTP_400_BAD_REQUEST)

        # 下单
        broker = get_broker(account_id=account.account_id, broker_type=account.broker)
        result = broker.place_order(stock_code, direction, float(price), qty)
        if not result.get('success'):
            return Response({'code': 400, 'message': f'下单失败：{result.get("message", "未知错误")}'},
                            status=status.HTTP_400_BAD_REQUEST)

        # 落库委托记录
        order_data = result.get('order', {})
        order = Order.objects.create(
            account=account,
            stock=signal.stock,
            strategy=signal.strategy,
            order_id=str(result.get('order_id') or order_data.get('order_id')),
            order_type='limit',
            direction=direction,
            price=price,
            quantity=qty,
            status='submitted',
        )

        # 标记信号已执行
        signal.status = 'executed'
        signal.is_executed = True
        signal.executed_at = timezone.now()
        signal.account = account
        signal.order_id = order.order_id
        signal.executed_price = price
        signal.executed_quantity = qty
        signal.save()

        return Response({
            'code': 200,
            'message': '下单成功',
            'data': {
                'order_id': order.order_id,
                'stock_code': stock_code,
                'direction': direction,
                'price': float(price),
                'quantity': qty,
                'account': account.name,
                'signal_id': signal.id,
            },
        })

    @action(detail=True, methods=['post'])
    def ignore(self, request, pk=None):
        """忽略信号（不执行）。"""
        signal = self.get_object()
        if signal.status == 'executed':
            return Response({'code': 400, 'message': '该信号已执行'}, status=status.HTTP_400_BAD_REQUEST)
        signal.status = 'ignored'
        signal.save()
        return Response({'code': 200, 'message': '已忽略'})