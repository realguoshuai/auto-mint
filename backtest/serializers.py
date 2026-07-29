from rest_framework import serializers
from .models import Backtest, BacktestTrade, BacktestEquity, BacktestPosition


class BacktestSerializer(serializers.ModelSerializer):
    strategy_name = serializers.CharField(source='strategy.name', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = Backtest
        fields = '__all__'


class BacktestTradeSerializer(serializers.ModelSerializer):
    stock_code = serializers.CharField(source='stock.code', read_only=True)
    stock_name = serializers.CharField(source='stock.name', read_only=True)
    direction_display = serializers.CharField(source='get_direction_display', read_only=True)

    class Meta:
        model = BacktestTrade
        fields = '__all__'


class BacktestEquitySerializer(serializers.ModelSerializer):
    class Meta:
        model = BacktestEquity
        fields = '__all__'


class BacktestPositionSerializer(serializers.ModelSerializer):
    stock_code = serializers.CharField(source='stock.code', read_only=True)
    stock_name = serializers.CharField(source='stock.name', read_only=True)

    class Meta:
        model = BacktestPosition
        fields = '__all__'
