"""回测引擎单元测试（防未来函数、T+1、动态止损/止盈、共享资金池组合、基准与Walk-Forward）。

运行：
    venv\\Scripts\\python.exe manage.py test backtest.tests
"""
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from django.test import SimpleTestCase

from backtest.engine import (
    BacktestEngine,
    MultiStockBacktest,
    run_backtest,
    walk_forward_search,
)


def _make_trend_df(code='000001', n=60, start_dt=None, freq_minutes=1440,
                   closes=None, opens=None):
    start_dt = start_dt or datetime(2026, 1, 1, 9, 30)
    if closes is None:
        # 先跌后涨再跌，制造明显均线金叉与死叉
        x = np.linspace(0, 3 * np.pi, n)
        closes = 20.0 - 4.0 * np.sin(x)
    if opens is None:
        opens = closes
    rows = []
    for i in range(n):
        c = float(closes[i])
        o = float(opens[i])
        rows.append({
            'stock_code': code,
            'timestamp': start_dt + timedelta(minutes=i * freq_minutes),
            'open': o,
            'high': max(o, c) * 1.01,
            'low': min(o, c) * 0.99,
            'close': c,
            'volume': 100000,
        })
    return pd.DataFrame(rows)


class BacktestNoLookaheadAndMetricsTest(SimpleTestCase):
    def test_next_open_execution_avoids_lookahead_and_populates_drawdown(self):
        # 构造第 25 根金叉，第 26 根开盘价明显不同，验证以次根 open 成交而非当根 close
        closes = [20.0] * 20 + [19.0, 18.0, 17.0, 18.0, 21.0, 22.0] + [23.0] * 14
        opens = list(closes)
        # 在后面可能发生信号之后的开盘价放显著特征值
        for i in range(21, len(opens)):
            opens[i] = closes[i] + 0.5

        df = _make_trend_df(n=len(closes), closes=closes, opens=opens)
        res = run_backtest(
            'sma_cross', df,
            params={'short_period': 3, 'long_period': 10},
            risk_config={'block_suspended': False, 'slippage_rate': 0.0},
            slippage_rate=0.0,
        )
        self.assertIsNotNone(res)
        first_buy = next(t for t in res['trades'] if t['direction'] == 'buy')
        # 找到买入成交日对应的 bar，成交价应等于该 bar 的 open（而不是前一根信号 bar 的 close）
        bar_row = df[df['timestamp'] == first_buy['timestamp']].iloc[0]
        self.assertAlmostEqual(first_buy['price'], float(bar_row['open']), places=4)
        self.assertNotAlmostEqual(first_buy['price'], float(bar_row['close']), places=4)
        # 资金曲线含回撤字段且存在所需新指标
        self.assertIn('sortino_ratio', res)
        self.assertIn('calmar_ratio', res)
        self.assertTrue(any(e['drawdown'] >= 0 for e in res['equity_curve']))

    def test_win_rate_not_diluted_by_buy_trades(self):
        # 单边上涨后触发止盈，确保胜率按卖出平仓笔数计算（应为 100%，不是 50%）
        closes = [10.0] * 15 + [9.0, 8.5, 9.5, 11.0, 12.0, 13.5, 15.0] + [15.5] * 15
        df = _make_trend_df(n=len(closes), closes=closes)
        res = run_backtest(
            'sma_cross', df,
            params={'short_period': 3, 'long_period': 8},
            risk_config={'block_suspended': False, 'take_profit_pct': 10.0, 'stop_loss_pct': 20.0},
        )
        self.assertIsNotNone(res)
        self.assertGreaterEqual(res['total_trades'], 1)
        self.assertEqual(res['win_rate'], 100.0)

    def test_daily_vs_minute_sharpe_scaling_differs(self):
        # 日线与分钟线使用不同年化周期数，验证自适应周期识别
        daily_df = _make_trend_df(n=80, freq_minutes=1440)
        min_df = _make_trend_df(n=80, freq_minutes=1)
        eq_daily = [{'timestamp': ts} for ts in daily_df['timestamp']]
        eq_min = [{'timestamp': ts} for ts in min_df['timestamp']]
        self.assertEqual(BacktestEngine._infer_bars_per_year(eq_daily), 252)
        self.assertEqual(BacktestEngine._infer_bars_per_year(eq_min), 252 * 240)


class PortfolioBenchmarkAndWalkForwardTest(SimpleTestCase):
    def test_multistock_shared_capital_and_unique_timestamps(self):
        df1 = _make_trend_df(code='000001', n=60)
        df2 = _make_trend_df(code='600519', n=60)
        bench = _make_trend_df(code='000300', n=60)
        res = MultiStockBacktest(initial_capital=100000).run(
            'sma_cross',
            {'000001': df1, '600519': df2},
            params={'short_period': 3, 'long_period': 10},
            risk_config={'block_suspended': False},
            benchmark_df=bench,
        )
        self.assertIsNotNone(res)
        self.assertEqual(res['initial_capital'], 100000)
        self.assertEqual(res['stock_count'], 2)
        ts_list = [e['timestamp'] for e in res['equity_curve']]
        self.assertEqual(len(ts_list), len(set(ts_list)))  # 资金曲线时间戳严格唯一
        self.assertIn('benchmark_return', res)
        self.assertIn('alpha', res)
        self.assertIn('beta', res)

    def test_walk_forward_search_produces_oos_folds(self):
        x = np.linspace(0, 10 * np.pi, 180)
        closes = 20.0 - 4.0 * np.sin(x)
        df = _make_trend_df(code='000001', n=180, closes=closes)
        wf = walk_forward_search(
            'sma_cross', df,
            param_grid={'short_period': [3, 5], 'long_period': [10, 15]},
            n_splits=2, train_ratio=0.65,
            risk_config={'block_suspended': False},
        )
        self.assertGreaterEqual(wf['valid_folds'], 1)
        self.assertIn('avg_oos_return', wf)
        self.assertIn('out_of_sample_return', wf['folds'][0])
