"""订单生命周期同步与超时自动撤单单元测试。

运行：
    venv\\Scripts\\python.exe manage.py test trading.tests.test_order_sync
"""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from data.models import Stock
from trading.models import Account, Order, Trade
from trading.order_sync import sync_order_status


class OrderSyncAndTimeoutTest(TestCase):
    def setUp(self):
        self.mock_acc = Account.objects.create(
            account_id='mock_sync_001', name='同步测试', broker='mock', is_active=True,
        )
        self.pa_acc = Account.objects.create(
            account_id='pa_sync_001', name='平安同步测试', broker='pa', is_active=True,
        )
        self.stock = Stock.objects.create(code='000001', name='平安银行', exchange='SZ')

    def test_sync_trades_updates_partial_and_filled_idempotently(self):
        order = Order.objects.create(
            account=self.mock_acc, stock=self.stock, order_id='ORD_1',
            order_type='limit', direction='buy', price=Decimal('10.00'),
            quantity=200, status='submitted',
        )
        fake_broker = mock.MagicMock()
        fake_broker.get_orders.return_value = []
        fake_broker.get_trades.return_value = [{
            'trade_id': 'TR_1', 'order_id': 'ORD_1', 'stock_code': '000001',
            'direction': 'buy', 'price': 10.0, 'quantity': 100, 'amount': 1000.0,
            'commission': 5.0, 'stamp_duty': 0.0, 'timestamp': timezone.now(),
        }]

        with mock.patch('trading.order_sync.get_broker', return_value=fake_broker):
            res1 = sync_order_status(self.mock_acc, timeout_seconds=0)
            res2 = sync_order_status(self.mock_acc, timeout_seconds=0)  # 幂等重跑

        self.assertEqual(res1['trades_synced'], 1)
        self.assertEqual(res2['trades_synced'], 1)
        self.assertEqual(Trade.objects.filter(order=order).count(), 1)
        order.refresh_from_db()
        self.assertEqual(order.status, 'partial_filled')
        self.assertEqual(order.filled_quantity, 100)

    def test_timed_out_limit_order_cancelled(self):
        old_order = Order.objects.create(
            account=self.mock_acc, stock=self.stock, order_id='ORD_OLD',
            order_type='limit', direction='buy', price=Decimal('10.00'),
            quantity=100, status='submitted',
        )
        Order.objects.filter(pk=old_order.pk).update(
            created_at=timezone.now() - timedelta(seconds=300)
        )
        fresh_order = Order.objects.create(
            account=self.mock_acc, stock=self.stock, order_id='ORD_FRESH',
            order_type='limit', direction='buy', price=Decimal('10.00'),
            quantity=100, status='submitted',
        )

        fake_broker = mock.MagicMock()
        fake_broker.get_orders.return_value = []
        fake_broker.get_trades.return_value = []
        fake_broker.cancel_order.return_value = {'success': True, 'message': 'ok'}

        with mock.patch('trading.order_sync.get_broker', return_value=fake_broker), \
                mock.patch('trading.order_sync.notify'):
            res = sync_order_status(self.mock_acc, timeout_seconds=180)

        self.assertEqual(res['orders_timed_out'], 1)
        fake_broker.cancel_order.assert_called_once_with('ORD_OLD')
        old_order.refresh_from_db()
        fresh_order.refresh_from_db()
        self.assertEqual(old_order.status, 'cancelled')
        self.assertEqual(fresh_order.status, 'submitted')

    def test_dry_run_skips_real_broker_cancel(self):
        old_order = Order.objects.create(
            account=self.pa_acc, stock=self.stock, order_id='ORD_PA_OLD',
            order_type='limit', direction='buy', price=Decimal('10.00'),
            quantity=100, status='submitted',
        )
        Order.objects.filter(pk=old_order.pk).update(
            created_at=timezone.now() - timedelta(seconds=300)
        )
        fake_broker = mock.MagicMock()
        fake_broker.get_orders.return_value = []
        fake_broker.get_trades.return_value = []

        with mock.patch('trading.order_sync.get_broker', return_value=fake_broker):
            res = sync_order_status(self.pa_acc, timeout_seconds=180, dry_run=True)

        self.assertEqual(res['orders_timed_out'], 0)
        fake_broker.cancel_order.assert_not_called()
        old_order.refresh_from_db()
        self.assertEqual(old_order.status, 'submitted')
