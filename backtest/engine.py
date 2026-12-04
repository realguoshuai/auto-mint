import pandas as pd
import numpy as np
from decimal import Decimal
from datetime import datetime, timedelta
from collections import defaultdict
from itertools import product
import logging

from strategy.engine import get_strategy, STRATEGY_REGISTRY

logger = logging.getLogger(__name__)


class BacktestEngine:
    """回测引擎（成交逻辑与实盘组合级风控对齐，默认次根K线开盘成交以杜绝未来函数）"""

    def __init__(self, strategy_type, params=None, initial_capital=100000,
                 commission_rate=0.0003, slippage_rate=0.001, risk_config=None,
                 stamp_duty_rate=0.0005, transfer_fee_rate=0.0001):
        self.strategy = get_strategy(strategy_type, params)
        self.initial_capital = initial_capital
        self.capital = initial_capital
        self.commission_rate = commission_rate
        self.slippage_rate = slippage_rate
        self.stamp_duty_rate = stamp_duty_rate  # 印花税（仅卖出）：A股现行 0.05%
        self.transfer_fee_rate = transfer_fee_rate  # 过户费（双边）：沪深 0.01%
        # 组合级风控（对齐实盘 Account 约束；默认仅启用硬规则，软约束由调用方按需开启）
        rc = risk_config or {}
        self.max_positions = rc.get('max_positions', 20)
        self.max_position_pct = rc.get('max_position_pct', 100.0)  # 单票仓位上限%，100=不限
        self.max_daily_loss_pct = rc.get('max_daily_loss_pct', 0.0)  # 日亏损熔断%，0=不熔断
        self.enforce_t1 = rc.get('enforce_t1', True)  # T+1：当日买入不可当日卖
        self.block_suspended = rc.get('block_suspended', True)  # 停牌/ST/退市过滤
        self.stop_loss_pct = rc.get('stop_loss_pct', 10.0)  # 固定止损%，None/<=0 关闭
        self.take_profit_pct = rc.get('take_profit_pct', None)  # 固定止盈%，None/<=0 关闭
        self.execution_mode = rc.get('execution_mode', 'next_open')  # next_open | current_close
        self.cash = initial_capital
        self.positions = {}
        self.trades = []
        self.equity_curve = []
        self.total_commission = Decimal(0)
        self.total_stamp_duty = Decimal(0)
        self.total_transfer = Decimal(0)
        self._last_date = None
        self.day_start_equity = initial_capital

    def run(self, df, benchmark_df=None):
        """运行回测（支持单标的与多标的共享资金池，按唯一时间轴推进）。"""
        if df is None or len(df) < 30:
            return None

        df = df.copy()
        if 'stock_code' not in df.columns:
            df['stock_code'] = '000000'
        df = df.sort_values(['timestamp', 'stock_code']).reset_index(drop=True)

        # 按标的独立计算策略信号，严防多股 K 线混算技术指标
        signals_by_key = defaultdict(list)
        for code, sub_df in df.groupby('stock_code', sort=False):
            sub_df = sub_df.sort_values('timestamp').reset_index(drop=True)
            for sig in self.strategy.generate_signals(sub_df):
                sig_copy = dict(sig)
                sig_copy['stock_code'] = code
                signals_by_key[(sig_copy['timestamp'], code)].append(sig_copy)

        self.cash = self.initial_capital
        self.positions = {}
        self.trades = []
        self.equity_curve = []
        self.total_commission = Decimal(0)
        self.total_stamp_duty = Decimal(0)
        self.total_transfer = Decimal(0)
        self._last_date = None
        self.day_start_equity = self.initial_capital

        # 按唯一时间戳组织行情切片，确保资金曲线时间戳唯一
        bars_by_ts = defaultdict(dict)
        for row_dict in df.to_dict('records'):
            bars_by_ts[row_dict['timestamp']][row_dict['stock_code']] = row_dict
        timestamps = sorted(bars_by_ts.keys())

        pending_orders = defaultdict(list)  # {stock_code: [signal, ...]}
        peak_equity = self.initial_capital

        for timestamp in timestamps:
            row_date = timestamp.date() if hasattr(timestamp, 'date') else None
            if row_date != self._last_date:
                self._last_date = row_date
                self.day_start_equity = self._equity()
            # T+1：跨日后当日买入转为可用
            if self.enforce_t1:
                for pos in self.positions.values():
                    if pos.get('frozen', 0) > 0 and pos.get('buy_date') != row_date:
                        pos['available'] = pos.get('available', 0) + pos['frozen']
                        pos['frozen'] = 0

            step_bars = bars_by_ts[timestamp]

            # 1) 执行上一根 K 线排队的待成交信号（次根开盘价 + 滑点，杜绝未来函数）
            if self.execution_mode == 'next_open':
                for code, row in step_bars.items():
                    queued = pending_orders.pop(code, [])
                    for sig in queued:
                        open_px = float(row.get('open', row['close']))
                        self._execute_signal(sig, row, base_price=open_px)

            # 2) 更新当前有行情的持仓市值
            for code, row in step_bars.items():
                if code in self.positions:
                    close = float(row['close'])
                    pos = self.positions[code]
                    pos['current_price'] = close
                    pos['market_value'] = pos['quantity'] * close
                    pos['unrealized_pnl'] = pos['market_value'] - pos['quantity'] * pos['avg_cost']

            # 3) 检查止损 / 止盈
            self._check_exits(step_bars)

            # 4) 收集本根 K 线新产生的信号
            for code, row in step_bars.items():
                for sig in signals_by_key.get((timestamp, code), ()):
                    if self.execution_mode == 'next_open':
                        pending_orders[code].append(sig)
                    else:
                        self._execute_signal(sig, row, base_price=float(sig.get('price', row['close'])))

            # 5) 记录组合资金曲线与实时回撤
            total_value = self._equity()
            if total_value > peak_equity:
                peak_equity = total_value
            dd_pct = ((peak_equity - total_value) / peak_equity * 100) if peak_equity > 0 else 0.0
            self.equity_curve.append({
                'timestamp': timestamp,
                'equity': total_value,
                'cash': self.cash,
                'market_value': total_value - self.cash,
                'drawdown': round(dd_pct, 4),
            })

        if not self.equity_curve or not self.trades:
            return None

        return self._calculate_statistics(benchmark_df=benchmark_df)

    def _execute_signal(self, signal, row, base_price=None):
        """执行交易信号"""
        px_base = float(base_price if base_price is not None else signal['price'])
        price = px_base * (1 + self.slippage_rate if signal['type'] == 'buy'
                           else 1 - self.slippage_rate)

        if signal['type'] == 'buy':
            self._buy(signal, price, row)
        elif signal['type'] == 'sell':
            self._sell(signal, price, row)

    def _buy(self, signal, price, row):
        """买入（对齐实盘组合级风控）"""
        stock_code = row.get('stock_code', '000000')
        timestamp = row.get('timestamp')
        row_date = timestamp.date() if hasattr(timestamp, 'date') else None

        # 停牌 / ST / 退市过滤
        if self.block_suspended:
            from trading.risk import get_stock_tradeability
            block_buy, _, reason = get_stock_tradeability(stock_code)
            if block_buy:
                logger.info(f"买入拦截(不可交易): {stock_code} {reason}")
                return

        # 持仓数上限
        if stock_code not in self.positions and len(self.positions) >= self.max_positions:
            logger.info(f"买入拦截(持仓数达上限 {self.max_positions}): {stock_code}")
            return

        # 日亏损熔断（仅拦买入）
        if self._daily_loss_hit():
            logger.info(f"买入拦截(日亏损达 {self.max_daily_loss_pct}% 熔断): {stock_code}")
            return

        if stock_code in self.positions and self.positions[stock_code]['quantity'] > 0:
            return

        max_cost = self.cash * 0.95
        if self.max_position_pct < 100:
            equity = self._equity()
            if equity > 0:
                max_cost = min(max_cost, equity * (self.max_position_pct / 100.0))
        quantity = int(max_cost / price / 100) * 100
        if quantity < 100:
            return

        amount = quantity * price
        commission = max(amount * self.commission_rate, 5)
        transfer_fee = amount * self.transfer_fee_rate
        total_cost = amount + commission + transfer_fee

        if total_cost > self.cash:
            quantity = int((self.cash - commission - transfer_fee) / price / 100) * 100
            if quantity < 100:
                return
            amount = quantity * price
            commission = max(amount * self.commission_rate, 5)
            transfer_fee = amount * self.transfer_fee_rate
            total_cost = amount + commission + transfer_fee

        self.cash -= total_cost
        # T+1：当日买入进入冻结，次日解冻为可用
        frozen = quantity if self.enforce_t1 else 0
        available = 0 if self.enforce_t1 else quantity
        self.positions[stock_code] = {
            'quantity': quantity,
            'available': available,
            'frozen': frozen,
            'buy_date': row_date,
            'avg_cost': price,
            'current_price': price,
            'market_value': amount,
            'unrealized_pnl': 0,
        }

        self.trades.append({
            'timestamp': timestamp,
            'stock_code': stock_code,
            'direction': 'buy',
            'price': price,
            'quantity': quantity,
            'amount': amount,
            'commission': commission,
            'transfer_fee': transfer_fee,
            'profit_loss': 0,
        })

        self.total_commission += Decimal(str(commission))
        self.total_transfer += Decimal(str(transfer_fee))

    def _sell(self, signal, price, row):
        """卖出（对齐实盘 T+1 与停牌过滤）"""
        stock_code = row.get('stock_code', '000000')
        timestamp = row.get('timestamp')

        # 停牌 / ST / 退市过滤
        if self.block_suspended:
            from trading.risk import get_stock_tradeability
            _, block_sell, reason = get_stock_tradeability(stock_code)
            if block_sell:
                logger.info(f"卖出拦截(不可交易): {stock_code} {reason}")
                return

        if stock_code not in self.positions:
            return

        pos = self.positions[stock_code]
        # T+1：只卖可用持仓（当日买入不可卖）
        if self.enforce_t1:
            quantity = pos.get('available', 0)
        else:
            quantity = pos['quantity']
        if quantity <= 0:
            logger.info(f"卖出拦截(T+1 无可卖持仓): {stock_code}")
            return

        amount = quantity * price
        commission = max(amount * self.commission_rate, 5)
        stamp_duty = amount * self.stamp_duty_rate
        transfer_fee = amount * self.transfer_fee_rate
        total_cost = commission + stamp_duty + transfer_fee

        cost_basis = quantity * pos['avg_cost']
        profit_loss = amount - total_cost - cost_basis
        profit_loss_pct = profit_loss / cost_basis * 100 if cost_basis > 0 else 0

        self.cash += amount - total_cost
        # 扣减持仓（可用优先，冻结保留到次日）
        pos['available'] -= quantity
        pos['quantity'] -= quantity
        if pos['quantity'] <= 0:
            del self.positions[stock_code]

        self.trades.append({
            'timestamp': timestamp,
            'stock_code': stock_code,
            'direction': 'sell',
            'price': price,
            'quantity': quantity,
            'amount': amount,
            'commission': commission,
            'stamp_duty': stamp_duty,
            'transfer_fee': transfer_fee,
            'profit_loss': profit_loss,
            'profit_loss_pct': profit_loss_pct,
        })

        self.total_commission += Decimal(str(commission))
        self.total_stamp_duty += Decimal(str(stamp_duty))
        self.total_transfer += Decimal(str(transfer_fee))

    def _equity(self):
        """当前总权益 = 现金 + 持仓市值。"""
        mv = sum(p.get('market_value', 0) for p in self.positions.values())
        return self.cash + mv

    def _daily_loss_hit(self):
        """日亏损熔断：当前权益相对「当日起始权益」回撤超阈值则停买。"""
        if self.max_daily_loss_pct <= 0:
            return False
        base = self.day_start_equity or self.initial_capital
        if base <= 0:
            return False
        loss = (base - self._equity()) / base
        return loss >= self.max_daily_loss_pct / 100

    def _check_exits(self, step_bars):
        """按配置的止损 / 止盈比例检查持仓离场。"""
        for code in list(self.positions.keys()):
            row = step_bars.get(code)
            if row is None:
                continue
            pos = self.positions[code]
            if pos['avg_cost'] <= 0:
                continue
            pnl_pct = (pos['current_price'] - pos['avg_cost']) / pos['avg_cost'] * 100
            triggered = None
            if self.stop_loss_pct and self.stop_loss_pct > 0 and pnl_pct <= -float(self.stop_loss_pct):
                triggered = f'止损 {pnl_pct:.2f}%'
            elif self.take_profit_pct and self.take_profit_pct > 0 and pnl_pct >= float(self.take_profit_pct):
                triggered = f'止盈 {pnl_pct:.2f}%'
            if triggered:
                logger.info(f"风控离场触发({triggered}): {code}")
                self._sell({
                    'type': 'sell',
                    'price': pos['current_price'],
                    'strength': 100,
                }, pos['current_price'] * (1 - self.slippage_rate), row)

    @staticmethod
    def _infer_bars_per_year(equity_curve):
        """根据资金曲线采样间隔自适应年化周期数（日线=252，分钟线=252*240等）。"""
        if len(equity_curve) < 2:
            return 252
        deltas = []
        for idx in range(1, min(len(equity_curve), 200)):
            t0 = equity_curve[idx - 1]['timestamp']
            t1 = equity_curve[idx]['timestamp']
            if hasattr(t0, 'to_pydatetime'):
                t0 = t0.to_pydatetime()
                t1 = t1.to_pydatetime()
            if isinstance(t0, datetime) and isinstance(t1, datetime):
                sec = (t1 - t0).total_seconds()
                if sec > 0:
                    deltas.append(sec)
        if not deltas:
            return 252
        median_sec = float(np.median(deltas))
        if median_sec >= 20 * 3600:
            return 252
        if median_sec >= 3000:
            return 252 * 4
        if median_sec >= 1500:
            return 252 * 8
        if median_sec >= 600:
            return 252 * 16
        if median_sec >= 240:
            return 252 * 48
        return 252 * 240

    def _compute_benchmark_metrics(self, benchmark_df, strat_returns, annual_return, days):
        """对齐基准行情，计算基准收益、超额收益、Alpha 与 Beta。"""
        if benchmark_df is None or len(benchmark_df) < 2 or not self.equity_curve:
            return {}
        bdf = benchmark_df[['timestamp', 'close']].copy().sort_values('timestamp')
        eq_ts = pd.DataFrame({'timestamp': [e['timestamp'] for e in self.equity_curve]})
        merged = pd.merge_asof(eq_ts, bdf, on='timestamp', direction='backward').dropna(subset=['close'])
        if len(merged) < 2:
            return {}
        bench_closes = merged['close'].astype(float).values
        if bench_closes[0] <= 0:
            return {}
        bench_total_ret = (bench_closes[-1] - bench_closes[0]) / bench_closes[0]
        bench_annual_ret = (1 + bench_total_ret) ** (365 / (days or 1)) - 1
        bench_returns = pd.Series(bench_closes).pct_change().dropna()
        aligned = pd.concat([strat_returns.reset_index(drop=True), bench_returns.reset_index(drop=True)], axis=1).dropna()
        beta = 0.0
        if len(aligned) > 1:
            var_b = float(aligned.iloc[:, 1].var())
            if var_b > 0:
                cov = float(aligned.iloc[:, 0].cov(aligned.iloc[:, 1]))
                beta = cov / var_b
        alpha = annual_return - beta * bench_annual_ret
        return {
            'benchmark_return': round(bench_total_ret * 100, 4),
            'excess_return': round(((self.equity_curve[-1]['equity'] - self.initial_capital) / self.initial_capital - bench_total_ret) * 100, 4),
            'alpha': round(alpha * 100, 4),
            'beta': round(beta, 4),
        }

    def _calculate_statistics(self, benchmark_df=None):
        """计算回测统计指标"""
        final_value = self.equity_curve[-1]['equity']
        total_return = (final_value - self.initial_capital) / self.initial_capital

        # 年化收益率
        start_time = self.equity_curve[0]['timestamp']
        end_time = self.equity_curve[-1]['timestamp']
        if hasattr(start_time, 'to_pydatetime'):
            start_time = start_time.to_pydatetime()
            end_time = end_time.to_pydatetime()
        days = (end_time - start_time).days or 1
        annual_return = (1 + total_return) ** (365 / days) - 1

        # 最大回撤
        max_drawdown = max((e.get('drawdown', 0) for e in self.equity_curve), default=0) / 100.0

        # 夏普比率（按K线周期自适应年化因子）
        equity_values = [e['equity'] for e in self.equity_curve]
        returns = pd.Series(equity_values).pct_change().dropna()
        periods_per_year = self._infer_bars_per_year(self.equity_curve)
        sharpe = 0
        if len(returns) > 1 and returns.std() > 0:
            sharpe = (returns.mean() / returns.std()) * np.sqrt(periods_per_year)

        # Sortino / Calmar 比率
        downside = returns[returns < 0]
        sortino = 0
        if len(downside) > 1 and downside.std() > 0:
            sortino = (returns.mean() / downside.std()) * np.sqrt(periods_per_year)
        calmar = (annual_return / max_drawdown) if max_drawdown > 0 else 0

        # 胜率与盈亏比（仅统计卖出平仓单，不被买单稀释）
        sell_trades = [t for t in self.trades if t['direction'] == 'sell']
        win_trades = [t for t in sell_trades if t.get('profit_loss', 0) > 0]
        total_trades = len(sell_trades)
        win_rate = len(win_trades) / total_trades if total_trades > 0 else 0

        profits = [t['profit_loss'] for t in sell_trades if t.get('profit_loss', 0) > 0]
        losses = [t['profit_loss'] for t in sell_trades if t.get('profit_loss', 0) < 0]
        avg_profit = np.mean(profits) if profits else 0
        avg_loss = abs(np.mean(losses)) if losses else 0
        profit_loss_ratio = (avg_profit / avg_loss) if avg_loss > 0 else 0

        stats = {
            'initial_capital': self.initial_capital,
            'final_capital': round(final_value, 2),
            'total_return': round(total_return * 100, 4),
            'annual_return': round(annual_return * 100, 4),
            'sharpe_ratio': round(float(sharpe), 4),
            'sortino_ratio': round(float(sortino), 4),
            'calmar_ratio': round(float(calmar), 4),
            'max_drawdown': round(max_drawdown * 100, 4),
            'win_rate': round(win_rate * 100, 4),
            'profit_loss_ratio': round(float(profit_loss_ratio), 4),
            'total_trades': total_trades,
            'total_buys': len([t for t in self.trades if t['direction'] == 'buy']),
            'total_sells': total_trades,
            'total_commission': round(float(self.total_commission), 2),
            'total_stamp_duty': round(float(self.total_stamp_duty), 2),
            'total_transfer': round(float(self.total_transfer), 2),
            'trades': self.trades,
            'equity_curve': self.equity_curve,
        }
        stats.update(self._compute_benchmark_metrics(benchmark_df, returns, annual_return, days))
        return stats


