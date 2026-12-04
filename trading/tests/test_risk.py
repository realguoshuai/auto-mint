"""A 股交易日历、连续竞价时段与涨跌停风控单元测试。

运行：
    venv\\Scripts\\python.exe manage.py test trading.tests.test_risk
"""
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from data.models import DailyBar, RealtimeQuote, Stock
from trading.models import Account, DailyPnL, Order, Trade
from trading.risk import (
    assess_order,
    calc_price_limits,
    check_daily_loss,
    check_price_limit,
    get_price_limit_pct,
    is_near_market_close,
    is_trading_day,
    is_trading_session,
)


class TradingCalendarAndSessionTest(SimpleTestCase):
    def test_weekday_and_weekend(self):
        # 2026-12-04 为周五，2026-12-05 为周六
        self.assertTrue(is_trading_day(date(2026, 12, 4), trade_dates=set()))
        self.assertFalse(is_trading_day(date(2026, 12, 5), trade_dates=set()))

    @override_settings(A_SHARE_HOLIDAYS=['2026-10-01'])
    def test_configured_holiday_blocked(self):
        self.assertFalse(is_trading_day(date(2026, 10, 1)))
        self.assertFalse(is_trading_session(datetime(2026, 10, 1, 10, 0)))
        self.assertFalse(is_near_market_close(now=datetime(2026, 10, 1, 14, 57)))

    def test_trading_session_windows(self):
        # 2026-12-04 周五
        with mock.patch('trading.risk.is_trading_day', return_value=True):
            self.assertFalse(is_trading_session(datetime(2026, 12, 4, 9, 25)))
            self.assertTrue(is_trading_session(datetime(2026, 12, 4, 9, 30)))
            self.assertTrue(is_trading_session(datetime(2026, 12, 4, 11, 30)))
            self.assertFalse(is_trading_session(datetime(2026, 12, 4, 12, 0)))
            self.assertTrue(is_trading_session(datetime(2026, 12, 4, 13, 0)))
            self.assertTrue(is_trading_session(datetime(2026, 12, 4, 15, 0)))
            self.assertFalse(is_trading_session(datetime(2026, 12, 4, 15, 1)))


class PriceLimitCalculationTest(SimpleTestCase):
    def test_board_limit_percentages(self):
        self.assertEqual(get_price_limit_pct('600519', '贵州茅台'), Decimal('0.10'))
        self.assertEqual(get_price_limit_pct('300750', '宁德时代'), Decimal('0.20'))
        self.assertEqual(get_price_limit_pct('688981', '中芯国际'), Decimal('0.20'))
        self.assertEqual(get_price_limit_pct('600000', '*ST示例'), Decimal('0.05'))
        self.assertEqual(get_price_limit_pct('300001', 'ST创业'), Decimal('0.05'))

    def test_calc_price_limits_rounding(self):
        down, up = calc_price_limits(Decimal('10.00'), '000001', '平安银行')
        self.assertEqual(down, Decimal('9.00'))
        self.assertEqual(up, Decimal('11.00'))

        down20, up20 = calc_price_limits(Decimal('10.00'), '300750', '宁德时代')
        self.assertEqual(down20, Decimal('8.00'))
        self.assertEqual(up20, Decimal('12.00'))

    def test_check_price_limit_blocks_only_limit_buy_and_limit_sell(self):
        # 主板 10%：昨收 10.00 -> 涨停 11.00，跌停 9.00
        ok, _ = check_price_limit('000001', 'buy', Decimal('11.00'), pre_close=Decimal('10.00'), stock_name='平安银行')
        self.assertFalse(ok)
        ok, _ = check_price_limit('000001', 'sell', Decimal('11.00'), pre_close=Decimal('10.00'), stock_name='平安银行')
        self.assertTrue(ok)  # 涨停允许卖出止盈

        ok, _ = check_price_limit('000001', 'sell', Decimal('9.00'), pre_close=Decimal('10.00'), stock_name='平安银行')
        self.assertFalse(ok)
        ok, _ = check_price_limit('000001', 'buy', Decimal('9.00'), pre_close=Decimal('10.00'), stock_name='平安银行')
        self.assertTrue(ok)  # 跌停允许抄底买入

        # 无昨收价不误拦
        ok, _ = check_price_limit('000001', 'buy', Decimal('11.00'), pre_close=0, stock_name='平安银行')
        self.assertTrue(ok)


