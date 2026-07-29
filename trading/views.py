from rest_framework import viewsets, filters, status, serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend
from datetime import datetime
from .models import Account, Order, Trade, Position, DailyPnL
from .serializers import (
    AccountSerializer, OrderSerializer, TradeSerializer, 
    PositionSerializer, DailyPnLSerializer
)
from .broker import get_broker, reset_broker
from data.models import Stock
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


class OrderViewSet(viewsets.ModelViewSet):
    """委托订单管理"""
    queryset = Order.objects.all()
    serializer_class = OrderSerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['account', 'stock', 'direction', 'status']
    ordering_fields = ['created_at', 'updated_at']

    def perform_create(self, serializer):
        """通过券商接口下单"""
        account = serializer.validated_data.get('account')
        stock = serializer.validated_data.get('stock')
        direction = serializer.validated_data.get('direction', 'buy')
        price = serializer.validated_data.get('price', 0)
        quantity = serializer.validated_data.get('quantity', 0)
        order_type = serializer.validated_data.get('order_type', 'limit')

        broker = get_broker(account.account_id, initial_cash=100000)
        result = broker.place_order(
            stock_code=stock.code,
            direction=direction,
            price=price,
            quantity=quantity,
            order_type=order_type,
        )

        if not result.get('success'):
            raise serializers.ValidationError(result.get('message', '下单失败'))

        order_id = result.get('order_id') or f"MOCK_{datetime.now().strftime('%Y%m%d%H%M%S')}_{stock.code}"
        serializer.save(order_id=order_id, status='submitted')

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