class MultiStockBacktest:
    """多股票共享资金池组合回测"""

    def __init__(self, initial_capital=100000):
        self.initial_capital = initial_capital

    def run(self, strategy_type, data_dict, params=None, risk_config=None,
            commission_rate=0.0003, slippage_rate=0.001,
            stamp_duty_rate=0.0005, transfer_fee_rate=0.0001, benchmark_df=None):
        """将多只股票合并到共享资金池运行组合回测，同时产出分标的归因汇总。"""
        frames = []
        for stock_code, df in (data_dict or {}).items():
            if df is None or len(df) == 0:
                continue
            sub = df.copy()
            sub['stock_code'] = stock_code
            frames.append(sub)
        if not frames:
            return None

        merged_df = pd.concat(frames, ignore_index=True)
        rc = dict(risk_config or {})
        if 'max_position_pct' not in rc and len(frames) > 1:
            slots = min(len(frames), rc.get('max_positions', 20))
            rc['max_position_pct'] = round(95.0 / max(1, slots), 2)

        engine = BacktestEngine(
            strategy_type, params, self.initial_capital,
            commission_rate=commission_rate, slippage_rate=slippage_rate,
            risk_config=rc, stamp_duty_rate=stamp_duty_rate,
            transfer_fee_rate=transfer_fee_rate,
        )
        result = engine.run(merged_df, benchmark_df=benchmark_df)
        if not result:
            return None

        # 分标的归因统计
        by_stock = defaultdict(list)
        for t in result['trades']:
            by_stock[t['stock_code']].append(t)

        stock_results = []
        for code, tlist in sorted(by_stock.items()):
            sells = [t for t in tlist if t['direction'] == 'sell']
            wins = [t for t in sells if t.get('profit_loss', 0) > 0]
            realized = sum(t.get('profit_loss', 0) for t in sells)
            stock_results.append({
                'stock_code': code,
                'total_buys': len([t for t in tlist if t['direction'] == 'buy']),
                'total_trades': len(sells),
                'realized_pnl': round(float(realized), 2),
                'win_rate': round(len(wins) / len(sells) * 100, 4) if sells else 0.0,
            })

        result['stock_count'] = len(frames)
        result['stock_results'] = stock_results
        return result


