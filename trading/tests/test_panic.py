"""紧急停止（kill switch）视图测试。

验证 AccountViewSet.panic：
- 真实执行：撤销全部未成交委托 + 关闭 auto_execute（不依赖券商真实连接，broker 调用为尽力而为）
- 演练预览(dry_run)：只返回将影响的单/仓，不撤单、不关自动交易

用 Django 自带 test runner 运行：
    venv\\Scripts\\python.exe manage.py test trading.tests.test_panic
"""
from django.test import TestCase
from rest_framework.test import APIClient

from trading.models import Account, Order
from data.models import Stock


class PanicKillSwitchTest(TestCase):
    def setUp(self):
        self.acc = Account.objects.create(
            account_id='mock_panic_001', name='紧急停止测试账户',
            broker='mock', is_active=True, auto_execute=True,
        )
        self.stock = Stock.objects.create(code='600519', name='测试股')
        Order.objects.create(
            account=self.acc, stock=self.stock, order_type='limit',
            direction='buy', price=1800.0, quantity=100,
            status='submitted', order_id='MOCK_PANIC_1',
        )
        self.client = APIClient()

    def test_panic_real_disables_auto_and_cancels(self):
        url = f'/api/accounts/{self.acc.id}/panic/'
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['auto_execute_disabled'], True)
        self.assertEqual(data['cancelled'], 1)
        # DB 状态：自动交易已关、委托已撤
        self.acc.refresh_from_db()
        self.assertFalse(self.acc.auto_execute)
        self.assertEqual(Order.objects.get(order_id='MOCK_PANIC_1').status, 'cancelled')

    def test_panic_dry_run_is_preview_only(self):
        url = f'/api/accounts/{self.acc.id}/panic/'
        resp = self.client.post(url, {'dry_run': True}, format='json')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['dry_run'])
        # 演练：不关自动交易、不撤单
        self.acc.refresh_from_db()
        self.assertTrue(self.acc.auto_execute)
        self.assertEqual(Order.objects.get(order_id='MOCK_PANIC_1').status, 'submitted')
