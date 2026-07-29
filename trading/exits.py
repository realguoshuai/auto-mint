"""止损/止盈/移动止盈自动平仓（半自动工作流的风控离场层）。

monitor_account(account): 读取券商实时持仓 -> 解析规则 -> 触发卖出。
  - 止损：现价 <= 成本价 * (1 - 止损%) -> 卖出可用数量（砍仓）
  - 止盈：现价 >= 成本价 * (1 + 止盈%) -> 卖出可用数量（锁利）
  - 移动止盈：盈利达激活%后启动跟踪，价格从峰值回撤%即卖出（锁住已有利润）
  - 复用 trading.risk.assess_order 做 T+1 / 手数 / 资金硬性校验
  - 仅对「可用持仓 > 0」的标的下单，当日买入受 T+1 限制无法卖出

设计要点：
  - 持仓真相以 broker.get_account_info()['positions'] 为准（mock 为内存态、
    实盘由券商客户端提供），不依赖 DB Position 表，避免与下单动作状态脱节。
  - 移动止盈峰值（trailing_peak_price）持久化在 ExitRule，跨「检查」调用保留；
    已清仓标的自动重置，避免下次买入被旧峰值误触发。
  - 同一进程内执行（前端「检查止损」按钮或后端定时任务），确保能看到最新持仓。
  - 下单后若已全部卖出，下次检查 available_quantity=0 自然不再触发，不会死循环。
"""
import logging
from decimal import Decimal

from django.utils import timezone

from .models import Account, Order, ExitRule
from .broker import get_broker, MockBroker
from .risk import assess_order

logger = logging.getLogger(__name__)

# 账户未设默认比例时的兜底值（百分比）
FALLBACK_STOP_LOSS_PCT = Decimal('5')
FALLBACK_TAKE_PROFIT_PCT = Decimal('10')


def _stock_of(code):
    from data.models import Stock
    return Stock.objects.filter(code=code).first()


def resolve_rules(account, stock_code):
    """返回 (rule, stop_loss_pct, take_profit_pct, enabled, trailing_stop_pct, trailing_activation_pct)。

    个股 ExitRule 优先；缺失字段回退账户默认；账户默认仍缺失则回退模块兜底值。
    移动止盈默认不开启（trailing_stop_pct=None 表示未配置），需显式设置。
    返回的 rule 为命中的 ExitRule 实例（可能为 None），供调用方持久化移动止盈峰值。
    """
    rule = ExitRule.objects.filter(account=account, stock__code=stock_code).first()
    if rule:
        sl = rule.stop_loss_pct if rule.stop_loss_pct is not None else account.default_stop_loss_pct
        tp = rule.take_profit_pct if rule.take_profit_pct is not None else account.default_take_profit_pct
        trail = rule.trailing_stop_pct if rule.trailing_stop_pct is not None else account.default_trailing_stop_pct
        trail_act = rule.trailing_activation_pct if rule.trailing_activation_pct is not None else account.default_trailing_activation_pct
        enabled = rule.enabled
    else:
        sl = account.default_stop_loss_pct
        tp = account.default_take_profit_pct
        trail = account.default_trailing_stop_pct
        trail_act = account.default_trailing_activation_pct
        enabled = True
    sl = sl if sl is not None else FALLBACK_STOP_LOSS_PCT
    tp = tp if tp is not None else FALLBACK_TAKE_PROFIT_PCT
    return rule, sl, tp, enabled, trail, trail_act


def evaluate_position(avg_cost, current_price, stop_loss_pct, take_profit_pct):
    """返回触发的动作列表：可能含 'stop_loss' / 'take_profit'，或空列表。

    止损与止盈用正比例，二者不会同时成立（除非比例为负，已忽略）。
    """
    triggers = []
    if not avg_cost or avg_cost <= 0 or not current_price:
        return triggers
    if stop_loss_pct and stop_loss_pct > 0:
        if current_price <= avg_cost * (1 - stop_loss_pct / Decimal('100')):
            triggers.append('stop_loss')
    if take_profit_pct and take_profit_pct > 0:
        if current_price >= avg_cost * (1 + take_profit_pct / Decimal('100')):
            triggers.append('take_profit')
    return triggers


