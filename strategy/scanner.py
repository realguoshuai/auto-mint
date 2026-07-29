"""实时信号扫描器（日内短线 / 半自动工作流）。

每天（或更频繁）调用一次，为「启用中」的策略拉取当日分钟K、跑信号算法、
生成待执行(pending)信号，供前端交易台一键确认下单。

设计约束（针对低配机器 / 真实盘）：
  - 仅对策略关联的股票(StrategyStock)拉数据，不扫全市场
  - akshare 限速已在 data.fetcher 内处理（串行 + 0.5s）
  - 拉取失败自动回退到数据库已有的 MinuteBar，保证离线也能扫描
  - 按 (策略, 股票, 信号类型, 当日) 去重，避免每次扫描重复灌信号
"""
import logging
from datetime import datetime, date
from decimal import Decimal

import pandas as pd
from django.utils import timezone

from .models import Strategy, StrategyStock, Signal
from .engine import generate_signals
from data.models import Stock, MinuteBar
from trading.risk import get_stock_tradeability

logger = logging.getLogger(__name__)

# 每个策略单次扫描最多处理的股票数（保护低配机器 & 数据源限流）
MAX_STOCKS_PER_SCAN = 50
# 单只股票参与信号计算的最近分钟K条数
MAX_BARS_PER_STOCK = 240


def _fetch_bars_df(codes, trade_date=None):
    """拉取当日分钟K并组织成 {code: DataFrame}。

    优先用 akshare 实时拉；失败则回退到数据库已有 MinuteBar。
    每条 DF 列：stock_id, timestamp, open, high, low, close, volume
    """
    from data.fetcher import fetch_minute_bars

    result = {}
    if not codes:
        return result

    # 1) 尝试实时拉取（写入 DB）
    try:
        fetch_minute_bars(list(codes), period='1', days=1)
    except Exception as e:  # akshare 未装 / 网络失败 / 非交易时段
        logger.warning('实时分钟K拉取失败，回退数据库已有数据: %s', e)

    # 2) 无论拉取是否成功，都从 DB 读取当日（或最近）分钟K
    stock_ids = [Stock.objects.get(code=c).id for c in codes]
    qs = MinuteBar.objects.filter(stock_id__in=stock_ids)
    if trade_date:
        qs_today = qs.filter(timestamp__date=trade_date)
        if qs_today.exists():
            qs = qs_today
        # 当日无数据（非交易时段/首次）则回退到最近数据，保证仍能扫描
    qs = qs.order_by('timestamp')

    bars = list(qs.values('stock_id', 'stock__code', 'timestamp', 'open', 'high', 'low', 'close', 'volume'))
    if not bars:
        logger.info('无分钟K数据，扫描跳过')
        return result

    df = pd.DataFrame(bars)
    for code, grp in df.groupby('stock__code'):
        g = grp.sort_values('timestamp').tail(MAX_BARS_PER_STOCK).reset_index(drop=True)
        g = g.rename(columns={'stock__code': 'stock_code'})
        result[code] = g
    return result


def _signal_exists_today(strategy, stock, signal_type, day):
    """当日是否已有未终结的同类型信号（pending/approved），避免重复。"""
    return Signal.objects.filter(
        strategy=strategy, stock=stock, signal_type=signal_type,
        timestamp__date=day,
    ).exclude(status__in=['rejected', 'ignored']).exists()


def scan_strategy(strategy, trade_date=None, save=True, account=None):
    """扫描单个策略，返回 {total_signals, created, skipped, errors}。

    account 可选：传入后进入「底仓 ticking」模式——卖信号只在账户持有
    「昨日可用持仓」的标的上生成，避免对无持仓股票刷出无意义的待执行卖单。
    """
    if trade_date is None:
        trade_date = timezone.localdate()

    links = StrategyStock.objects.filter(strategy=strategy).select_related('stock')[:MAX_STOCKS_PER_SCAN]
    codes = [link.stock.code for link in links]
    if not codes:
        return {'strategy': strategy.name, 'total_signals': 0, 'created': 0,
                'skipped': 0, 'errors': 0, 'reason': '策略未关联股票'}

    # 「底仓 ticking」模式：预取账户可用（昨日）持仓，卖信号只针对可卖标的
    held_available = {}
    if account is not None:
        try:
            from trading.broker import get_broker
            _b = get_broker(account_id=account.account_id, broker_type=account.broker)
            held_available = {
                p['stock_code']: int(p.get('available_quantity', 0) or 0)
                for p in (_b.get_account_info().get('positions') or [])
            }
        except Exception as e:
            logger.warning('预取账户可用持仓失败，卖信号不做持仓过滤: %s', e)

    bars_map = _fetch_bars_df(codes, trade_date)
    if not bars_map:
        return {'strategy': strategy.name, 'total_signals': 0, 'created': 0,
                'skipped': 0, 'errors': 0, 'reason': '无分钟K数据'}

    try:
        params = {}
        if isinstance(strategy.parameters, str) and strategy.parameters:
            import json
            params = json.loads(strategy.parameters)
    except Exception:
        params = {}

    created = skipped = errors = total = 0
    for code, df in bars_map.items():
        if len(df) < 2:
            continue
        stock = Stock.objects.filter(code=code).first()
        if not stock:
            continue
        # 停牌 / ST / 退市过滤：不可交易的标的跳过信号生成
        bb, bs, _block_reason = get_stock_tradeability(code)
        try:
            signals = generate_signals(strategy.type, df, params)
        except Exception as e:
            logger.error('策略 %s 信号计算失败(%s): %s', strategy.name, code, e)
            errors += 1
            continue

        total += len(signals)
        for sig in signals:
            stype = sig.get('type')
            if stype == 'buy' and bb:
                skipped += 1
                continue
            if stype == 'sell' and bs:
                skipped += 1
                continue
            # 底仓 ticking：无昨日可用持仓的标的，跳过卖信号（避免无意义的待执行卖单）
            if stype == 'sell' and account is not None and held_available.get(code, 0) <= 0:
                skipped += 1
                continue
            try:
                # 信号时间记为扫描时刻，便于「当日信号」去重与展示
                sig_time = timezone.now()
                if _signal_exists_today(strategy, stock, stype, trade_date):
                    skipped += 1
                    continue
                if save:
                    Signal.objects.create(
                        strategy=strategy,
                        stock=stock,
                        signal_type=sig['type'],
                        price=Decimal(str(sig.get('price', 0))),
                        strength=Decimal(str(sig.get('strength', 1.0))),
                        reason=str(sig.get('reason', ''))[:200],
                        timestamp=sig_time,
                        status='pending',
                    )
                created += 1
            except Exception as e:
                logger.error('信号落库失败: %s', e)
                errors += 1

    return {'strategy': strategy.name, 'total_signals': total, 'created': created,
            'skipped': skipped, 'errors': errors}


def scan_all(trade_date=None, save=True, account=None):
    """扫描所有启用中的策略。返回汇总列表。

    account 可选：透传给 scan_strategy 以启用「底仓 ticking」卖信号过滤。
    """
    strategies = Strategy.objects.filter(is_active=True)
    summary = []
    for strategy in strategies:
        summary.append(scan_strategy(strategy, trade_date=trade_date, save=save, account=account))
    return summary