def run_backtest(strategy_type, df, params=None, initial_capital=100000,
                 commission_rate=0.0003, slippage_rate=0.001, risk_config=None,
                 stamp_duty_rate=0.0005, transfer_fee_rate=0.0001, benchmark_df=None):
    """便捷方法：运行回测（risk_config 传组合级风控；benchmark_df 可选基准曲线对比）"""
    engine = BacktestEngine(
        strategy_type=strategy_type,
        params=params,
        initial_capital=initial_capital,
        commission_rate=commission_rate,
        slippage_rate=slippage_rate,
        risk_config=risk_config,
        stamp_duty_rate=stamp_duty_rate,
        transfer_fee_rate=transfer_fee_rate,
    )
    return engine.run(df, benchmark_df=benchmark_df)


def grid_search(strategy_type, data, param_grid, base_params=None, metric='total_return',
                initial_capital=100000, max_combos=60, risk_config=None,
                commission_rate=0.0003, slippage_rate=0.001,
                stamp_duty_rate=0.0005, transfer_fee_rate=0.0001, verbose=True):
    """参数网格搜索：遍历 param_grid 所有组合，逐组回测并按指标排名。

    :param data: 单标的 DataFrame（列: stock_code,timestamp,open,high,low,close,volume），
                 或多标的 dict {stock_code: DataFrame}（每只独立回测后汇总）。
    :param param_grid: 待搜索参数及取值，如 {'short_period': [5,10,20], 'long_period': [20,40,60]}
    :param base_params: 基础固定参数（与网格参数合并后传入策略）
    :param metric: 排序指标（默认 total_return）；支持 sharpe_ratio/win_rate/final_capital/
                   profit_loss_ratio（越大越好）、max_drawdown（越小越好）
    :param max_combos: 最大组合数上限（保护低配机器，超出截断到前 N 组）
    :return: {'metric','combo_count','valid_count','results':[{rank,params,...metrics}],'best':{...}|None}
    """
    keys = list(param_grid.keys())
    combos = list(product(*[param_grid[k] for k in keys]))
    if len(combos) > max_combos:
        logger.warning('网格搜索组合数 %d 超过 max_combos=%d，已截断到前 %d 组',
                       len(combos), max_combos, max_combos)
        combos = combos[:max_combos]

    is_multistock = isinstance(data, dict)
    metric_keys = ('total_return', 'final_capital', 'sharpe_ratio', 'max_drawdown',
                   'win_rate', 'profit_loss_ratio', 'total_trades')
    results = []
    for idx, combo in enumerate(combos, 1):
        params = dict(base_params or {})
        for k, v in zip(keys, combo):
            params[k] = v
        try:
            if is_multistock:
                res = MultiStockBacktest(initial_capital).run(
                    strategy_type, data, params,
                    risk_config=risk_config, commission_rate=commission_rate,
                    slippage_rate=slippage_rate, stamp_duty_rate=stamp_duty_rate,
                    transfer_fee_rate=transfer_fee_rate)
            else:
                res = run_backtest(
                    strategy_type, data, params=params,
                    initial_capital=initial_capital, risk_config=risk_config,
                    commission_rate=commission_rate, slippage_rate=slippage_rate,
                    stamp_duty_rate=stamp_duty_rate, transfer_fee_rate=transfer_fee_rate)
        except Exception as e:
            logger.error('参数组合 %s 回测异常: %s', params, e)
            continue
        if res is None:
            continue
        row = {'params': dict(params)}
        for mk in metric_keys:
            row[mk] = res.get(mk, 0)
        results.append(row)
        if verbose:
            logger.info('[%d/%d] %s -> 收益%.2f%% 夏普%.2f 回撤%.2f%%',
                        idx, len(combos), params, row['total_return'],
                        row['sharpe_ratio'], row['max_drawdown'])

    higher_is_better = {'total_return': True, 'final_capital': True, 'sharpe_ratio': True,
                        'win_rate': True, 'profit_loss_ratio': True, 'max_drawdown': False}
    reverse = higher_is_better.get(metric, True)
    results.sort(key=lambda r: r.get(metric, 0), reverse=reverse)
    for i, r in enumerate(results, 1):
        r['rank'] = i

    return {
        'metric': metric,
        'combo_count': len(combos),
        'valid_count': len(results),
        'results': results,
        'best': results[0] if results else None,
    }


