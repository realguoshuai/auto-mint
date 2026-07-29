import pandas as pd
import numpy as np
from decimal import Decimal
from datetime import datetime, timedelta
from collections import defaultdict
import logging

from strategy.engine import get_strategy, STRATEGY_REGISTRY

logger = logging.getLogger(__name__)


class BacktestEngine:
    """回测引擎"""

    def __init__(self, strategy_type, params=None, initial_capital=100000,
                 commission_rate=0.0003, slippage_rate=0.001):
        self.strategy = get_strategy(strategy_type, params)
        self.initial_capital = initial_capital
        self.capital = initial_capital
        self.commission_rate = commission_rate
        self.slippage_rate = slippage_rate
        self.cash = initial_capital
        self.positions = {}
        self.trades = []
        self.equity_curve = []
        self.total_commission = Decimal(0)
        self.total_stamp_duty = Decimal(0)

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

        # 按时间顺序处理每个K线
        for i in range(len(df)):
            row = df.iloc[i]
            timestamp = row['timestamp']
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
        """买入"""
        stock_code = row.get('stock_code', '000000')
        if stock_code in self.positions and self.positions[stock_code]['quantity'] > 0:
            return

        max_cost = self.cash * 0.95
        quantity = int(max_cost / price / 100) * 100
        if quantity < 100:
            return

        amount = quantity * price
        commission = max(amount * self.commission_rate, 5)
        total_cost = amount + commission

        if total_cost > self.cash:
            quantity = int((self.cash - commission) / price / 100) * 100
            if quantity < 100:
                return
            amount = quantity * price
            commission = max(amount * self.commission_rate, 5)
            total_cost = amount + commission

        self.cash -= total_cost
        self.positions[stock_code] = {
            'quantity': quantity,
            'avg_cost': price,
            'current_price': price,
            'market_value': amount,
            'unrealized_pnl': 0,
        }

        self.trades.append({
            'timestamp': row['timestamp'],
            'stock_code': stock_code,
            'direction': 'buy',
            'price': price,
            'quantity': quantity,
            'amount': amount,
            'commission': commission,
            'profit_loss': 0,
        })

        self.total_commission += Decimal(str(commission))

    def _sell(self, signal, price, row):
        """卖出"""
        stock_code = row.get('stock_code', '000000')
        if stock_code not in self.positions:
            return

        pos = self.positions[stock_code]
        quantity = pos['quantity']
        amount = quantity * price
        commission = max(amount * self.commission_rate, 5)
        stamp_duty = amount * 0.001
        total_cost = commission + stamp_duty

        cost_basis = quantity * pos['avg_cost']
        profit_loss = amount - total_cost - cost_basis
        profit_loss_pct = profit_loss / cost_basis * 100 if cost_basis > 0 else 0

        self.cash += amount - total_cost
        del self.positions[stock_code]

        self.trades.append({
            'timestamp': row['timestamp'],
            'stock_code': stock_code,
            'direction': 'sell',
            'price': price,
            'quantity': quantity,
            'amount': amount,
            'commission': commission,
            'stamp_duty': stamp_duty,
            'profit_loss': profit_loss,
            'profit_loss_pct': profit_loss_pct,
        })

        self.total_commission += Decimal(str(commission))
        self.total_stamp_duty += Decimal(str(stamp_duty))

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

    def run(self, strategy_type, data_dict, params=None):
        """对多只股票分别运行回测后汇总"""
        results = []
        for stock_code, df in data_dict.items():
            engine = BacktestEngine(strategy_type, params, self.initial_capital)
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
                 commission_rate=0.0003, slippage_rate=0.001):
    """便捷方法：运行回测"""
    engine = BacktestEngine(
        strategy_type=strategy_type,
        params=params,
        initial_capital=initial_capital,
        commission_rate=commission_rate,
        slippage_rate=slippage_rate,
    )
    return engine.run(df)