def evaluate_trailing(avg_cost, current_price, peak_price, trailing_stop_pct, trailing_activation_pct):
    """判断是否触发移动止盈（返回 True/False）。

    - trailing_stop_pct<=0 或未配置：不触发
    - 未达激活涨幅（current < cost*(1+activation%)）：尚未激活，不触发
    - 当前价 <= 峰值*(1 - 回撤%)：触发卖出
    peak_price 由调用方维护（取历史最高价）。
    """
    if not trailing_stop_pct or trailing_stop_pct <= 0:
        return False
    if trailing_activation_pct and trailing_activation_pct > 0:
        if current_price < avg_cost * (1 + Decimal(trailing_activation_pct) / Decimal('100')):
            return False  # 尚未激活
    stop_price = peak_price * (1 - Decimal(trailing_stop_pct) / Decimal('100'))
    return current_price <= stop_price


def _place_exit(account, stock_code, price, reason):
    """风控校验 + 下单 + 落库 Order。返回 (ok, message, order)。"""
    ok, reason_msg, qty = assess_order(account, stock_code, 'sell', float(price))
    if not ok:
        return False, reason_msg, None
    broker = get_broker(account_id=account.account_id, broker_type=account.broker)
    result = broker.place_order(stock_code, 'sell', float(price), qty)
    if not result.get('success'):
        return False, result.get('message', '下单失败'), None
    order = Order.objects.create(
        account=account,
        stock=_stock_of(stock_code),
        order_type='limit',
        direction='sell',
        price=price,
        quantity=qty,
        status='submitted',
        order_id=str(result.get('order_id') or ''),
    )
    logger.info('自动离场下单: %s %s %s@%s 理由=%s', account.account_id, stock_code, qty, price, reason)
    return True, reason, order


def close_position(account, stock_code):
    """手动市价平仓：卖出该标的全部可用持仓（一键清仓）。"""
    broker = get_broker(account_id=account.account_id, broker_type=account.broker)
    info = broker.get_account_info()
    pos = next((p for p in info.get('positions', []) if p.get('stock_code') == stock_code), None)
    if not pos:
        return False, '无该标的持仓', None
    price = Decimal(str(pos.get('current_price') or 0)) or Decimal(str(pos.get('avg_cost') or 0))
    if not price:
        return False, '无法确定平仓价格', None
    ok, msg, order = _place_exit(account, stock_code, price, '手动平仓')
    return ok, msg, (order.order_id if order else None)


def _refresh_mock_prices(broker, account):
    """mock 模式下，把数据库最新行情灌入 broker，使监控能看到实时价。

    实盘（QMT/东财）行情由券商客户端提供，无需此步；此处仅对 MockBroker 生效。
    优先用 RealtimeQuote，回退到最新 MinuteBar 收盘价。
    """
    if not isinstance(broker, MockBroker):
        return
    from data.models import RealtimeQuote, MinuteBar
    held = [p['stock_code'] for p in broker.get_account_info().get('positions', [])]
    if not held:
        return
    from data.models import Stock
    stocks = {s.code: s for s in Stock.objects.filter(code__in=held)}
    for code, stock in stocks.items():
        price = None
        rq = RealtimeQuote.objects.filter(stock=stock).order_by('-timestamp').first()
        if rq:
            price = rq.price
        else:
            mb = MinuteBar.objects.filter(stock=stock).order_by('-timestamp').first()
            if mb:
                price = mb.close
        if price:
            broker.update_market_data(code, float(price))


