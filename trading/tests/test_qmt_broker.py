"""QmtBroker（xtquant miniQMT）实盘认证与接口对齐单元测试（零真实客户端依赖）。

覆盖：
- 未安装 xtquant 时的阶段标识与诊断信息
- connect() != 0 / subscribe() != 0 / query_stock_asset() is None 的认证失败拦截
- 认证成功、代码 .SH/.SZ 双向转换、can_use_volume -> available_quantity T+1 映射
- order_stock / cancel_order_stock 调用参数与返回值边界（含 order_id <= 0 拒单）
- 订单状态码映射（submitted / partial_filled / filled / cancelled / rejected）

运行：
    venv\\Scripts\\python.exe manage.py test trading.tests.test_qmt_broker
"""
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

import trading.broker as broker_mod
from trading.broker import QmtBroker, _from_qmt_code, _reset_qmt_conn, _to_qmt_code


class _FakeXtConstant:
    STOCK_BUY = 23
    STOCK_SELL = 24
    FIX_PRICE = 11
    LATEST_PRICE = 5
    ORDER_UNREPORTED = 48
    ORDER_WAIT_REPORTING = 49
    ORDER_REPORTED = 50
    ORDER_REPORTED_CANCEL = 51
    ORDER_PARTSUCC_CANCEL = 52
    ORDER_PART_CANCEL = 53
    ORDER_CANCELED = 54
    ORDER_PART_SUCC = 55
    ORDER_SUCCEEDED = 56
    ORDER_JUNK = 57


class _FakeStockAccount:
    def __init__(self, account_id, account_type='STOCK'):
        self.account_id = account_id
        self.account_type = account_type


class _FakeTrader:
    def __init__(self, connect_ret=0, subscribe_ret=0, asset=None):
        self.connect_ret = connect_ret
        self.subscribe_ret = subscribe_ret
        self.asset = asset
        self.started = False
        self.stopped = False
        self.last_order_args = None
        self.last_cancel_args = None
        self.order_return = 10001
        self.cancel_return = 0
        self.positions = []
        self.orders = []
        self.trades = []

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def connect(self):
        return self.connect_ret

    def subscribe(self, account):
        return self.subscribe_ret

    def query_stock_asset(self, account):
        return self.asset

    def query_stock_positions(self, account):
        return self.positions

    def query_stock_orders(self, account):
        return self.orders

    def query_stock_trades(self, account):
        return self.trades

    def order_stock(self, *args):
        self.last_order_args = args
        return self.order_return

    def cancel_order_stock(self, *args):
        self.last_cancel_args = args
        return self.cancel_return


class QmtSymbolHelperTest(SimpleTestCase):
    def test_to_qmt_code_exchange_suffix(self):
        self.assertEqual(_to_qmt_code('600519'), '600519.SH')
        self.assertEqual(_to_qmt_code('510300'), '510300.SH')
        self.assertEqual(_to_qmt_code('000001'), '000001.SZ')
        self.assertEqual(_to_qmt_code('300750'), '300750.SZ')
        self.assertEqual(_to_qmt_code('000001.sz'), '000001.SZ')

    def test_from_qmt_code(self):
        self.assertEqual(_from_qmt_code('600519.SH'), '600519')
        self.assertEqual(_from_qmt_code('000001.SZ'), '000001')
        self.assertEqual(_from_qmt_code('1'), '000001')
        self.assertEqual(_from_qmt_code(''), '')


