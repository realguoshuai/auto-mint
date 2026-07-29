"""日终对账（broker 持仓/资金 -> 数据库快照）。

reconcile_account(account): 读取券商实时账户 -> 同步持仓到 Position 表 ->
写入资金快照到 Account.cash/available_cash -> 写入/更新当日 DailyPnL。

设计要点：
  - 持仓真相以 broker.get_account_info()['positions'] 为准（与风控离场层一致），
    DB 的 Position 表在此作为「对账后的快照」，用于历史盈亏 / 前端展示，
    不反控实时交易动作。
  - 券商已不再持有的 DB 持仓直接删除（保持「当前持仓」语义）；历史成交在 Trade / DailyPnL。
  - mock 券商是进程内存态，进程重启会清空；对账写入的 Account.cash 快照可在重启后保留，
    summary 在不连 broker 时回退展示该快照。
"""
import logging
from decimal import Decimal
from django.db.models import Sum
from django.utils import timezone
from .models import Account, Position, DailyPnL
from .broker import get_broker
from data.models import Stock

logger = logging.getLogger(__name__)


def reconcile_account(account):
    """将券商实时持仓/资金同步回数据库。返回对账报告 dict。"""
    broker = get_broker(account_id=account.account_id, broker_type=account.broker)
    info = broker.get_account_info()
    broker_positions = {p['stock_code']: p for p in (info.get('positions') or [])}
    today = timezone.localdate()

    # 1) 持仓 upsert
    upserted = 0
    held_codes = set()
    for code, p in broker_positions.items():
        stock = Stock.objects.filter(code=code).first()
        if not stock:
            continue
        qty = int(p.get('quantity') or 0)
        avail = int(p.get('available_quantity', p.get('quantity', 0)) or 0)
        avg = Decimal(str(p.get('avg_cost') or 0))
        cur = Decimal(str(p.get('current_price') or 0))
        mv = qty * cur
        cost = avg * qty
        pnl = mv - cost
        pnl_pct = (pnl / cost * Decimal('100')) if cost else Decimal('0')
        Position.objects.update_or_create(
            account=account, stock=stock,
            defaults={
                'quantity': qty,
                'available_quantity': avail,
                'avg_cost': avg,
                'current_price': cur,
                'market_value': mv,
                'unrealized_pnl': pnl,
                'unrealized_pnl_pct': pnl_pct,
            })
        upserted += 1
        held_codes.add(code)

    # 2) 清掉已不再持有的 DB 持仓
    closed = 0
    for pos in Position.objects.filter(account=account).exclude(stock__code__in=held_codes):
        pos.delete()
        closed += 1

    # 3) 资金快照
    cash = Decimal(str(info.get('cash') or 0))
    avail_cash = Decimal(str(info.get('available_cash', cash) or 0))
    market_value = sum((Decimal(str(p.get('current_price') or 0)) * int(p.get('quantity') or 0))
                       for p in broker_positions.values())
    total_assets = cash + market_value
    Account.objects.filter(pk=account.pk).update(cash=cash, available_cash=avail_cash)
    account.cash = cash
    account.available_cash = avail_cash

    # 4) 当日盈亏
    prev = DailyPnL.objects.filter(account=account, date__lt=today).order_by('-date').first()
    prev_total = prev.total_assets if prev else cash
    daily_pnl = total_assets - prev_total
    prior_cum = DailyPnL.objects.filter(account=account).exclude(date=today).aggregate(s=Sum('daily_pnl'))['s'] or Decimal('0')
    cumulative_pnl = prior_cum + daily_pnl
    DailyPnL.objects.update_or_create(
        account=account, date=today,
        defaults={
            'total_assets': total_assets,
            'cash': cash,
            'market_value': market_value,
            'daily_pnl': daily_pnl,
            'daily_pnl_pct': (daily_pnl / prev_total * Decimal('100')) if prev_total else Decimal('0'),
            'cumulative_pnl': cumulative_pnl,
        })

    logger.info('对账完成 %s: 持仓%d 清仓%d 总资产%.2f 当日盈亏%.2f',
                account.name, upserted, closed, total_assets, daily_pnl)
    return {
        'positions_upserted': upserted,
        'positions_closed': closed,
        'cash': float(cash),
        'available_cash': float(avail_cash),
        'market_value': float(market_value),
        'total_assets': float(total_assets),
        'daily_pnl': float(daily_pnl),
    }
