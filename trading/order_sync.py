"""订单全生命周期同步（订单全生命周期视图 - ②）。

下单后 Order 停留在 submitted，成交发生在券商侧（真实异步）。本模块负责
把券商侧的订单状态与成交回写本地：
  - 从 broker 拉取订单 / 成交
  - 更新 Order 状态机：submitted → partial_filled → filled / cancelled
  - 落库 Trade（按 trade_id 幂等，按 order_id 关联 Order）

设计要点：broker 的异步成交线程只改自身内存；本函数由主线程
（管理命令 / auto_trade loop / 视图 / 定时任务）调用，避免多线程并发写 DB。
"""
import logging
from datetime import datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

from .models import Order, Trade
from .broker import get_broker
from .notifications import notify
from data.models import Stock

logger = logging.getLogger(__name__)

# broker 状态 -> 本地 Order 状态
_STATUS_MAP = {
    'submitted': 'submitted',
    'pending': 'submitted',
    'partial': 'partial_filled',
    'partially_filled': 'partial_filled',
    'filled': 'filled',
    'cancelled': 'cancelled',
    'canceled': 'cancelled',
    'rejected': 'rejected',
    'failed': 'failed',
}


def cancel_timed_out_orders(account, broker=None, timeout_seconds=None, dry_run=None):
    """对超时未成交的限价委托自动撤单，防止长期挂单冻结资金/可用持仓。

    :return: 撤单成功笔数
    """
    if timeout_seconds is None:
        timeout_seconds = int(getattr(settings, 'ORDER_TIMEOUT_SECONDS', 180) or 0)
    if timeout_seconds <= 0:
        return 0

    if dry_run is None:
        effective_dry_run = bool(getattr(settings, 'AUTO_MINT_DRY_RUN', True)) and account.broker != 'mock'
    else:
        effective_dry_run = bool(dry_run) and account.broker != 'mock'

    cutoff = timezone.now() - timedelta(seconds=timeout_seconds)
    expired = list(
        Order.objects.filter(
            account=account,
            order_type='limit',
            status__in=['submitted', 'partial_filled'],
            created_at__lte=cutoff,
        ).select_related('stock')
    )
    if not expired:
        return 0

    if effective_dry_run:
        logger.info('[DRY-RUN] 检测到 %d 笔超时委托（未真实撤单）account=%s', len(expired), account.account_id)
        return 0

    broker = broker or get_broker(account_id=account.account_id, broker_type=account.broker)
    cancelled = 0
    for order in expired:
        try:
            res = broker.cancel_order(order.order_id)
        except Exception as e:
            logger.warning('超时撤单异常 order=%s: %s', order.order_id, e)
            continue
        if res and res.get('success'):
            order.status = 'cancelled'
            order.error_message = f'超过 {timeout_seconds}s 未完全成交，已自动撤单'
            order.save(update_fields=['status', 'error_message', 'updated_at'])
            cancelled += 1
            notify(
                '委托超时自动撤单',
                f'{order.stock.code}({order.direction}) 单号 {order.order_id} 超时 {timeout_seconds}s 已撤单',
                level='warning',
                account=account.account_id,
            )
        else:
            msg = res.get('message', '未知原因') if isinstance(res, dict) else str(res)
            logger.warning('超时撤单未成功 order=%s: %s', order.order_id, msg)
    return cancelled


def sync_order_status(account, timeout_seconds=None, dry_run=None):
    """将券商侧订单 / 成交同步回本地 DB，并清理超时未成交限价委托。返回统计 dict。

    幂等：重复调用安全（Trade 按 trade_id upsert，Order 按 order_id 更新）。
    """
    broker = get_broker(account_id=account.account_id, broker_type=account.broker)

    orders = broker.get_orders() or []
    trades = broker.get_trades() or []

    # 1) 落成交（先落 Trade，再据此反算 Order 成交字段）
    trades_synced = 0
    for t in trades:
        oid = str(t.get('order_id') or '')
        order = Order.objects.filter(account=account, order_id=oid).first() if oid else None
        code = t.get('stock_code')
        stock = Stock.objects.filter(code=code).first()
        if not stock:
            continue
        trade_id = str(t.get('trade_id') or f"{oid}_{t.get('timestamp')}")
        ts = t.get('timestamp') or timezone.now()
        # broker 可能返回 naive datetime（mock / 部分真实接口），USE_TZ 开启时补时区
        if isinstance(ts, datetime) and timezone.is_naive(ts) and getattr(settings, 'USE_TZ', False):
            ts = timezone.make_aware(ts, timezone.get_current_timezone())
        Trade.objects.update_or_create(
            trade_id=trade_id,
            defaults={
                'order': order,
                'account': account,
                'stock': stock,
                'strategy': order.strategy if order else None,
                'direction': t.get('direction', 'buy'),
                'price': Decimal(str(t.get('price', 0) or 0)),
                'quantity': int(t.get('quantity', 0) or 0),
                'amount': Decimal(str(t.get('amount', 0) or 0)),
                'commission': Decimal(str(t.get('commission', 0) or 0)),
                'stamp_duty': Decimal(str(t.get('stamp_duty', 0) or 0)),
                'timestamp': ts,
            },
        )
        trades_synced += 1

    # 2) 反算并更新每个有成交的 Order
    orders_updated = 0
    seen_orders = set()
    for t in trades:
        oid = str(t.get('order_id') or '')
        if oid in seen_orders:
            continue
        seen_orders.add(oid)
        order = Order.objects.filter(account=account, order_id=oid).first()
        if not order:
            continue
        agg = order.trades.aggregate(q=Sum('quantity'), a=Sum('amount'))
        fq = int(agg['q'] or 0)
        if fq <= 0:
            continue
        famt = agg['a'] or Decimal('0')
        order.filled_quantity = fq
        order.filled_amount = famt
        order.avg_price = (famt / Decimal(fq)) if fq else Decimal('0')
        if order.quantity and fq >= order.quantity:
            order.status = 'filled'
        else:
            order.status = 'partial_filled'
        order.save(update_fields=['filled_quantity', 'filled_amount', 'avg_price', 'status', 'updated_at'])
        orders_updated += 1

    # 3) 同步无成交订单的状态（如已撤单、已拒）
    for bo in orders:
        oid = str(bo.get('order_id') or '')
        order = Order.objects.filter(account=account, order_id=oid).first()
        if not order or order.trades.exists():
            continue  # 已由成交反算
        st = _STATUS_MAP.get(str(bo.get('status', '')).lower())
        if st and st != order.status:
            order.status = st
            order.save(update_fields=['status', 'updated_at'])

    timed_out = cancel_timed_out_orders(
        account, broker=broker, timeout_seconds=timeout_seconds, dry_run=dry_run
    )

    return {
        'orders_checked': len(orders),
        'trades_synced': trades_synced,
        'orders_updated': orders_updated,
        'orders_timed_out': timed_out,
    }
