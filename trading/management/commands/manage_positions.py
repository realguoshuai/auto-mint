"""持仓止损/止盈监控命令。

用法：
  python manage.py manage_positions                 # 检查全部启用账户并自动平仓
  python manage.py manage_positions --account mock_001
  python manage.py manage_positions --dry-run       # 只报告会触发哪些，不下单
  python manage.py manage_positions --loop --interval 30   # 每 30 秒循环监控

说明：
  mock 账户持仓在后端进程内存中，需与交易服务同一进程才能看到最新状态；
  实盘（QMT/东财）持仓由券商客户端提供，可独立常驻此命令做守护进程。
"""
import time

from django.core.management.base import BaseCommand

from trading.exits import manage_positions
from trading.notifications import notify


class Command(BaseCommand):
    help = '监控持仓止损/止盈并自动平仓'

    def add_arguments(self, parser):
        parser.add_argument('--account', type=str, default=None, help='指定账户ID，如 mock_001')
        parser.add_argument('--loop', action='store_true', help='循环监控')
        parser.add_argument('--interval', type=int, default=30, help='循环间隔秒数')
        parser.add_argument('--dry-run', action='store_true', help='只报告触发项，不下单')
        parser.add_argument('--notify', action='store_true', help='触发时推送通知（止损/止盈/移动止盈）')

    def _run(self, account, dry_run, do_notify):
        results = manage_positions(account_id=account, dry_run=dry_run)
        for item in results:
            acc = item['account']
            for a in item['actions']:
                if a.get('error'):
                    self.stdout.write(self.style.ERROR(f'  [{acc}] 错误: {a["error"]}'))
                    continue
                if a.get('dry_run'):
                    self.stdout.write(self.style.WARNING(
                        f'  [{acc}] {a["stock_code"]} {a["action"]} '
                        f'现价={a["price"]} 可用={a["available"]} (演练，未下单)'))
                    if do_notify:
                        notify(f'风控演练触发：{a["action"]}', f'{a["stock_code"]} 现价={a["price"]} 可用={a["available"]}（未下单）',
                               level='warning', account=acc)
                elif a.get('ok'):
                    self.stdout.write(self.style.SUCCESS(
                        f'  [{acc}] {a["stock_code"]} {a["action"]} '
                        f'现价={a["price"]} 可用={a["available"]} 单号={a["order_id"]}'))
                    if do_notify and a.get('action'):
                        notify(f'风控离场触发：{a["action"]}', f'{a["stock_code"]} 现价={a["price"]} 可用={a["available"]} 单号={a["order_id"]}',
                               level='warning', account=acc)
                else:
                    self.stdout.write(self.style.ERROR(
                        f'  [{acc}] {a["stock_code"]} {a["action"]} 未成交: {a.get("message")}'))

    def handle(self, *args, **options):
        account = options['account']
        dry_run = options['dry_run']
        do_notify = options['notify']
        if options['loop']:
            self.stdout.write(self.style.WARNING('进入循环监控，Ctrl+C 退出...'))
            try:
                while True:
                    self._run(account, dry_run, do_notify)
                    time.sleep(options['interval'])
            except KeyboardInterrupt:
                self.stdout.write(self.style.WARNING('已停止监控'))
        else:
            self._run(account, dry_run, do_notify)
