from rest_framework import viewsets, filters, status, serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend
from datetime import datetime
from .models import Account, Order, Trade, Position, DailyPnL, ExitRule
from .serializers import (
    AccountSerializer, OrderSerializer, TradeSerializer, 
    PositionSerializer, DailyPnLSerializer, ExitRuleSerializer
)
from .broker import get_broker, reset_broker
from .exits import monitor_account, close_position
from .reconcile import reconcile_account
from .order_sync import sync_order_status
from .risk import is_near_market_close
from .utils import resolve_dry_run
from .notifications import notify
from data.models import Stock
from strategy.models import Signal
from strategy.scanner import scan_all
from strategy.execution import execute_signal
from django.utils import timezone as dj_timezone
import logging

logger = logging.getLogger(__name__)


class AccountViewSet(viewsets.ModelViewSet):
    """交易账户管理"""
    queryset = Account.objects.all()
    serializer_class = AccountSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['broker', 'is_active']
    search_fields = ['name', 'account_id']

    @action(detail=True, methods=['get'])
    def exit_rules(self, request, pk=None):
        """获取账户止损/止盈规则（含账户默认与个股规则）。"""
        account = self.get_object()
        rules = ExitRule.objects.filter(account=account).select_related('stock')
        return Response({
            'default_stop_loss_pct': account.default_stop_loss_pct,
            'default_take_profit_pct': account.default_take_profit_pct,
            'default_trailing_stop_pct': account.default_trailing_stop_pct,
            'default_trailing_activation_pct': account.default_trailing_activation_pct,
            'rules': ExitRuleSerializer(rules, many=True).data,
        })

    @action(detail=True, methods=['post'])
    def set_exit_rule(self, request, pk=None):
        """设置/更新个股风控规则。体：{stock_code, stop_loss_pct?, take_profit_pct?, trailing_stop_pct?, trailing_activation_pct?, enabled?}"""
        account = self.get_object()
        stock_code = request.data.get('stock_code')
        if not stock_code:
            return Response({'code': 400, 'message': '缺少 stock_code'}, status=status.HTTP_400_BAD_REQUEST)
        stock = Stock.objects.filter(code=stock_code).first()
        if not stock:
            return Response({'code': 400, 'message': '股票不存在'}, status=status.HTTP_400_BAD_REQUEST)
        sl = request.data.get('stop_loss_pct')
        tp = request.data.get('take_profit_pct')
        trail = request.data.get('trailing_stop_pct')
        trail_act = request.data.get('trailing_activation_pct')
        rule, _ = ExitRule.objects.update_or_create(
            account=account, stock=stock,
            defaults={
                'stop_loss_pct': sl if sl not in (None, '') else None,
                'take_profit_pct': tp if tp not in (None, '') else None,
                'trailing_stop_pct': trail if trail not in (None, '') else None,
                'trailing_activation_pct': trail_act if trail_act not in (None, '') else None,
                'enabled': request.data.get('enabled', True),
            })
        return Response({'code': 200, 'message': '已保存', 'data': ExitRuleSerializer(rule).data})

    @action(detail=True, methods=['post'])
    def monitor_exit(self, request, pk=None):
        """检查该账户持仓是否触发止损/止盈并自动平仓。在后端进程内执行（共享 mock 内存态）。

        请求体：{dry_run?} —— 演练模式只评估不真卖（默认回退 AUTO_MINT_DRY_RUN）。
        """
        account = self.get_object()
        try:
            dry_run = resolve_dry_run(request)
            actions = monitor_account(account, dry_run=dry_run)
        except Exception as e:
            return Response({'code': 400, 'message': f'监控失败：{e}'}, status=status.HTTP_400_BAD_REQUEST)
        triggered = [a for a in actions if a.get('ok')]
        prefix = '演练：' if dry_run else ''
        return Response({
            'code': 200,
            'message': f'{prefix}检查完成，触发 {len(triggered)} 笔离场',
            'dry_run': dry_run,
            'actions': actions,
        })

    @action(detail=True, methods=['post'])
    def close_position(self, request, pk=None):
        """手动平仓：卖出该标的全部可用持仓。体：{stock_code}"""
        account = self.get_object()
        stock_code = request.data.get('stock_code')
        if not stock_code:
            return Response({'code': 400, 'message': '缺少 stock_code'}, status=status.HTTP_400_BAD_REQUEST)
        ok, msg, order_id = close_position(account, stock_code)
        if not ok:
            return Response({'code': 400, 'message': msg}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'code': 200, 'message': f'已平仓：{msg}', 'order_id': order_id})

    @action(detail=True, methods=['post'])
    def auto_trade(self, request, pk=None):
        """半自动：扫描待执行信号并自动下单（受 auto_execute / 每日上限 / 风控闸门 / 收盘停买约束）。

        底仓 ticking 模型：卖出仅针对账户「昨日可用持仓」，当日买入锁定至次日；
        side 可指定 buy / sell / both（默认 both）。
        """
        account = self.get_object()
        if not account.auto_execute:
            return Response({'code': 400, 'message': '该账户未开启自动交易，请先在账户设置中打开「自动交易」'},
                            status=status.HTTP_400_BAD_REQUEST)
        side = (request.data.get('side') or 'both').lower()
        if side not in ('buy', 'sell', 'both'):
            return Response({'code': 400, 'message': 'side 仅支持 buy / sell / both'},
                            status=status.HTTP_400_BAD_REQUEST)
        today = dj_timezone.localdate()
        # 传入账户：扫描时对卖信号按可用持仓过滤（底仓 ticking 语义）
        scan_all(trade_date=today, save=True, account=account)
        limit = account.max_daily_trades
        done = Order.objects.filter(account=account, created_at__date=today).count()
        results = []
        executed = 0
        dry_run = resolve_dry_run(request)
        sig_filter = {'status': 'pending'}
        if side == 'buy':
            sig_filter['signal_type'] = 'buy'
        elif side == 'sell':
            sig_filter['signal_type'] = 'sell'
        # side == 'both' -> 不过滤 signal_type，买+卖都处理
        for sig in Signal.objects.filter(**sig_filter).select_related('stock', 'strategy'):
            # 临近收盘停止新开仓，但卖出仍可执行（底仓 ticking）
            if sig.signal_type == 'buy' and is_near_market_close():
                results.append({'stock_code': sig.stock.code, 'status': 'skipped', 'message': '临近收盘，停止新开仓'})
                continue
            if limit and done + executed >= limit:
                results.append({'stock_code': sig.stock.code, 'status': 'skipped', 'message': '已达每日上限'})
                continue
            success, payload = execute_signal(sig, account, dry_run=dry_run)
            if success:
                if payload.get('dry_run'):
                    results.append({'stock_code': payload['stock_code'], 'status': 'dry_run',
                                    'message': '演练：未真实报单', 'detail': payload})
                else:
                    executed += 1
                    results.append({'stock_code': payload['stock_code'], 'status': 'executed', 'detail': payload})
            else:
                results.append({'stock_code': sig.stock.code, 'status': 'skipped', 'message': payload.get('message')})
        # 订单全生命周期：把券商侧成交 / 状态回写本地 Order 与 Trade
        sync = sync_order_status(account) if not dry_run else None
        prefix = '演练：' if dry_run else ''
        return Response({'code': 200, 'message': f'{prefix}自动执行 {executed} 笔（其余为演练/跳过）', 'executed': executed,
                         'dry_run': dry_run, 'results': results, 'order_sync': sync})

    @action(detail=True, methods=['post'])
    def reconcile(self, request, pk=None):
        """日终对账：将券商实时持仓/资金同步回数据库（Position / DailyPnL / 资金快照）。"""
        account = self.get_object()
        try:
            report = reconcile_account(account)
            return Response({'code': 200, 'message': '对账完成', 'data': report})
        except Exception as e:
            return Response({'code': 400, 'message': f'对账失败：{e}'}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['get'])
    def summary(self, request, pk=None):
        """获取账户资产汇总（带连接容错，避免未装客户端时 500）"""
        account = self.get_object()
        try:
            broker = get_broker(account.account_id, initial_cash=100000)
            info = broker.get_account_info()
            status_fn = getattr(broker, 'connection_status', None)
            if callable(status_fn):
                cs = status_fn()
                info['connected'] = cs['connected']
                if cs.get('reason'):
                    info['reason'] = cs['reason']
            else:
                info.setdefault('connected', account.broker == 'mock')
            return Response(info)
        except Exception as e:
            return Response({
                'connected': False,
                'message': f'连接失败：{e}',
                'account_id': account.account_id,
                'total_assets': 0.0,
            })

    @action(detail=True, methods=['post'])
    def reset(self, request, pk=None):
        """重置模拟账户"""
        account = self.get_object()
        reset_broker(account.account_id)
        return Response({'message': '账户已重置'})

    @action(detail=True, methods=['post'])
    def panic(self, request, pk=None):
        """紧急停止（kill switch）：撤销该账户全部未成交委托 + 市价清掉全部可用持仓 + 关闭自动交易。

        这是真钱交易的最后保险。默认 REAL（**不受 AUTO_MINT_DRY_RUN 影响**，点了就真撤真平），
        仅当显式传 ?dry_run=true 时只预览不执行，方便先看看会动哪些单/仓。
        """
        account = self.get_object()
        dry_run = bool(request.data.get('dry_run', False))

        broker = get_broker(account_id=account.account_id, broker_type=account.broker)
        # 1) 未成交委托
        open_orders = Order.objects.filter(
            account=account, status__in=['pending', 'submitted', 'partial_filled']
        )
        # 2) 可用持仓（读取券商真实持仓，与下单动作同源）
        try:
            info = broker.get_account_info()
            positions = info.get('positions', []) or []
        except Exception as e:
            logger.warning('紧急停止读取持仓失败 account=%s: %s', account.account_id, e)
            positions = []
        closable = [p for p in positions
                    if int(p.get('available_quantity', p.get('quantity', 0) or 0) or 0) > 0]

        if dry_run:
            return Response({
                'code': 200, 'dry_run': True, 'message': '演练预览：以下将被撤销/平仓',
                'open_orders': [{'id': o.id, 'stock_code': o.stock.code, 'status': o.status} for o in open_orders],
                'closable_positions': [{'stock_code': p.get('stock_code'),
                                       'available': p.get('available_quantity')} for p in closable],
            })

        # —— 真实执行 ——
        cancelled = 0
        for o in open_orders:
            try:
                broker.cancel_order(o.order_id)
            except Exception as e:
                logger.warning('紧急撤单失败 %s: %s', o.order_id, e)
            o.status = 'cancelled'
            o.save(update_fields=['status'])
            cancelled += 1

        close_results = []
        closed = 0
        for p in closable:
            code = p.get('stock_code')
            ok, msg, oid = close_position(account, code)
            close_results.append({'stock_code': code, 'ok': ok, 'message': msg, 'order_id': oid})
            if ok:
                closed += 1

        # 关闭自动交易，避免守护进程继续报单
        was_auto = account.auto_execute
        if was_auto:
            account.auto_execute = False
            account.save(update_fields=['auto_execute'])

        notify('紧急停止已触发',
               f'{account.name}：撤销 {cancelled} 笔委托，平仓 {closed} 个标的，自动交易已关闭',
               level='error', account=account.account_id)
        return Response({
            'code': 200,
            'message': f'紧急停止执行完毕：撤销 {cancelled} 笔 / 平仓 {closed} 个',
            'auto_execute_disabled': was_auto,
            'cancelled': cancelled,
            'closed': closed,
            'close_results': close_results,
        })


