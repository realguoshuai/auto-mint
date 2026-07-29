"""半自动交易守护命令：扫描信号 -> 自动买入（受 auto_execute / 每日上限 / 风控闸门约束）。

用法：
  python manage.py auto_trade --account mock_001
  python manage.py auto_trade --loop --interval 60          # 对所有开启 auto_execute 的账户
  python manage.py auto_trade --account mock_001 --side buy # 默认仅买入（入场），卖出由风控离场层处理
"""
import time
from django.utils import timezone
from django.core.management.base import BaseCommand
from strategy.models import Signal
from strategy.scanner import scan_all
from strategy.execution import execute_signal
from trading.models import Account, Order


class Command(BaseCommand):
    help = '半自动：扫描信号并自动执行（受账户 auto_execute / 每日上限 / 风控闸门约束）'

    def add_arguments(self, parser):
        parser.add_argument('--account', type=str, default=None, help='指定账户ID（不填则对所有开启自动交易的账户）')
        parser.add_argument('--loop', action='store_true', help='循环运行')
        parser.add_argument('--interval', type=int, default=60, help='循环间隔秒数')
        parser.add_argument('--side', type=str, default='buy', choices=['buy', 'sell', 'both'], help='自动执行方向（默认仅买入）')

    def handle(self, *args, **opts):
        if opts['account']:
            accounts = list(Account.objects.filter(account_id=opts['account']))
        else:
            accounts = list(Account.objects.filter(auto_execute=True, is_active=True))
        if not accounts:
            self.stdout.write(self.style.WARNING('无开启自动交易的账户，或未找到指定账户。'))
            return

        if opts['loop']:
            self.stdout.write(f'自动交易循环启动，间隔 {opts["interval"]}s，Ctrl+C 停止。')
            try:
                while True:
                    for acc in accounts:
                        self.run_cycle(acc, opts['side'], opts['interval'])
                    time.sleep(opts['interval'])
            except KeyboardInterrupt:
                self.stdout.write('已停止。')
        else:
            for acc in accounts:
                self.run_cycle(acc, opts['side'])

    def run_cycle(self, account, side, interval=0):
        if not account.auto_execute:
            self.stdout.write(f'{account.name} 未开启自动交易，跳过')
            return
        today = timezone.localdate()
        limit = account.max_daily_trades
        done = Order.objects.filter(account=account, created_at__date=today).count()
        if limit and done >= limit:
            self.stdout.write(self.style.WARNING(f'{account.name} 已达每日上限 {limit}，跳过'))
            return

        scan_all(trade_date=today, save=True)
        executed = 0
        for sig in Signal.objects.filter(status='pending', signal_type=side).select_related('stock'):
            if limit and (done + executed) >= limit:
                self.stdout.write(self.style.WARNING(f'{account.name} 达每日上限，余下信号跳过'))
                break
            success, payload = execute_signal(sig, account)
            if success:
                executed += 1
                self.stdout.write(self.style.SUCCESS(
                    f'自动买入 {payload["stock_code"]} {payload["quantity"]}股 @ {payload["price"]} ({account.name})'))
            else:
                self.stdout.write(f'跳过 {sig.stock.code}: {payload.get("message")}')
        self.stdout.write(f'>> {account.name} 本轮自动执行 {executed} 笔')