def monitor_account(account, dry_run=False):
    """检查单个账户的持仓是否触发止损/止盈/移动止盈，触发则自动卖出。

    :return: 动作列表，每项含 stock_code / action / price / available / ok / message，
             移动止盈触发时另含 trailing_peak / trailing_stop_price 等调试信息。
    """
    broker = get_broker(account_id=account.account_id, broker_type=account.broker)
    _refresh_mock_prices(broker, account)  # mock 模式拉取最新价，使监控可见实时行情
    info = broker.get_account_info()
    positions = info.get('positions', []) or []
    held_codes = {p.get('stock_code') for p in positions}

    # 已清仓标的：重置其移动止盈峰值，避免下次买入被旧峰值误触发
    for r in ExitRule.objects.filter(account=account).exclude(trailing_stop_pct__isnull=True).exclude(trailing_stop_pct=0):
        if r.stock.code not in held_codes and r.trailing_peak_price is not None:
            r.trailing_peak_price = None
            r.save(update_fields=['trailing_peak_price'])

    actions = []
    for pos in positions:
        code = pos.get('stock_code')
        avg_cost = Decimal(str(pos.get('avg_cost') or 0))
        current = Decimal(str(pos.get('current_price') or 0))
        avail = int(pos.get('available_quantity', pos.get('quantity', 0) or 0) or 0)
        rule, sl, tp, enabled, trail, trail_act = resolve_rules(account, code)
        if not enabled:
            continue

        triggers = evaluate_position(avg_cost, current, sl, tp)

        # 移动止盈：更新峰值并判断触发
        if trail and trail > 0:
            if rule is None:  # 账户默认移动止盈：自动建规则行以持久化峰值
                stock = _stock_of(code)
                if stock:
                    rule = ExitRule.objects.create(account=account, stock=stock, enabled=True)
            armed = not (trail_act and trail_act > 0) or current >= avg_cost * (1 + Decimal(trail_act) / Decimal('100'))
            if armed:
                peak = rule.trailing_peak_price or avg_cost
                if current > peak:
                    peak = current
                    rule.trailing_peak_price = peak
                    rule.save(update_fields=['trailing_peak_price'])
                if evaluate_trailing(avg_cost, current, peak, trail, trail_act):
                    triggers.append('trailing')
            else:
                # 未激活：峰值回落到成本，避免不同持仓/历史峰值污染后续跟踪
                if rule.trailing_peak_price != avg_cost:
                    rule.trailing_peak_price = avg_cost
                    rule.save(update_fields=['trailing_peak_price'])

        if not triggers:
            continue
        reason = '移动止盈触发' if 'trailing' in triggers else ('止损触发' if 'stop_loss' in triggers else '止盈触发')
        price = current
        detail = {
            'stock_code': code, 'action': reason, 'price': float(price),
            'available': avail, 'stop_loss_pct': float(sl), 'take_profit_pct': float(tp),
        }
        if 'trailing' in triggers:
            detail['trailing_activation_pct'] = float(trail_act) if trail_act else None
            detail['trailing_stop_pct'] = float(trail)
            detail['trailing_peak'] = float(peak)
            detail['trailing_stop_price'] = float(peak * (1 - Decimal(trail) / Decimal('100')))
        if dry_run:
            detail['dry_run'] = True
            actions.append(detail)
            continue
        ok, msg, order = _place_exit(account, code, price, reason)
        detail['ok'] = ok
        detail['message'] = msg
        detail['order_id'] = order.order_id if order else None
        if ok and 'trailing' in triggers and rule:  # 已离场，重置峰值
            rule.trailing_peak_price = None
            rule.save(update_fields=['trailing_peak_price'])
        actions.append(detail)
    return actions


def manage_positions(account_id=None, dry_run=False):
    """批量监控（可指定账户或全部启用账户）。"""
    if account_id:
        accounts = Account.objects.filter(account_id=account_id)
    else:
        accounts = Account.objects.filter(is_active=True)
    all_actions = []
    for account in accounts:
        try:
            actions = monitor_account(account, dry_run=dry_run)
        except Exception as e:  # 单账户异常不影响其他账户
            logger.error('监控账户 %s 失败: %s', account.account_id, e)
            actions = [{'error': str(e)}]
        all_actions.append({'account': account.account_id, 'actions': actions})
    return all_actions
