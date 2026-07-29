import numpy as np
import pandas as pd
from decimal import Decimal
from datetime import datetime, timedelta
import logging

logger = logging.getLogger(__name__)


def sma(data, period):
    """简单移动平均线"""
    return pd.Series(data).rolling(window=period).mean().values


def ema(data, period):
    """指数移动平均线"""
    return pd.Series(data).ewm(span=period, adjust=False).mean().values


def rsi(data, period=14):
    """RSI指标"""
    series = pd.Series(data)
    delta = series.diff()
    gain = delta.where(delta > 0, 0)
    loss = -delta.where(delta < 0, 0)
    avg_gain = gain.rolling(window=period).mean()
    avg_loss = loss.rolling(window=period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    return rsi.values


def macd(data, fast=12, slow=26, signal=9):
    """MACD指标"""
    ema_fast = ema(data, fast)
    ema_slow = ema(data, slow)
    dif = ema_fast - ema_slow
    dea = ema(dif, signal)
    macd_bar = 2 * (dif - dea)
    return dif, dea, macd_bar


def bollinger_bands(data, period=20, std_dev=2):
    """布林带"""
    series = pd.Series(data)
    middle = series.rolling(window=period).mean()
    std = series.rolling(window=period).std()
    upper = middle + std_dev * std
    lower = middle - std_dev * std
    return upper.values, middle.values, lower.values


def momentum(data, period=10):
    """动量指标"""
    return pd.Series(data).diff(period).values


def atr(high, low, close, period=14):
    """平均真实波幅"""
    high_series = pd.Series(high)
    low_series = pd.Series(low)
    close_series = pd.Series(close)
    tr1 = high_series - low_series
    tr2 = (high_series - close_series.shift()).abs()
    tr3 = (low_series - close_series.shift()).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    return tr.rolling(window=period).mean().values


class BaseStrategy:
    """策略基类"""

    def __init__(self, name, params=None):
        self.name = name
        self.params = params or {}
        logger.info(f"初始化策略: {name}, 参数: {params}")

    def generate_signals(self, df):
        """生成交易信号，子类必须实现"""
        raise NotImplementedError

    def get_params(self):
        return self.params


class SMACrossStrategy(BaseStrategy):
    """均线交叉策略"""

    def __init__(self, params=None):
        default_params = {
            'short_period': 5,
            'long_period': 20,
            'min_volume_ratio': 0.8,
        }
        if params:
            default_params.update(params)
        super().__init__('均线交叉', default_params)

    def generate_signals(self, df):
        if df is None or len(df) < self.params['long_period']:
            return []

        close = df['close'].values
        short_sma = sma(close, self.params['short_period'])
        long_sma = sma(close, self.params['long_period'])

        signals = []
        for i in range(1, len(df)):
            if pd.isna(short_sma[i]) or pd.isna(long_sma[i]):
                continue

            last_short = short_sma[i - 1]
            last_long = long_sma[i - 1]
            curr_short = short_sma[i]
            curr_long = long_sma[i]

            # 金叉：短期均线上穿长期均线
            if last_short <= last_long and curr_short > curr_long:
                signals.append({
                    'type': 'buy',
                    'price': float(df.iloc[i]['close']),
                    'timestamp': df.iloc[i]['timestamp'],
                    'strength': float(abs(curr_short - curr_long) / curr_long * 100),
                    'reason': f"金叉: MA{self.params['short_period']}上穿MA{self.params['long_period']}",
                })
            # 死叉：短期均线下穿长期均线
            elif last_short >= last_long and curr_short < curr_long:
                signals.append({
                    'type': 'sell',
                    'price': float(df.iloc[i]['close']),
                    'timestamp': df.iloc[i]['timestamp'],
                    'strength': float(abs(curr_short - curr_long) / curr_long * 100),
                    'reason': f"死叉: MA{self.params['short_period']}下穿MA{self.params['long_period']}",
                })

        return signals


class RSIStrategy(BaseStrategy):
    """RSI均值回归策略"""

    def __init__(self, params=None):
        default_params = {
            'rsi_period': 14,
            'overbought': 70,
            'oversold': 30,
            'take_profit_pct': 3.0,
            'stop_loss_pct': 2.0,
        }
        if params:
            default_params.update(params)
        super().__init__('RSI均值回归', default_params)

    def generate_signals(self, df):
        if df is None or len(df) < self.params['rsi_period'] + 1:
            return []

        close = df['close'].values
        rsi_values = rsi(close, self.params['rsi_period'])
        overbought = self.params['overbought']
        oversold = self.params['oversold']

        signals = []
        for i in range(1, len(rsi_values)):
            if pd.isna(rsi_values[i]) or pd.isna(rsi_values[i - 1]):
                continue

            # RSI从超卖区回到超卖线上方 -> 买入
            if rsi_values[i - 1] <= oversold and rsi_values[i] > oversold:
                overshoot = oversold - rsi_values[i - 1]
                signals.append({
                    'type': 'buy',
                    'price': float(df.iloc[i]['close']),
                    'timestamp': df.iloc[i]['timestamp'],
                    'strength': float(min(overshoot * 2, 100)),
                    'reason': f"RSI超卖反弹: {rsi_values[i]:.1f}",
                })
            # RSI从超买区回到超买线下方 -> 卖出
            elif rsi_values[i - 1] >= overbought and rsi_values[i] < overbought:
                overshoot = rsi_values[i - 1] - overbought
                signals.append({
                    'type': 'sell',
                    'price': float(df.iloc[i]['close']),
                    'timestamp': df.iloc[i]['timestamp'],
                    'strength': float(min(overshoot * 2, 100)),
                    'reason': f"RSI超买回落: {rsi_values[i]:.1f}",
                })

        return signals


class MACDStrategy(BaseStrategy):
    """MACD策略"""

    def __init__(self, params=None):
        default_params = {
            'fast_period': 12,
            'slow_period': 26,
            'signal_period': 9,
        }
        if params:
            default_params.update(params)
        super().__init__('MACD', default_params)

    def generate_signals(self, df):
        if df is None or len(df) < self.params['slow_period'] + self.params['signal_period']:
            return []

        close = df['close'].values
        dif, dea, macd_bar = macd(close, self.params['fast_period'],
                                   self.params['slow_period'], self.params['signal_period'])

        signals = []
        for i in range(1, len(macd_bar)):
            if pd.isna(macd_bar[i]) or pd.isna(macd_bar[i - 1]):
                continue

            # MACD金叉：MACD线上穿信号线
            if macd_bar[i - 1] < 0 and macd_bar[i] >= 0:
                signals.append({
                    'type': 'buy',
                    'price': float(df.iloc[i]['close']),
                    'timestamp': df.iloc[i]['timestamp'],
                    'strength': float(min(abs(macd_bar[i]) * 10, 100)),
                    'reason': f"MACD金叉: {macd_bar[i]:.2f}",
                })
            # MACD死叉：MACD线下穿信号线
            elif macd_bar[i - 1] > 0 and macd_bar[i] <= 0:
                signals.append({
                    'type': 'sell',
                    'price': float(df.iloc[i]['close']),
                    'timestamp': df.iloc[i]['timestamp'],
                    'strength': float(min(abs(macd_bar[i]) * 10, 100)),
                    'reason': f"MACD死叉: {macd_bar[i]:.2f}",
                })

        return signals


class BollingerStrategy(BaseStrategy):
    """布林带策略"""

    def __init__(self, params=None):
        default_params = {
            'period': 20,
            'std_dev': 2,
        }
        if params:
            default_params.update(params)
        super().__init__('布林带', default_params)

    def generate_signals(self, df):
        if df is None or len(df) < self.params['period']:
            return []

        close = df['close'].values
        upper, middle, lower = bollinger_bands(
            close, self.params['period'], self.params['std_dev']
        )

        signals = []
        for i in range(1, len(df)):
            if pd.isna(upper[i]) or pd.isna(lower[i]):
                continue

            curr_close = float(df.iloc[i]['close'])
            prev_close = float(df.iloc[i - 1]['close'])

            # 价格从下轨下方回到下轨上方 -> 买入
            if prev_close <= lower[i - 1] and curr_close > lower[i]:
                signals.append({
                    'type': 'buy',
                    'price': curr_close,
                    'timestamp': df.iloc[i]['timestamp'],
                    'strength': float(min((middle[i] - curr_close) / middle[i] * 100, 100)),
                    'reason': f"触及下轨反弹: {curr_close:.2f}",
                })
            # 价格从上轨上方回到上轨下方 -> 卖出
            elif prev_close >= upper[i - 1] and curr_close < upper[i]:
                signals.append({
                    'type': 'sell',
                    'price': curr_close,
                    'timestamp': df.iloc[i]['timestamp'],
                    'strength': float(min((curr_close - middle[i]) / middle[i] * 100, 100)),
                    'reason': f"触及上轨回落: {curr_close:.2f}",
                })

        return signals


class MomentumStrategy(BaseStrategy):
    """动量突破策略"""

    def __init__(self, params=None):
        default_params = {
            'momentum_period': 10,
            'threshold': 3.0,
        }
        if params:
            default_params.update(params)
        super().__init__('动量突破', default_params)

    def generate_signals(self, df):
        if df is None or len(df) < self.params['momentum_period'] + 1:
            return []

        close = df['close'].values
        vol = df['volume'].values if 'volume' in df.columns else None
        mom = momentum(close, self.params['momentum_period'])
        threshold = self.params['threshold'] / 100

        signals = []
        for i in range(self.params['momentum_period'], len(mom)):
            if pd.isna(mom[i]):
                continue

            momentum_pct = mom[i] / close[i - self.params['momentum_period']]

            # 正动量突破阈值 -> 买入
            if momentum_pct > threshold:
                volume_ok = True
                if vol is not None and i > 0:
                    avg_vol = np.mean(vol[max(0, i - 10):i])
                    volume_ok = vol[i] > avg_vol * 0.8

                if volume_ok:
                    signals.append({
                        'type': 'buy',
                        'price': float(close[i]),
                        'timestamp': df.iloc[i]['timestamp'],
                        'strength': float(min(momentum_pct * 1000, 100)),
                        'reason': f"动量突破: {momentum_pct * 100:.2f}%",
                    })
            # 负动量突破阈值 -> 卖出
            elif momentum_pct < -threshold:
                signals.append({
                    'type': 'sell',
                    'price': float(close[i]),
                    'timestamp': df.iloc[i]['timestamp'],
                    'strength': float(min(abs(momentum_pct) * 1000, 100)),
                    'reason': f"动量跌破: {momentum_pct * 100:.2f}%",
                })

        return signals


class MeanReversionStrategy(BaseStrategy):
    """均值回归策略"""

    def __init__(self, params=None):
        default_params = {
            'lookback_period': 20,
            'entry_std': 2.0,
            'exit_std': 0.5,
        }
        if params:
            default_params.update(params)
        super().__init__('均值回归', default_params)

    def generate_signals(self, df):
        if df is None or len(df) < self.params['lookback_period']:
            return []

        close = df['close'].values
        series = pd.Series(close)
        mean = series.rolling(window=self.params['lookback_period']).mean()
        std = series.rolling(window=self.params['lookback_period']).std()
        z_scores = (series - mean) / std.replace(0, np.nan)

        signals = []
        for i in range(1, len(df)):
            if pd.isna(z_scores[i]) or pd.isna(z_scores[i - 1]):
                continue

            z = z_scores[i]
            prev_z = z_scores[i - 1]

            # Z-score低于-2.0且回升 -> 买入
            if prev_z <= -self.params['entry_std'] and z > prev_z:
                signals.append({
                    'type': 'buy',
                    'price': float(df.iloc[i]['close']),
                    'timestamp': df.iloc[i]['timestamp'],
                    'strength': float(min(abs(z) * 20, 100)),
                    'reason': f"均值回归买入: Z={z:.2f}",
                })
            # Z-score高于2.0且回落 -> 卖出
            elif prev_z >= self.params['entry_std'] and z < prev_z:
                signals.append({
                    'type': 'sell',
                    'price': float(df.iloc[i]['close']),
                    'timestamp': df.iloc[i]['timestamp'],
                    'strength': float(min(abs(z) * 20, 100)),
                    'reason': f"均值回归卖出: Z={z:.2f}",
                })

        return signals


# 策略注册表
STRATEGY_REGISTRY = {
    'sma_cross': SMACrossStrategy,
    'rsi': RSIStrategy,
    'macd': MACDStrategy,
    'bollinger': BollingerStrategy,
    'momentum': MomentumStrategy,
    'mean_reversion': MeanReversionStrategy,
}


def get_strategy(strategy_type, params=None):
    """根据类型获取策略实例"""
    strategy_class = STRATEGY_REGISTRY.get(strategy_type)
    if strategy_class is None:
        raise ValueError(f"未知策略类型: {strategy_type}")
    return strategy_class(params)


def generate_signals(strategy_type, df, params=None):
    """便捷方法：根据策略类型和K线数据生成信号"""
    strategy = get_strategy(strategy_type, params)
    return strategy.generate_signals(df)