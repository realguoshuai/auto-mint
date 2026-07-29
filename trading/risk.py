"""交易前风控（半自动工作流下单前校验）。

规则（A股 / 日内短线语境）：
  - 买入：单笔按「可用资金 * risk_pct」计算建议手数（100 股整数倍，最低 1 手）；
           已达持仓上限则禁止新建；资金不足拦截。
  - 卖出：按券商「可用持仓」拦截（真实券商 available_quantity 已含 T+1 限制；
           模拟账户未实现 T+1，仅作演示）。
  - 券商未连接（如 QMT 客户端未启动）直接拦截并给出明确原因。

仅做下单前的硬性校验，不含止损/止盈等策略层逻辑（后续可扩展）。
"""
from datetime import datetime
from decimal import Decimal

from trading.broker import get_broker

# A股最小交易单位
LOT_SIZE = 100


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


def check_daily_loss(account, info=None):
    """账户当日亏损熔断检查（买入闸门前调用）。

    当日亏损以「当前持仓浮动盈亏合计」近似（日内策略未平仓敞口为主）。
    已实现盈亏的精确计入将在订单生命周期（Trade 落库）后补全。

    :return: (hit: bool, loss_pct: Decimal, floating: Decimal)
    """
    if info is None:
        broker = _broker_of(account)
        info = broker.get_account_info()
    positions = info.get('positions', []) or []
    floating = sum(Decimal(str(p.get('unrealized_pnl', 0) or 0)) for p in positions)
    equity = Decimal(str(info.get('total_assets', 0) or 0))
    if equity <= 0:
        return False, Decimal('0'), floating
    loss_pct = (-floating / equity * 100) if floating < 0 else Decimal('0')
    hit = bool(
        account.max_daily_loss_pct and account.max_daily_loss_pct > 0
        and floating < 0
        and (-floating) >= equity * account.max_daily_loss_pct / 100
    )
    return hit, loss_pct, floating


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


def is_near_market_close(buffer_minutes=5):
    """交易日临近收盘时返回 True（用于自动交易临近收盘停止新开仓）。

    仅周一~周五生效；默认 15:00 前 5 分钟内返回 True。
    底仓 ticking 模型下，临近收盘仍允许卖出（释放昨日可用持仓），只拦买入。
    """
    now = datetime.now()
    if now.weekday() >= 5:  # 周末无交易
        return False
    close = datetime(now.year, now.month, now.day, 15, 0)
    delta = (close - now).total_seconds()
    return 0 <= delta <= buffer_minutes * 60
