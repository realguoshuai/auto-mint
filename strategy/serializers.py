from rest_framework import serializers
from .models import Strategy, StrategyStock, Signal


class StrategySerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    type_display = serializers.CharField(source='get_type_display', read_only=True)

    class Meta:
        model = Strategy
        fields = '__all__'


class StrategyStockSerializer(serializers.ModelSerializer):
    stock_code = serializers.CharField(source='stock.code', read_only=True)
    stock_name = serializers.CharField(source='stock.name', read_only=True)
    strategy_name = serializers.CharField(source='strategy.name', read_only=True)

    class Meta:
        model = StrategyStock
        fields = '__all__'


class SignalSerializer(serializers.ModelSerializer):
    stock_code = serializers.CharField(source='stock.code', read_only=True)
    stock_name = serializers.CharField(source='stock.name', read_only=True)
    strategy_name = serializers.CharField(source='strategy.name', read_only=True)
    signal_type_display = serializers.CharField(source='get_signal_type_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = Signal
        fields = '__all__'
