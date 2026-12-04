"""交易前风控（半自动工作流下单前校验）。

规则（A股 / 日内短线语境）：
  - 买入：单笔按「可用资金 * risk_pct」计算建议手数（100 股整数倍，最低 1 手）；
           已达持仓上限则禁止新建；资金不足拦截。
  - 卖出：按券商「可用持仓」拦截（真实券商 available_quantity 已含 T+1 限制；
           模拟账户未实现 T+1，仅作演示）。
  - 券商未连接（如 QMT 客户端未启动）直接拦截并给出明确原因。

仅做下单前的硬性校验，不含止损/止盈等策略层逻辑（后续可扩展）。
"""
from datetime import datetime, time as dt_time
from decimal import Decimal, ROUND_HALF_UP
import json
import logging
import os

from django.conf import settings

from trading.broker import get_broker

logger = logging.getLogger(__name__)

# A股最小交易单位
LOT_SIZE = 100
_CALENDAR_CACHE = {'dates': None}


def _calendar_path():
    log_dir = getattr(settings, 'LOG_DIR', None)
    if log_dir:
        return os.path.join(str(log_dir), 'trade_calendar.json')
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, 'logs', 'trade_calendar.json')


def _load_cached_trade_dates():
    """读取进程内存或本地文件缓存的 A 股交易日集合（YYYY-MM-DD）。"""
    if _CALENDAR_CACHE['dates'] is not None:
        return _CALENDAR_CACHE['dates']
    cal_path = _calendar_path()
    if os.path.exists(cal_path):
        try:
            with open(cal_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, list) and data:
                _CALENDAR_CACHE['dates'] = set(data)
                return _CALENDAR_CACHE['dates']
        except Exception as e:
            logger.warning('读取交易日历缓存失败: %s', e)
    return None


def refresh_trade_calendar():
    """从 akshare 同步 A 股交易日历并持久化到本地缓存。"""
    import akshare as ak
    df = ak.tool_trade_date_hist_sina()
    dates = sorted(str(d)[:10] for d in df['trade_date'].tolist())
    cal_path = _calendar_path()
    os.makedirs(os.path.dirname(cal_path), exist_ok=True)
    with open(cal_path, 'w', encoding='utf-8') as f:
        json.dump(dates, f)
    _CALENDAR_CACHE['dates'] = set(dates)
    return len(dates)


def is_trading_day(day=None, holidays=None, trade_dates=None):
    """判断是否为 A 股交易日。

    优先使用显式传入或本地缓存的交易日历；无日历缓存时按工作日 + settings.A_SHARE_HOLIDAYS 判断。
    """
    day = day or datetime.now().date()
    day_str = day.strftime('%Y-%m-%d')
    extra_holidays = {str(h) for h in getattr(settings, 'A_SHARE_HOLIDAYS', ())}
    if holidays:
        extra_holidays |= {str(h) for h in holidays}
    if day_str in extra_holidays:
        return False

    cal = trade_dates if trade_dates is not None else _load_cached_trade_dates()
    if cal:
        return day_str in cal
    return day.weekday() < 5


def is_trading_session(now=None, holidays=None, trade_dates=None):
    """判断当前是否处于 A 股连续竞价时段（09:30-11:30 / 13:00-15:00）。"""
    now = now or datetime.now()
    if not is_trading_day(now.date(), holidays=holidays, trade_dates=trade_dates):
        return False
    t = now.time()
    morning = dt_time(9, 30) <= t <= dt_time(11, 30)
    afternoon = dt_time(13, 0) <= t <= dt_time(15, 0)
    return morning or afternoon


def get_price_limit_pct(stock_code, stock_name=''):
    """返回股票涨跌停幅度（Decimal）：ST 5%、科创/创业 20%、主板 10%。"""
    name = (stock_name or '').upper()
    if name.startswith('*ST') or name.startswith('ST'):
        return Decimal('0.05')
    code = str(stock_code or '').zfill(6)
    if code.startswith(('688', '300', '301')):
        return Decimal('0.20')
    return Decimal('0.10')