class OrderViewSet(viewsets.ModelViewSet):
    """委托订单管理"""
    queryset = Order.objects.all()
    serializer_class = OrderSerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['account', 'stock', 'direction', 'status']
    ordering_fields = ['created_at', 'updated_at']

    def create(self, request, *args, **kwargs):
        """手动下单：先经券商接口，演练模式(dry_run)只模拟不下单、不落库。"""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        account = serializer.validated_data.get('account')
        stock = serializer.validated_data.get('stock')
        direction = serializer.validated_data.get('direction', 'buy')
        price = serializer.validated_data.get('price', 0)
        quantity = serializer.validated_data.get('quantity', 0)
        order_type = serializer.validated_data.get('order_type', 'limit')
        dry_run = resolve_dry_run(request)

        broker = get_broker(account.account_id, initial_cash=100000)
        result = broker.place_order(
            stock_code=stock.code,
            direction=direction,
            price=price,
            quantity=quantity,
            order_type=order_type,
            dry_run=dry_run,
        )

        if not result.get('success'):
            return Response({'code': 400, 'message': result.get('message', '下单失败')},
                            status=status.HTTP_400_BAD_REQUEST)

        # 演练模式：不落库、不真正报单，只回显模拟结果
        if result.get('dry_run'):
            return Response({
                'code': 200,
                'message': f'演练下单成功（未真实报单）：{stock.code} {direction} {quantity}股 @ {price}',
                'dry_run': True,
                'data': {
                    'stock_code': stock.code,
                    'direction': direction,
                    'price': float(price),
                    'quantity': quantity,
                    'order_type': order_type,
                },
            })

        order_id = result.get('order_id') or f"MOCK_{datetime.now().strftime('%Y%m%d%H%M%S')}_{stock.code}"
        order = serializer.save(order_id=order_id, status='submitted')
        return Response(OrderSerializer(order).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        """撤单"""
        order = self.get_object()
        if order.status not in ['pending', 'submitted', 'partial_filled']:
            return Response({'message': '无法撤单'}, status=status.HTTP_400_BAD_REQUEST)

        # 通过券商撤单
        broker = get_broker(order.account.account_id)
        result = broker.cancel_order(order.order_id)

        order.status = 'cancelled'
        order.save()
        return Response({'message': '委托已撤单'})

    @action(detail=False, methods=['post'])
    def batch_cancel(self, request):
        """批量撤单"""
        order_ids = request.data.get('order_ids', [])
        count = 0
        for oid in order_ids:
            order = Order.objects.filter(id=oid, status__in=['pending', 'submitted']).first()
            if order:
                broker = get_broker(order.account.account_id)
                broker.cancel_order(order.order_id)
                order.status = 'cancelled'
                order.save()
                count += 1
        return Response({'message': f'已撤单{count}笔'})


class TradeViewSet(viewsets.ReadOnlyModelViewSet):
    """成交记录"""
    queryset = Trade.objects.all()
    serializer_class = TradeSerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['account', 'stock', 'direction', 'strategy']
    ordering_fields = ['timestamp']

    def get_queryset(self):
        queryset = super().get_queryset()
        start_time = self.request.query_params.get('start_time')
        end_time = self.request.query_params.get('end_time')

        if start_time:
            queryset = queryset.filter(timestamp__gte=start_time)
        if end_time:
            queryset = queryset.filter(timestamp__lte=end_time)

        return queryset

    @action(detail=False, methods=['get'])
    def broker_trades(self, request):
        """获取券商模拟成交记录"""
        account_id = request.query_params.get('account_id', 'mock_001')
        broker = get_broker(account_id)
        trades = broker.get_trades()
        return Response(trades)


class PositionViewSet(viewsets.ModelViewSet):
    """持仓管理"""
    queryset = Position.objects.all()
    serializer_class = PositionSerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['account', 'stock', 'strategy']
    ordering_fields = ['market_value', 'updated_at']

    @action(detail=False, methods=['get'])
    def broker_positions(self, request):
        """获取券商模拟持仓"""
        account_id = request.query_params.get('account_id', 'mock_001')
        broker = get_broker(account_id)
        info = broker.get_account_info()
        return Response(info.get('positions', []))


class ExitRuleViewSet(viewsets.ModelViewSet):
    """止损止盈规则管理"""
    queryset = ExitRule.objects.all().select_related('account', 'stock')
    serializer_class = ExitRuleSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['account', 'stock', 'enabled']


class DailyPnLViewSet(viewsets.ReadOnlyModelViewSet):
    """每日盈亏"""
    queryset = DailyPnL.objects.all()
    serializer_class = DailyPnLSerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['account']
    ordering_fields = ['date']

    @action(detail=False, methods=['get'])
    def summary(self, request):
        """获取盈亏汇总"""
        account_id = request.query_params.get('account')
        if account_id:
            latest = DailyPnL.objects.filter(account_id=account_id).order_by('-date').first()
            if latest:
                serializer = self.get_serializer(latest)
                return Response(serializer.data)
        return Response(None)