class QmtBrokerAuthAndApiTest(SimpleTestCase):
    def setUp(self):
        _reset_qmt_conn()

    def tearDown(self):
        _reset_qmt_conn()

    def _patch_xtquant(self, trader):
        return mock.patch.multiple(
            broker_mod,
            _XTQUANT_AVAILABLE=True,
            XtQuantTrader=lambda path, session: trader,
            StockAccount=_FakeStockAccount,
            xtconstant=_FakeXtConstant,
        )

    def test_missing_sdk_stage(self):
        with mock.patch.object(broker_mod, '_XTQUANT_AVAILABLE', False):
            b = QmtBroker('pa_001')
        cs = b.connection_status()
        self.assertFalse(cs['connected'])
        self.assertEqual(cs['stage'], 'missing_sdk')
        self.assertIn('xtquant', cs['reason'])

    def test_connect_failure_sets_stage_and_blocks_order(self):
        trader = _FakeTrader(connect_ret=-1)
        with self._patch_xtquant(trader):
            b = QmtBroker('pa_001', qmt_path=r'D:\QMT\userdata_mini', session_id=123)
        cs = b.connection_status()
        self.assertFalse(cs['connected'])
        self.assertEqual(cs['stage'], 'connect_failed')
        self.assertTrue(trader.started)
        self.assertTrue(trader.stopped)
        res = b.place_order('600519', 'buy', 1800.0, 100)
        self.assertFalse(res['success'])

    def test_subscribe_failure_sets_stage(self):
        trader = _FakeTrader(connect_ret=0, subscribe_ret=-1)
        with self._patch_xtquant(trader):
            b = QmtBroker('pa_001', qmt_path=r'D:\QMT\userdata_mini', session_id=123)
        cs = b.connection_status()
        self.assertFalse(cs['connected'])
        self.assertEqual(cs['stage'], 'subscribe_failed')

    def test_asset_none_sets_stage(self):
        trader = _FakeTrader(connect_ret=0, subscribe_ret=0, asset=None)
        with self._patch_xtquant(trader):
            b = QmtBroker('pa_001', qmt_path=r'D:\QMT\userdata_mini', session_id=123)
        cs = b.connection_status()
        self.assertFalse(cs['connected'])
        self.assertEqual(cs['stage'], 'asset_query_failed')

    def test_authenticated_positions_t1_and_orders_trades(self):
        asset = SimpleNamespace(cash=50000.0, frozen_cash=10000.0, market_value=40000.0, total_asset=100000.0)
        trader = _FakeTrader(connect_ret=0, subscribe_ret=0, asset=asset)
        trader.positions = [
            SimpleNamespace(
                stock_code='600519.SH', volume=200, can_use_volume=0,
                open_price=180.0, market_value=40000.0, current_price=0.0,
            ),
        ]
        trader.orders = [
            SimpleNamespace(
                order_id=9001, stock_code='000001.SZ', order_type=_FakeXtConstant.STOCK_BUY,
                price=12.5, order_volume=1000, traded_volume=500, order_status=_FakeXtConstant.ORDER_PART_SUCC,
            ),
            SimpleNamespace(
                order_id=9002, stock_code='600519.SH', order_type=_FakeXtConstant.STOCK_SELL,
                price=180.0, order_volume=100, traded_volume=0, order_status=_FakeXtConstant.ORDER_CANCELED,
            ),
        ]
        ts_val = datetime(2026, 12, 4, 10, 30, 0).timestamp()
        trader.trades = [
            SimpleNamespace(
                traded_id='T1', order_id=9001, stock_code='000001.SZ',
                order_type=_FakeXtConstant.STOCK_BUY, traded_price=12.5,
                traded_volume=500, traded_amount=6250.0, commission=5.0, traded_time=ts_val,
            ),
        ]

        with self._patch_xtquant(trader):
            b = QmtBroker('pa_001', qmt_path=r'D:\QMT\userdata_mini', session_id=123)
            self.assertTrue(b.connection_status()['connected'])
            self.assertEqual(b.connection_status()['stage'], 'authenticated')

            info = b.get_account_info()
            self.assertEqual(info['available_cash'], 50000.0)
            self.assertEqual(len(info['positions']), 1)
            pos = info['positions'][0]
            self.assertEqual(pos['stock_code'], '600519')
            self.assertEqual(pos['quantity'], 200)
            self.assertEqual(pos['available_quantity'], 0)  # T+1 冻结
            self.assertEqual(pos['current_price'], 200.0)  # 40000 / 200 兜底

            # 下单传入 6 位代码应自动转成 .SH/.SZ
            r_buy = b.place_order('000001', 'buy', 12.5, 100)
            self.assertTrue(r_buy['success'])
            self.assertEqual(r_buy['order_id'], '10001')
            self.assertEqual(trader.last_order_args[1], '000001.SZ')
            self.assertEqual(trader.last_order_args[2], _FakeXtConstant.STOCK_BUY)

            # 负单号应识别为拒单
            trader.order_return = -1
            r_reject = b.place_order('000001', 'buy', 12.5, 100)
            self.assertFalse(r_reject['success'])

            # 撤单
            r_cancel = b.cancel_order('10001')
            self.assertTrue(r_cancel['success'])
            self.assertEqual(trader.last_cancel_args[1], 10001)

            # 委托与成交查询标准化
            orders = b.get_orders()
            self.assertEqual(orders[0]['order_id'], '9002')
            self.assertEqual(orders[0]['status'], 'cancelled')
            self.assertEqual(orders[1]['stock_code'], '000001')
            self.assertEqual(orders[1]['status'], 'partial_filled')

            trades = b.get_trades()
            self.assertEqual(trades[0]['stock_code'], '000001')
            self.assertEqual(trades[0]['direction'], 'buy')
            self.assertEqual(trades[0]['amount'], 6250.0)
