"""信号下单执行（半自动工作流的核心动作）。

execute_signal(signal, account, ...): 先跑风控闸门 assess_order，通过后再调券商下单，
落 Order 并标记 Signal 已执行。被「手动执行」视图与「自动交易」命令/动作共同复用，
保证两条路径的下单逻辑、风控口径完全一致。
"""
import logging
from django.utils import timezone
from .models import Signal
from trading.models import Account, Order
from trading.risk import assess_order
from trading.broker import get_broker

logger = logging.getLogger(__name__)


def execute_signal(signal, account, price=None, quantity=None, max_positions=None):
    """从信号下单（半自动：先风控，再调券商）。

    :return: (success: bool, payload: dict)
        success=True 时 payload 含 order_id/stock_code/direction/price/quantity/account/signal_id
        success=False 时 payload 含 {code, message}
    """
    if signal.status == 'executed':
        return False, {'code': 400, 'message': '该信号已执行'}
    if signal.signal_type not in ('buy', 'sell'):
        return False, {'code': 400, 'message': '该信号类型不可下单'}

    stock_code = signal.stock.code
    direction = signal.signal_type
    price = price if price is not None else float(signal.price)
    quantity = quantity

    mp = max_positions if max_positions is not None else account.max_positions
    ok, reason, qty = assess_order(account, stock_code, direction, price, quantity, max_positions=mp)
    if not ok:
        return False, {'code': 400, 'message': f'风控未通过：{reason}'}

    broker = get_broker(account_id=account.account_id, broker_type=account.broker)
    result = broker.place_order(stock_code, direction, float(price), qty)
    if not result.get('success'):
        return False, {'code': 400, 'message': f'下单失败：{result.get("message", "未知错误")}'}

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

    signal.status = 'executed'
    signal.is_executed = True
    signal.executed_at = timezone.now()
    signal.account = account
    signal.order_id = order.order_id
    signal.executed_price = price
    signal.executed_quantity = qty
    signal.save()

    logger.info('信号执行: %s %s %s股 @ %.2f (账户 %s)', direction, stock_code, qty, price, account.name)
    return True, {
        'order_id': order.order_id,
        'stock_code': stock_code,
        'direction': direction,
        'price': float(price),
        'quantity': qty,
        'account': account.name,
        'signal_id': signal.id,
    }