def _slice_by_timestamps(data, start_ts, end_ts):
    """按时间区间切片单标的 DataFrame 或多标的 dict。"""
    if isinstance(data, dict):
        out = {}
        for code, df in data.items():
            sub = df[(df['timestamp'] >= start_ts) & (df['timestamp'] <= end_ts)].reset_index(drop=True)
            if len(sub) > 0:
                out[code] = sub
        return out
    return data[(data['timestamp'] >= start_ts) & (data['timestamp'] <= end_ts)].reset_index(drop=True)


def walk_forward_search(strategy_type, data, param_grid, base_params=None, metric='sharpe_ratio',
                        n_splits=3, train_ratio=0.7, initial_capital=100000, max_combos=30,
                        risk_config=None, commission_rate=0.0003, slippage_rate=0.001,
                        stamp_duty_rate=0.0005, transfer_fee_rate=0.0001):
    """Walk-Forward 样本内外滚动验证，防止网格寻优过拟合。

    把时间轴切分为 n_splits 个滚动窗口，每折先在样本内（train）寻优，再用最优参数跑样本外（test）。
    """
    is_multistock = isinstance(data, dict)
    if is_multistock:
        all_ts = sorted({ts for df in data.values() for ts in df['timestamp'].tolist()})
    else:
        all_ts = sorted(data['timestamp'].unique().tolist())

    total_bars = len(all_ts)
    if total_bars < 60 or n_splits < 1:
        return {'folds': [], 'valid_folds': 0, 'avg_oos_return': 0.0, 'avg_oos_sharpe': 0.0}

    window_size = max(40, int(total_bars / (n_splits * (1 - train_ratio) + train_ratio)))
    step = max(1, (total_bars - window_size) // max(1, n_splits - 1)) if n_splits > 1 else 0

    folds = []
    for idx in range(n_splits):
        win_start = min(idx * step, max(0, total_bars - window_size))
        win_end = min(total_bars - 1, win_start + window_size - 1)
        split_pos = win_start + int((win_end - win_start + 1) * train_ratio)
        if split_pos <= win_start + 20 or win_end - split_pos < 20:
            continue

        train_data = _slice_by_timestamps(data, all_ts[win_start], all_ts[split_pos - 1])
        test_data = _slice_by_timestamps(data, all_ts[split_pos], all_ts[win_end])

        gs = grid_search(
            strategy_type, train_data, param_grid, base_params=base_params,
            metric=metric, initial_capital=initial_capital, max_combos=max_combos,
            risk_config=risk_config, commission_rate=commission_rate,
            slippage_rate=slippage_rate, stamp_duty_rate=stamp_duty_rate,
            transfer_fee_rate=transfer_fee_rate, verbose=False,
        )
        best = gs.get('best')
        if not best:
            continue

        if is_multistock:
            oos = MultiStockBacktest(initial_capital).run(
                strategy_type, test_data, best['params'], risk_config=risk_config,
                commission_rate=commission_rate, slippage_rate=slippage_rate,
                stamp_duty_rate=stamp_duty_rate, transfer_fee_rate=transfer_fee_rate,
            )
        else:
            oos = run_backtest(
                strategy_type, test_data, params=best['params'],
                initial_capital=initial_capital, risk_config=risk_config,
                commission_rate=commission_rate, slippage_rate=slippage_rate,
                stamp_duty_rate=stamp_duty_rate, transfer_fee_rate=transfer_fee_rate,
            )
        if not oos:
            continue

        folds.append({
            'fold': idx + 1,
            'train_start': all_ts[win_start],
            'train_end': all_ts[split_pos - 1],
            'test_start': all_ts[split_pos],
            'test_end': all_ts[win_end],
            'best_params': best['params'],
            'in_sample_return': best['total_return'],
            'in_sample_sharpe': best['sharpe_ratio'],
            'out_of_sample_return': oos['total_return'],
            'out_of_sample_sharpe': oos['sharpe_ratio'],
            'out_of_sample_drawdown': oos['max_drawdown'],
            'out_of_sample_trades': oos['total_trades'],
        })

    valid = len(folds)
    avg_oos_ret = round(float(np.mean([f['out_of_sample_return'] for f in folds])), 4) if valid else 0.0
    avg_oos_sharpe = round(float(np.mean([f['out_of_sample_sharpe'] for f in folds])), 4) if valid else 0.0
    pos_folds = len([f for f in folds if f['out_of_sample_return'] > 0])
    return {
        'metric': metric,
        'n_splits': n_splits,
        'valid_folds': valid,
        'oos_positive_folds': pos_folds,
        'avg_oos_return': avg_oos_ret,
        'avg_oos_sharpe': avg_oos_sharpe,
        'folds': folds,
    }
