"""订单状态同步命令：把券商侧成交 / 订单状态回写本地 DB（订单全生命周期）。

用法：
  python manage.py sync_orders --account mock_001
  python manage.py sync_orders --all
  python manage.py sync_orders            # 默认同步所有启用账户
"""
from django.core.management.base import BaseCommand
from trading.models import Account
from trading.order_sync import sync_order_status


class Command(BaseCommand):
    help = '同步订单状态与成交记录（订单全生命周期）'

    def add_arguments(self, parser):
        parser.add_argument('--account', type=str, default=None, help='指定账户ID')
        parser.add_argument('--all', action='store_true', help='同步所有启用账户（默认行为）')

    def handle(self, *args, **opts):
        if opts['account']:
            accounts = list(Account.objects.filter(account_id=opts['account']))
        else:
            accounts = list(Account.objects.filter(is_active=True))
        if not accounts:
            self.stdout.write(self.style.WARNING('无匹配账户。'))
            return
        for acc in accounts:
            try:
                r = sync_order_status(acc)
                self.stdout.write(self.style.SUCCESS(f'{acc.name}: {r}'))
            except Exception as e:
                self.stdout.write(self.style.ERROR(f'{acc.name} 同步失败: {e}'))
