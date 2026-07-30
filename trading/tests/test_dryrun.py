"""DRY_RUN 演练模式安全网冒烟测试（零 DB 依赖，SimpleTestCase + mock 隔离）。

覆盖：
- resolve_dry_run 四种输入解析（未传 / True / False / 0）
- 三个 broker 的 place_order(dry_run=True) 不碰券商、不改内存态、不依赖客户端连接
- execute_signal(dry_run=True) 对实盘账户绝不实例化 broker / 不报单 / 不落库

用 Django 自带 test runner 运行（无需安装 pytest）：
    venv/Scripts/python.exe manage.py test trading.tests.test_dryrun
"""
import unittest
from decimal import Decimal
from unittest import mock

from django.test import SimpleTestCase
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

import strategy.execution as execution
from strategy.execution import execute_signal
from trading.broker import EastMoneyBroker, MockBroker, QmtBroker
from trading.utils import resolve_dry_run


class FakeAccount:
    """最小账户替身：只暴露 execute_signal 读到的属性。"""

    def __init__(self, broker='pa', account_id='pa_001', name='平安', max_positions=5):
        self.broker = broker
        self.account_id = account_id
        self.name = name
        self.max_positions = max_positions


class FakeSignal:
    """最小信号替身：status=pending / buy / 有 price 与 stock.code。"""

    status = 'pending'
    signal_type = 'buy'
    price = 1800.0
    id = 1

    def __init__(self, code='600519'):
        self.stock = type('S', (), {'code': code})()


def _drf_request(payload):
    """构造一个带 JSON body 的 DRF Request，供 resolve_dry_run 解析。"""
    wsgi = APIRequestFactory().post('/x/', payload, format='json')
    return Request(wsgi, parsers=[JSONParser()])


class ResolveDryRunTest(SimpleTestCase):
    def test_default_falls_back_to_settings(self):
        # 未传 dry_run -> 回退 settings.AUTO_MINT_DRY_RUN（默认 True，保护实盘）
        self.assertTrue(resolve_dry_run(_drf_request({})))

    def test_explicit_true(self):
        self.assertTrue(resolve_dry_run(_drf_request({'dry_run': True})))

    def test_explicit_false(self):
        self.assertFalse(resolve_dry_run(_drf_request({'dry_run': False})))

    def test_explicit_zero_is_false(self):
        self.assertFalse(resolve_dry_run(_drf_request({'dry_run': 0})))


class BrokerDryRunTest(SimpleTestCase):
    def test_mock_dry_run_no_state_change(self):
        b = MockBroker('mock_001', 100000)
        r = b.place_order('600519', 'buy', 1800.0, 100, dry_run=True)
        self.assertTrue(r['success'])
        self.assertTrue(r['dry_run'])
        self.assertEqual(b.cash, Decimal('100000'))
        self.assertEqual(len(b.orders), 0)

    def test_qmt_dry_run_without_connection(self):
        # 沙箱无 xt_trader（_connected=False），但 dry_run 仍应成功且不依赖客户端
        b = QmtBroker('pa_001')
        r = b.place_order('600519', 'buy', 1800.0, 100, dry_run=True)
        self.assertTrue(r['success'])
        self.assertTrue(r['dry_run'])
        self.assertIsNone(r['order_id'])

    def test_eastmoney_dry_run_without_client(self):
        # 沙箱无 easytrader（_user=None），但 dry_run 仍应成功
        b = EastMoneyBroker('em_001')
        r = b.place_order('600519', 'buy', 1800.0, 100, dry_run=True)
        self.assertTrue(r['success'])
        self.assertTrue(r['dry_run'])


class ExecuteSignalDryRunTest(SimpleTestCase):
    def test_dry_run_never_instantiates_broker(self):
        # 实盘账户 + dry_run：风控预演(assess_order)后直接返回，
        # 绝不调用 get_broker（不碰券商）、不报单、不落库、不消耗信号。
        called = {'n': 0}

        def fake_get(*a, **k):
            called['n'] += 1
            raise AssertionError('演练模式不应调用 get_broker')

        with mock.patch.object(execution, 'get_broker', side_effect=fake_get), \
                mock.patch.object(execution, 'assess_order', return_value=(True, 'ok', 100)):
            ok, payload = execute_signal(
                FakeSignal(), FakeAccount(), price=1800.0, quantity=100, dry_run=True)

        self.assertTrue(ok)
        self.assertTrue(payload['dry_run'])
        self.assertIsNone(payload['order_id'])
        self.assertEqual(called['n'], 0)  # 关键断言：演练模式绝不实例化 broker

    def test_dry_run_payload_fields(self):
        with mock.patch.object(execution, 'get_broker', side_effect=AssertionError), \
                mock.patch.object(execution, 'assess_order', return_value=(True, 'ok', 100)):
            _, payload = execute_signal(
                FakeSignal('600519'), FakeAccount(name='平安实盘'),
                price=1800.0, quantity=100, dry_run=True)
        self.assertEqual(payload['stock_code'], '600519')
        self.assertEqual(payload['direction'], 'buy')
        self.assertEqual(payload['quantity'], 100)
        self.assertEqual(payload['price'], 1800.0)
        self.assertEqual(payload['account'], '平安实盘')


if __name__ == '__main__':
    unittest.main()
