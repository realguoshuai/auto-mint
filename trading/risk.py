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


def assess_order(account, stock_code, direction, price, quantity=None,
                 risk_pct=0.1, max_positions=5):
    """下单前风控评估。

    :return: (ok: bool, reason: str, qty: int)
    """
    broker = _broker_of(account)

    # 券商连接状态检查
    if getattr(broker, '_connected', True) is False:
        return False, '券商未连接（QMT 客户端未启动或未登录）', 0

    info = broker.get_account_info()
    price = Decimal(str(price))
    positions = info.get('positions', []) or []
    held = any(p.get('stock_code') == stock_code for p in positions)

    if direction == 'buy':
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
