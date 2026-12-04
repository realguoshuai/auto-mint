import json
import pandas as pd
from datetime import datetime
from decimal import Decimal
from rest_framework import viewsets, filters, status
from rest_framework.decorators import action
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend
from .models import Backtest, BacktestTrade, BacktestEquity, BacktestPosition
from .serializers import (
    BacktestSerializer, BacktestTradeSerializer, 
    BacktestEquitySerializer, BacktestPositionSerializer
)
from .engine import run_backtest, MultiStockBacktest
from data.models import MinuteBar, Stock
from strategy.models import Strategy


class BacktestViewSet(viewsets.ModelViewSet):
    """回测管理"""
    queryset = Backtest.objects.all()
    serializer_class = BacktestSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['strategy', 'status']
    search_fields = ['name']
    ordering_fields = ['created_at', 'start_date', 'end_date', 'total_return']

    def perform_create(self, serializer):
        backtest = serializer.save()
        # 自动运行回测
        self._execute_backtest(backtest)

    @action(detail=True, methods=['post'])
    def run(self, request, pk=None):
        backtest = self.get_object()
        return self._execute_backtest(backtest)

    @action(detail=True, methods=['get'])
    def trades(self, request, pk=None):
        backtest = self.get_object()
        trades = backtest.trades.all()
        serializer = BacktestTradeSerializer(trades, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['get'])
    def equity(self, request, pk=None):
        backtest = self.get_object()
        equity = backtest.equity.all()
        serializer = BacktestEquitySerializer(equity, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['get'])
    def positions(self, request, pk=None):
        backtest = self.get_object()
        positions = backtest.positions.all()
        serializer = BacktestPositionSerializer(positions, many=True)
        return Response(serializer.data)

    def _execute_backtest(self, backtest):
        """执行回测并保存结果"""
        backtest.status = 'running'
        backtest.save()

        try:
            # 获取策略参数
            strategy = backtest.strategy
            params = {}
            try:
                params = json.loads(strategy.parameters) if isinstance(strategy.parameters, str) else strategy.parameters
            except (json.JSONDecodeError, TypeError):
                pass

            # 获取K线数据
            bars = MinuteBar.objects.filter(
                timestamp__gte=backtest.start_date,
                timestamp__lte=backtest.end_date,
            ).select_related('stock').order_by('timestamp')

            if not bars.exists():
                backtest.status = 'failed'
                backtest.error_message = '回测区间内无K线数据'
                backtest.save()
                return Response({'message': '无K线数据'}, status=status.HTTP_400_BAD_REQUEST)

            df = pd.DataFrame(list(bars.values(
                'stock__code', 'timestamp', 'open', 'high', 'low', 'close', 'volume'
            )))
            df.columns = ['stock_code', 'timestamp', 'open', 'high', 'low', 'close', 'volume']
            df = df.sort_values('timestamp').reset_index(drop=True)

            # 风控配置：对齐实盘组合级风控；从策略参数 risk 键读取，缺省仅启用硬规则
            risk_config = {}
            try:
                risk_config = (params or {}).get('risk', {}) or {}
            except Exception:
                risk_config = {}
            # 费率配置：印花税率/过户费率从策略参数 fees 键读取，缺省为现行 A股标准
            fees = {}
            try:
                fees = (params or {}).get('fees', {}) or {}
            except Exception:
                fees = {}
            stamp_duty_rate = float(fees.get('stamp_duty_rate', 0.0005))
            transfer_fee_rate = float(fees.get('transfer_fee_rate', 0.0001))

            # 执行回测
            result = run_backtest(
                strategy_type=strategy.type,
                df=df,
                params=params,
                initial_capital=float(backtest.initial_capital),
                commission_rate=float(backtest.commission_rate),
                slippage_rate=float(backtest.slippage_rate),
                risk_config=risk_config or None,
                stamp_duty_rate=stamp_duty_rate,
                transfer_fee_rate=transfer_fee_rate,
            )

            if result is None:
                backtest.status = 'failed'
                backtest.error_message = '回测未能产生结果（数据不足或策略无交易信号）'
                backtest.save()
                return Response({'message': '回测无结果'}, status=status.HTTP_400_BAD_REQUEST)

            # 保存回测结果
            backtest.final_capital = result['final_capital']
            backtest.total_return = result['total_return']
            backtest.annual_return = result.get('annual_return', 0)
            backtest.sharpe_ratio = result['sharpe_ratio']
            backtest.max_drawdown = result['max_drawdown']
            backtest.win_rate = result['win_rate']
            backtest.profit_loss_ratio = result['profit_loss_ratio']
            backtest.total_trades = result['total_trades']
            backtest.status = 'completed'
            backtest.error_message = ''
            backtest.completed_at = datetime.now()
            backtest.save()

            # 保存交易记录（批量写入避免 N+1）
            backtest.trades.all().delete()
            stock_map = {s.code: s for s in Stock.objects.all()}
            trade_objs = []
            for t in result.get('trades', []):
                stock = stock_map.get(t.get('stock_code', ''))
                if stock:
                    trade_objs.append(BacktestTrade(
                        backtest=backtest,
                        stock=stock,
                        direction=t['direction'],
                        price=t['price'],
                        quantity=t['quantity'],
                        amount=t['amount'],
                        commission=t.get('commission', 0),
                        stamp_duty=t.get('stamp_duty', 0),
                        timestamp=t['timestamp'],
                        profit_loss=t.get('profit_loss', 0),
                        profit_loss_pct=t.get('profit_loss_pct', 0),
                    ))
            if trade_objs:
                BacktestTrade.objects.bulk_create(trade_objs, batch_size=500)

            # 保存资金曲线（唯一时间戳 + 批量写入）
            backtest.equity.all().delete()
            equity_objs = [
                BacktestEquity(
                    backtest=backtest,
                    timestamp=e['timestamp'],
                    equity=e['equity'],
                    cash=e['cash'],
                    market_value=e.get('market_value', 0),
                    drawdown=e.get('drawdown', 0),
                )
                for e in result.get('equity_curve', [])
            ]
            if equity_objs:
                BacktestEquity.objects.bulk_create(equity_objs, batch_size=500)

            return Response({
                'message': '回测完成',
                'result': {
                    'initial_capital': float(backtest.initial_capital),
                    'final_capital': result['final_capital'],
                    'total_return': result['total_return'],
                    'annual_return': result.get('annual_return', 0),
                    'sharpe_ratio': result['sharpe_ratio'],
                    'sortino_ratio': result.get('sortino_ratio', 0),
                    'calmar_ratio': result.get('calmar_ratio', 0),
                    'max_drawdown': result['max_drawdown'],
                    'win_rate': result['win_rate'],
                    'profit_loss_ratio': result['profit_loss_ratio'],
                    'total_trades': result['total_trades'],
                    'total_commission': result.get('total_commission', 0),
                    'total_stamp_duty': result.get('total_stamp_duty', 0),
                    'total_transfer': result.get('total_transfer', 0),
                }
            })

        except Exception as e:
            backtest.status = 'failed'
            backtest.error_message = str(e)
            backtest.save()
            return Response({'message': f'回测失败: {str(e)}'},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class BacktestTradeViewSet(viewsets.ReadOnlyModelViewSet):
    """回测交易记录"""
    queryset = BacktestTrade.objects.all()
    serializer_class = BacktestTradeSerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['backtest', 'stock', 'direction']
    ordering_fields = ['timestamp']


class BacktestEquityViewSet(viewsets.ReadOnlyModelViewSet):
    """回测资金曲线"""
    queryset = BacktestEquity.objects.all()
    serializer_class = BacktestEquitySerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['backtest']
    ordering_fields = ['timestamp']


class BacktestPositionViewSet(viewsets.ReadOnlyModelViewSet):
    """回测持仓记录"""
    queryset = BacktestPosition.objects.all()
    serializer_class = BacktestPositionSerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['backtest', 'stock']
    ordering_fields = ['timestamp']