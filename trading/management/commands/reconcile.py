"""日终对账命令：将券商实时持仓/资金同步回数据库。

用法：
  python manage.py reconcile --account mock_001
  python manage.py reconcile --all
"""
from django.core.management.base import BaseCommand
from trading.models import Account
from trading.reconcile import reconcile_account


class Command(BaseCommand):
    help = '日终对账：将券商实时持仓/资金同步回数据库（Position / DailyPnL / 资金快照）'

    def add_arguments(self, parser):
        parser.add_argument('--account', type=str, default=None, help='指定账户ID')
        parser.add_argument('--all', action='store_true', help='对所有账户对账')

    def handle(self, *args, **opts):
        if opts['all']:
            accounts = Account.objects.filter(is_active=True)
        elif opts['account']:
            accounts = Account.objects.filter(account_id=opts['account'])
        else:
            self.stdout.write(self.style.WARNING('请指定 --account <id> 或 --all'))
            return

        if not accounts:
            self.stdout.write(self.style.WARNING('未找到账户。'))
            return

        for acc in accounts:
            try:
                r = reconcile_account(acc)
                self.stdout.write(self.style.SUCCESS(
                    f'{acc.name}: 持仓{r["positions_upserted"]} 清仓{r["positions_closed"]} '
                    f'总资产{r["total_assets"]:.2f} 当日盈亏{r["daily_pnl"]:.2f}'))
            except Exception as e:
                self.stdout.write(self.style.ERROR(f'{acc.name} 对账失败：{e}'))