def calc_price_limits(pre_close, stock_code, stock_name=''):
    """按昨收价计算 (跌停价, 涨停价)，遵循 A 股 0.01 四舍五入规则。"""
    pre = Decimal(str(pre_close))
    pct = get_price_limit_pct(stock_code, stock_name)
    up = (pre * (Decimal('1') + pct)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    down = (pre * (Decimal('1') - pct)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return down, up


def _resolve_pre_close(stock_code):
    """查询最新昨收价：优先 RealtimeQuote.pre_close，回退最近历史 DailyBar.close。"""
    from data.models import DailyBar, RealtimeQuote, Stock
    stock = Stock.objects.filter(code=stock_code).first()
    if not stock:
        return None, ''
    quote = RealtimeQuote.objects.filter(stock=stock).order_by('-timestamp').first()
    if quote and quote.pre_close and quote.pre_close > 0:
        return quote.pre_close, stock.name
    today = datetime.now().date()
    bar = DailyBar.objects.filter(stock=stock, date__lt=today).order_by('-date').first()
    if bar and bar.close and bar.close > 0:
        return bar.close, stock.name
    return None, stock.name


def check_price_limit(stock_code, direction, price, pre_close=None, stock_name=None):
    """涨跌停风控：禁止涨停板买入、跌停板卖出。返回 (ok: bool, reason: str)。"""
    resolved_name = stock_name or ''
    if pre_close is None:
        pre_close, db_name = _resolve_pre_close(stock_code)
        if not resolved_name:
            resolved_name = db_name
    if not pre_close or Decimal(str(pre_close)) <= 0:
        return True, '无昨收参考价，跳过涨跌停校验'

    order_price = Decimal(str(price))
    limit_down, limit_up = calc_price_limits(pre_close, stock_code, resolved_name)
    if direction == 'buy' and order_price >= limit_up:
        return False, f'触发涨停板限制：委托价 {order_price:.2f} >= 涨停价 {limit_up:.2f}'
    if direction == 'sell' and order_price <= limit_down:
        return False, f'触发跌停板限制：委托价 {order_price:.2f} <= 跌停价 {limit_down:.2f}'
    return True, 'ok'


def _broker_of(account):
    """取得账户对应的券商实例（带连接状态）。"""
    return get_broker(account_id=account.account_id, broker_type=account.broker)


def compute_suggested_quantity(cash, price, risk_pct=0.1):
    """按资金比例估算买入手数（100 股整数倍）。"""
    cash = Decimal(str(cash))
    price = Decimal(str(price))
    if price <= 0:
        return 0
    affordable = int((cash * Decimal(str(risk_pct))) // (price * LOT_SIZE)) * LOT_SIZE
    return max(LOT_SIZE, affordable) if affordable >= LOT_SIZE else 0


def get_stock_tradeability(stock_code):
    """查询股票是否可交易。返回 (block_buy, block_sell, reason)。

    - 停牌(suspended) / 退市(delisted)：买卖均禁止
    - ST / *ST：禁止买入（允许卖出离场，避免无法止损）
    - 不存在 / 查询失败：买卖均禁止
    """
    from data.models import Stock
    try:
        stock = Stock.objects.filter(code=stock_code).first()
    except Exception:
        return True, True, f'查询股票失败({stock_code})'
    if not stock:
        return True, True, f'股票不存在({stock_code})'
    if stock.status in ('suspended', 'delisted'):
        label = '停牌' if stock.status == 'suspended' else '退市'
        return True, True, f'{label}（{stock.name}）'
    name = (stock.name or '').upper()
    if name.startswith('*ST') or name.startswith('ST'):
        return True, False, f'ST股票（{stock.name}）'
    return False, False, ''


def _compute_today_realized_pnl(account, positions, today):
    """估算当日已平仓盈亏（含交易费用），用于无昨日 DailyPnL 基准时的兜底核算。"""
    from trading.models import Trade
    today_trades = list(
        Trade.objects.filter(account=account, timestamp__date=today)
        .select_related('stock')
        .order_by('timestamp', 'id')
    )
    if not today_trades:
        return Decimal('0')

    pos_cost_map = {
        p.get('stock_code'): Decimal(str(p.get('avg_cost', 0) or 0))
        for p in positions if p.get('stock_code')
    }
    buy_qty = {}
    buy_amt = {}
    realized = Decimal('0')
    for t in today_trades:
        code = t.stock.code
        qty = Decimal(str(t.quantity or 0))
        amt = Decimal(str(t.amount or 0))
        fee = Decimal(str(t.commission or 0)) + Decimal(str(t.stamp_duty or 0))
        if t.direction == 'buy':
            buy_qty[code] = buy_qty.get(code, Decimal('0')) + qty
            buy_amt[code] = buy_amt.get(code, Decimal('0')) + amt
            realized -= fee
        elif t.direction == 'sell':
            cost_price = pos_cost_map.get(code, Decimal('0'))
            if cost_price <= 0 and buy_qty.get(code, Decimal('0')) > 0:
                cost_price = buy_amt[code] / buy_qty[code]
            if cost_price > 0:
                realized += (amt - cost_price * qty) - fee
            else:
                realized -= fee
    return realized


def check_daily_loss(account, info=None):
    """账户当日亏损熔断检查（买入闸门前调用）。

    优先用「当前总资产 - 昨日 DailyPnL 总资产」精确反映当日真实盈亏（含已实现+浮动+费用）；
    若尚无历史 DailyPnL 基准，则按「持仓浮动盈亏 + 当日 Trade 已实现盈亏」核算。

    :return: (hit: bool, loss_pct: Decimal, day_pnl: Decimal)
    """
    from django.utils import timezone as dj_tz
    from trading.models import DailyPnL

    if info is None:
        broker = _broker_of(account)
        info = broker.get_account_info()
    positions = info.get('positions', []) or []
    floating = sum(Decimal(str(p.get('unrealized_pnl', 0) or 0)) for p in positions)
    equity = Decimal(str(info.get('total_assets', 0) or 0))
    if equity <= 0:
        return False, Decimal('0'), floating

    today = dj_tz.localdate()
    prev = DailyPnL.objects.filter(account=account, date__lt=today).order_by('-date').first()
    if prev and prev.total_assets and prev.total_assets > 0:
        base_equity = Decimal(str(prev.total_assets))
        day_pnl = equity - base_equity
    else:
        base_equity = equity
        day_pnl = floating + _compute_today_realized_pnl(account, positions, today)

    loss_pct = (-day_pnl / base_equity * 100) if day_pnl < 0 else Decimal('0')
    hit = bool(
        account.max_daily_loss_pct and account.max_daily_loss_pct > 0
        and day_pnl < 0
        and (-day_pnl) >= base_equity * account.max_daily_loss_pct / 100
    )
    return hit, loss_pct, day_pnl


def assess_order(account, stock_code, direction, price, quantity=None,
                 risk_pct=0.1, max_positions=5):
    """下单前风控评估。

    组合级风控（新增）：
      - 停牌 / ST / 退市过滤（买卖均查，ST 仅拦买入）
      - 账户当日亏损触顶熔断（仅拦买入，卖出离场不受影响）
      - 单票仓位上限%（按账户权益比例，仅拦买入）

    :return: (ok: bool, reason: str, qty: int)
    """
    broker = _broker_of(account)

    # 券商连接状态检查
    if getattr(broker, '_connected', True) is False:
        return False, '券商未连接（QMT 客户端未启动或未登录）', 0

    info = broker.get_account_info()

    # 停牌 / ST / 退市过滤
    block_buy, block_sell, block_reason = get_stock_tradeability(stock_code)
    if direction == 'buy' and block_buy:
        return False, f'该股票不可买入：{block_reason}', 0
    if direction == 'sell' and block_sell:
        return False, f'该股票不可卖出：{block_reason}', 0

    price = Decimal(str(price))

    # 涨跌停板过滤（涨停禁买 / 跌停禁卖）
    limit_ok, limit_reason = check_price_limit(stock_code, direction, price)
    if not limit_ok:
        return False, limit_reason, 0
    positions = info.get('positions', []) or []
    held = any(p.get('stock_code') == stock_code for p in positions)

    if direction == 'buy':
        # 组合级风控：账户当日亏损触顶，停止新开仓（卖出离场不受影响）
        if account.max_daily_loss_pct and account.max_daily_loss_pct > 0:
            hit, loss_pct, _f = check_daily_loss(account, info)
            if hit:
                return False, f'账户日亏损达{loss_pct:.2f}%（上限{account.max_daily_loss_pct}%），熔断停止买入', 0
        cash = Decimal(str(info.get('cash', 0) or 0))
        suggested = compute_suggested_quantity(cash, price, risk_pct)
        # 持仓上限
        if not held and len(positions) >= max_positions:
            return False, f'持仓数已达上限({max_positions})，禁止新建', 0
        qty = int(quantity) if quantity else suggested
        # 取整到 100 股
        qty = max(LOT_SIZE, (qty // LOT_SIZE) * LOT_SIZE) if qty >= LOT_SIZE else 0
        if qty < LOT_SIZE:
            return False, f'可用资金不足，按{risk_pct:.0%}仓位需约{price * LOT_SIZE:.2f}元/手', 0
        # 含手续费的资金占用
        need = price * qty * Decimal('1.0003') + Decimal('5')
        if need > cash:
            return False, f'资金不足：约需{need:.2f}元，可用{cash:.2f}元', 0
        # 组合级风控：单票仓位上限（按账户权益比例）
        if account.max_position_pct and account.max_position_pct > 0:
            equity = Decimal(str(info.get('total_assets', 0) or 0))
            if equity > 0:
                pos_mv = Decimal('0')
                for p in positions:
                    if p.get('stock_code') == stock_code:
                        pos_mv += Decimal(str(p.get('market_value', 0) or 0))
                new_mv = pos_mv + price * qty
                pct = new_mv / equity * 100
                if pct > account.max_position_pct:
                    return False, f'单票仓位将达{pct:.1f}% > 上限{account.max_position_pct}%', 0
        return True, 'ok', qty

    elif direction == 'sell':
        pos = next((p for p in positions if p.get('stock_code') == stock_code), None)
        avail = 0
        if pos:
            avail = int(pos.get('available_quantity', pos.get('quantity', 0) or 0))
        if avail <= 0:
            return False, '无可用持仓（T+1：当日买入不可卖出）', 0
        qty = int(quantity) if quantity else avail
        qty = max(LOT_SIZE, (qty // LOT_SIZE) * LOT_SIZE) if qty >= LOT_SIZE else 0
        qty = min(qty, avail)
        if qty <= 0:
            return False, '可用持仓不足 1 手', 0
        return True, 'ok', qty

    return False, f'不支持的方向: {direction}', 0


def is_near_market_close(buffer_minutes=5, now=None):
    """交易日临近收盘时返回 True（用于自动交易临近收盘停止新开仓）。

    仅在交易日生效；默认 15:00 前 5 分钟内返回 True。
    底仓 ticking 模型下，临近收盘仍允许卖出（释放昨日可用持仓），只拦买入。
    """
    now = now or datetime.now()
    if not is_trading_day(now.date()):
        return False
    close = datetime(now.year, now.month, now.day, 15, 0)
    delta = (close - now).total_seconds()
    return 0 <= delta <= buffer_minutes * 60