class AssessOrderPriceLimitIntegrationTest(TestCase):
    def setUp(self):
        self.acc = Account.objects.create(
            account_id='mock_risk_001', name='风控测试', broker='mock', is_active=True,
        )
        self.stock = Stock.objects.create(code='000001', name='平安银行', exchange='SZ')
        self.gem = Stock.objects.create(code='300750', name='宁德时代', exchange='SZ')
        RealtimeQuote.objects.create(
            stock=self.stock, timestamp=timezone.now(),
            price=11.00, open=10.50, high=11.00, low=10.40,
            pre_close=10.00, volume=10000, amount=100000,
        )
        DailyBar.objects.create(
            stock=self.gem, date=date(2026, 12, 3),
            open=100, high=102, low=98, close=100.00, volume=10000, amount=1000000,
        )

    def test_assess_order_blocks_limit_up_buy(self):
        fake_broker = mock.MagicMock()
        fake_broker._connected = True
        fake_broker.get_account_info.return_value = {'cash': 100000, 'total_assets': 100000, 'positions': []}
        with mock.patch('trading.risk._broker_of', return_value=fake_broker):
            ok, reason, _ = assess_order(self.acc, '000001', 'buy', 11.00, quantity=100)
            self.assertFalse(ok)
            self.assertIn('涨停', reason)

            # 创业板回退 DailyBar.close=100.00，20% 涨停价 120.00
            ok2, reason2, _ = assess_order(self.acc, '300750', 'buy', 120.00, quantity=100)
            self.assertFalse(ok2)
            self.assertIn('涨停', reason2)

            # 正常价格 119.00 通过
            ok3, _, qty3 = assess_order(self.acc, '300750', 'buy', 119.00, quantity=100)
            self.assertTrue(ok3)
            self.assertEqual(qty3, 100)


class DailyLossCircuitBreakerTest(TestCase):
    def setUp(self):
        self.acc = Account.objects.create(
            account_id='mock_loss_001', name='熔断测试', broker='mock',
            is_active=True, max_daily_loss_pct=Decimal('3.00'),
        )
        self.stock = Stock.objects.create(code='600519', name='测试股票', exchange='SH')

    def test_realized_loss_without_prior_daily_pnl_triggers_breaker(self):
        # 首日无历史 DailyPnL：日内买入 50000 后止损卖出 46500（已实现亏损 3500+费用），当前无持仓(floating=0)
        buy_order = Order.objects.create(
            account=self.acc, stock=self.stock, order_id='OB1',
            direction='buy', price=50, quantity=1000, status='filled',
        )
        sell_order = Order.objects.create(
            account=self.acc, stock=self.stock, order_id='OS1',
            direction='sell', price=46.5, quantity=1000, status='filled',
        )
        now = timezone.now()
        Trade.objects.create(
            account=self.acc, order=buy_order, stock=self.stock, trade_id='TB1',
            direction='buy', price=50, quantity=1000, amount=50000, commission=15, timestamp=now,
        )
        Trade.objects.create(
            account=self.acc, order=sell_order, stock=self.stock, trade_id='TS1',
            direction='sell', price=46.5, quantity=1000, amount=46500, commission=14, stamp_duty=23, timestamp=now,
        )
        info = {'cash': 96448, 'total_assets': 96448, 'positions': []}
        hit, loss_pct, day_pnl = check_daily_loss(self.acc, info=info)
        self.assertTrue(hit)
        self.assertLess(day_pnl, Decimal('-3500'))
        self.assertGreater(loss_pct, Decimal('3.0'))

    def test_prior_daily_pnl_baseline_triggers_breaker(self):
        # 昨日总资产 100000，今日止损后总资产 96900（亏损 3.1% >= 3% 阈值）
        DailyPnL.objects.create(
            account=self.acc, date=timezone.localdate() - timedelta(days=1),
            total_assets=Decimal('100000.00'), cash=Decimal('100000.00'), market_value=Decimal('0'),
        )
        info = {'cash': 96900, 'total_assets': 96900, 'positions': []}
        hit, loss_pct, day_pnl = check_daily_loss(self.acc, info=info)
        self.assertTrue(hit)
        self.assertEqual(day_pnl, Decimal('-3100.00'))
        self.assertEqual(loss_pct, Decimal('3.1'))

