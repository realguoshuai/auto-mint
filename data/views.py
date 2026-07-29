from rest_framework import viewsets, filters, status
from rest_framework.decorators import action
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend
from .models import Stock, MinuteBar, DailyBar, RealtimeQuote
from .serializers import StockSerializer, MinuteBarSerializer, DailyBarSerializer, RealtimeQuoteSerializer


class StockViewSet(viewsets.ModelViewSet):
    """股票信息"""
    queryset = Stock.objects.all()
    serializer_class = StockSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['exchange', 'industry', 'status']
    search_fields = ['code', 'name']
    ordering_fields = ['code', 'name', 'created_at']

    @action(detail=False, methods=['post'])
    def sync_data(self, request):
        """触发数据采集。

        body 示例:
          {"action": "stocks"}                                   同步股票列表
          {"action": "daily", "codes": ["000001"], "days": 250}  拉日K
          {"action": "minute", "codes": ["000001"], "period": "1"} 拉分钟K
          {"action": "realtime", "codes": ["000001"]}            实时行情快照
        """
        from . import fetcher
        act = request.data.get('action')
        codes = request.data.get('codes') or []
        try:
            if act == 'stocks':
                created, updated = fetcher.sync_stock_list()
                return Response({'success': True, 'created': created, 'updated': updated})
            if act == 'daily':
                if not codes:
                    return Response({'success': False, 'message': 'codes 不能为空'},
                                    status=status.HTTP_400_BAD_REQUEST)
                result = fetcher.fetch_daily_bars(codes, days=int(request.data.get('days', 250)))
                return Response({'success': True, 'result': result})
            if act == 'minute':
                if not codes:
                    return Response({'success': False, 'message': 'codes 不能为空'},
                                    status=status.HTTP_400_BAD_REQUEST)
                result = fetcher.fetch_minute_bars(codes, period=str(request.data.get('period', '1')))
                return Response({'success': True, 'result': result})
            if act == 'realtime':
                n = fetcher.fetch_realtime_quotes(codes or None)
                return Response({'success': True, 'count': n})
            return Response({'success': False, 'message': f'未知 action: {act}'},
                            status=status.HTTP_400_BAD_REQUEST)
        except RuntimeError as e:  # akshare 未安装等可预期错误
            return Response({'success': False, 'message': str(e)},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)


class MinuteBarViewSet(viewsets.ReadOnlyModelViewSet):
    """分钟K线数据"""
    queryset = MinuteBar.objects.all()
    serializer_class = MinuteBarSerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['stock', 'timestamp']
    ordering_fields = ['timestamp']

    def get_queryset(self):
        queryset = super().get_queryset()
        stock_code = self.request.query_params.get('stock_code')
        start_time = self.request.query_params.get('start_time')
        end_time = self.request.query_params.get('end_time')

        if stock_code:
            queryset = queryset.filter(stock__code=stock_code)
        if start_time:
            queryset = queryset.filter(timestamp__gte=start_time)
        if end_time:
            queryset = queryset.filter(timestamp__lte=end_time)

        return queryset


class DailyBarViewSet(viewsets.ReadOnlyModelViewSet):
    """日K线数据"""
    queryset = DailyBar.objects.all()
    serializer_class = DailyBarSerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['stock', 'date']
    ordering_fields = ['date']

    def get_queryset(self):
        queryset = super().get_queryset()
        stock_code = self.request.query_params.get('stock_code')
        start_date = self.request.query_params.get('start_date')
        end_date = self.request.query_params.get('end_date')

        if stock_code:
            queryset = queryset.filter(stock__code=stock_code)
        if start_date:
            queryset = queryset.filter(date__gte=start_date)
        if end_date:
            queryset = queryset.filter(date__lte=end_date)

        return queryset


class RealtimeQuoteViewSet(viewsets.ReadOnlyModelViewSet):
    """实时行情"""
    queryset = RealtimeQuote.objects.all()
    serializer_class = RealtimeQuoteSerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['stock']
    ordering_fields = ['timestamp']

    @action(detail=False, methods=['get'])
    def latest(self, request):
        """获取最新行情"""
        stock_code = request.query_params.get('stock_code')
        if stock_code:
            latest_quote = RealtimeQuote.objects.filter(stock__code=stock_code).first()
            if latest_quote:
                serializer = self.get_serializer(latest_quote)
                return Response(serializer.data)
        return Response(None)
