from rest_framework import serializers
from .models import Account, Order, Trade, Position, DailyPnL, ExitRule


class AccountSerializer(serializers.ModelSerializer):
    broker_display = serializers.CharField(source='get_broker_display', read_only=True)

    class Meta:
        model = Account
        fields = '__all__'
        extra_kwargs = {
            'api_key': {'write_only': True},
            'api_secret': {'write_only': True},
        }


class OrderSerializer(serializers.ModelSerializer):
    stock_code = serializers.CharField(source='stock.code', read_only=True)
    stock_name = serializers.CharField(source='stock.name', read_only=True)
    account_name = serializers.CharField(source='account.name', read_only=True)
    strategy_name = serializers.CharField(source='strategy.name', read_only=True)
    direction_display = serializers.CharField(source='get_direction_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = Order
        fields = '__all__'
        # order_id / status 由后端下单逻辑生成，前端不需要传
        extra_kwargs = {
            'order_id': {'required': False, 'allow_blank': True},
            'status': {'required': False},
        }


class TradeSerializer(serializers.ModelSerializer):
    stock_code = serializers.CharField(source='stock.code', read_only=True)
    stock_name = serializers.CharField(source='stock.name', read_only=True)
    account_name = serializers.CharField(source='account.name', read_only=True)
    direction_display = serializers.CharField(source='get_direction_display', read_only=True)

    class Meta:
        model = Trade
        fields = '__all__'


class PositionSerializer(serializers.ModelSerializer):
    stock_code = serializers.CharField(source='stock.code', read_only=True)
    stock_name = serializers.CharField(source='stock.name', read_only=True)
    account_name = serializers.CharField(source='account.name', read_only=True)
    strategy_name = serializers.CharField(source='strategy.name', read_only=True)

    class Meta:
        model = Position
        fields = '__all__'


class DailyPnLSerializer(serializers.ModelSerializer):
    account_name = serializers.CharField(source='account.name', read_only=True)

    class Meta:
        model = DailyPnL
        fields = '__all__'


class ExitRuleSerializer(serializers.ModelSerializer):
    stock_code = serializers.CharField(source='stock.code', read_only=True)
    stock_name = serializers.CharField(source='stock.name', read_only=True)

    class Meta:
        model = ExitRule
        fields = '__all__'
