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
    """回测引擎（成交逻辑与实盘组合级风控对齐）"""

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
        self.cash = initial_capital
        self.positions = {}
        self.trades = []
        self.equity_curve = []
        self.total_commission = Decimal(0)
        self.total_stamp_duty = Decimal(0)
        self.total_transfer = Decimal(0)
        self._last_date = None
        self.day_start_equity = initial_capital

    def run(self, df):
        """运行回测"""
        if df is None or len(df) < 30:
            return None

        df = df.sort_values('timestamp').reset_index(drop=True)
        signals = self.strategy.generate_signals(df)

        self.cash = self.initial_capital
        self.positions = {}
        self.trades = []
        self.equity_curve = []
        self.total_commission = Decimal(0)
        self.total_stamp_duty = Decimal(0)
        self.total_transfer = Decimal(0)
        self._last_date = None
        self.day_start_equity = self.initial_capital

        # 按时间顺序处理每个K线
        for i in range(len(df)):
            row = df.iloc[i]
            timestamp = row['timestamp']
            # T+1 解冻 + 当日权益基准（用于日亏损熔断）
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
            close = float(row['close'])
            high = float(row.get('high', close))
            low = float(row.get('low', close))

            # 更新持仓市值
            for code in self.positions:
                pos = self.positions[code]
                pos['current_price'] = close
                pos['market_value'] = pos['quantity'] * close
                pos['unrealized_pnl'] = pos['market_value'] - pos['quantity'] * pos['avg_cost']

            # 检查止损
            self._check_stop_loss(row)

            # 检查当前时间是否有信号
            current_signals = [s for s in signals if s['timestamp'] == timestamp]
            for signal in current_signals:
                self._execute_signal(signal, row)

            # 记录资金曲线
            total_value = self.cash
            for pos in self.positions.values():
                total_value += pos['market_value']
            self.equity_curve.append({
                'timestamp': timestamp,
                'equity': total_value,
                'cash': self.cash,
                'market_value': total_value - self.cash,
                'drawdown': 0,
            })

        if not self.equity_curve or not self.trades:
            return None

        # 计算统计指标
        result = self._calculate_statistics()
        return result

    def _execute_signal(self, signal, row):
        """执行交易信号"""
        close = float(row['close'])
        signal_price = signal['price']
        price = signal_price * (1 + self.slippage_rate if signal['type'] == 'buy'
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

        # 单票仓位上限%（组合约束）
        if self.max_position_pct < 100:
            equity = self._equity() + amount
            pct = (amount / equity * 100) if equity > 0 else 0
            if pct > self.max_position_pct:
                logger.info(f"买入拦截(单票仓位 {pct:.1f}% > {self.max_position_pct}%): {stock_code}")
                return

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

    def _check_stop_loss(self, row):
        """检查止损"""
        for code in list(self.positions.keys()):
            pos = self.positions[code]
            loss_pct = (pos['current_price'] - pos['avg_cost']) / pos['avg_cost']
            # 止损 -10%
            if loss_pct < -0.10:
                logger.info(f"止损触发: {code}, 亏损: {loss_pct * 100:.2f}%")
                self._sell({
                    'type': 'sell',
                    'price': pos['current_price'],
                    'strength': 100,
                }, pos['current_price'] * 0.99, row)

    def _calculate_statistics(self):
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
        equity_values = [e['equity'] for e in self.equity_curve]
        peak = equity_values[0]
        max_drawdown = 0
        for v in equity_values:
            if v > peak:
                peak = v
            dd = (peak - v) / peak
            if dd > max_drawdown:
                max_drawdown = dd

        # 夏普比率
        returns = pd.Series(equity_values).pct_change().dropna()
        sharpe = 0
        if len(returns) > 1 and returns.std() > 0:
            sharpe = (returns.mean() / returns.std()) * np.sqrt(252 * 240)  # 分钟级

        # 胜率
        win_trades = [t for t in self.trades if t.get('profit_loss', 0) > 0]
        win_rate = len(win_trades) / len(self.trades) if self.trades else 0

        # 盈亏比
        profits = [t['profit_loss'] for t in self.trades if t.get('profit_loss', 0) > 0]
        losses = [t['profit_loss'] for t in self.trades if t.get('profit_loss', 0) < 0]
        avg_profit = np.mean(profits) if profits else 0
        avg_loss = abs(np.mean(losses)) if losses else 1
        profit_loss_ratio = avg_profit / avg_loss if avg_loss > 0 else 0
        total_trades = len([t for t in self.trades if t['direction'] == 'sell'])

        return {
            'initial_capital': self.initial_capital,
            'final_capital': round(final_value, 2),
            'total_return': round(total_return * 100, 4),
            'annual_return': round(annual_return * 100, 4),
            'sharpe_ratio': round(sharpe, 4),
            'max_drawdown': round(max_drawdown * 100, 4),
            'win_rate': round(win_rate * 100, 4),
            'profit_loss_ratio': round(profit_loss_ratio, 4),
            'total_trades': total_trades,
            'total_buys': len([t for t in self.trades if t['direction'] == 'buy']),
            'total_sells': len([t for t in self.trades if t['direction'] == 'sell']),
            'trades': self.trades,
            'equity_curve': self.equity_curve,
        }


class MultiStockBacktest:
    """多股票回测"""

    def __init__(self, initial_capital=100000):
        self.initial_capital = initial_capital

    def run(self, strategy_type, data_dict, params=None, risk_config=None,
            commission_rate=0.0003, slippage_rate=0.001,
            stamp_duty_rate=0.0005, transfer_fee_rate=0.0001):
        """对多只股票分别运行回测后汇总（风控/费率参数对齐实盘并透传）"""
        results = []
        for stock_code, df in data_dict.items():
            engine = BacktestEngine(
                strategy_type, params, self.initial_capital,
                commission_rate=commission_rate, slippage_rate=slippage_rate,
                risk_config=risk_config, stamp_duty_rate=stamp_duty_rate,
                transfer_fee_rate=transfer_fee_rate,
            )
            result = engine.run(df)
            if result:
                result['stock_code'] = stock_code
                results.append(result)

        if not results:
            return None

        # 汇总
        total_initial = sum(r['initial_capital'] for r in results)
        total_final = sum(r['final_capital'] for r in results)
        total_return = (total_final - total_initial) / total_initial
        avg_sharpe = np.mean([r['sharpe_ratio'] for r in results])
        avg_drawdown = np.mean([r['max_drawdown'] for r in results])

        return {
            'initial_capital': total_initial,
            'final_capital': round(total_final, 2),
            'total_return': round(total_return * 100, 4),
            'sharpe_ratio': round(avg_sharpe, 4),
            'max_drawdown': round(avg_drawdown, 4),
            'stock_count': len(results),
            'stock_results': results,
        }


def run_backtest(strategy_type, df, params=None, initial_capital=100000,
                 commission_rate=0.0003, slippage_rate=0.001, risk_config=None,
                 stamp_duty_rate=0.0005, transfer_fee_rate=0.0001):
    """便捷方法：运行回测（risk_config 传组合级风控；stamp_duty_rate/transfer_fee_rate 为费率参数）"""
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
    return engine.run(df)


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
