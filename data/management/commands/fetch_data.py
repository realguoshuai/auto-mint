"""数据采集命令。

用法示例：
  # 同步股票列表（首次必跑）
  python manage.py fetch_data --stocks

  # 拉取指定股票近一年日K（前复权）
  python manage.py fetch_data --daily --codes 000001,600519,601318 --days 250

  # 拉取指定股票近 5 天的 1 分钟K
  python manage.py fetch_data --minute --codes 000001 --period 1

  # 拉取实时行情快照（只保存本地已有的股票）
  python manage.py fetch_data --realtime --codes 000001,600519
"""
from django.core.management.base import BaseCommand, CommandError

from data import fetcher


class Command(BaseCommand):
    help = '从 akshare 采集行情数据入库（股票列表/日K/分钟K/实时行情）'

    def add_arguments(self, parser):
        parser.add_argument('--stocks', action='store_true', help='同步股票列表')
        parser.add_argument('--daily', action='store_true', help='拉取日K历史')
        parser.add_argument('--minute', action='store_true', help='拉取分钟K')
        parser.add_argument('--realtime', action='store_true', help='拉取实时行情快照')
        parser.add_argument('--codes', type=str, default='', help='股票代码，逗号分隔')
        parser.add_argument('--days', type=int, default=250, help='日K回溯交易日数（默认250）')
        parser.add_argument('--period', type=str, default='1', help='分钟K周期 1/5/15/30/60')
        parser.add_argument('--limit', type=int, default=None, help='股票列表仅同步前N只（调试）')

    def handle(self, *args, **opts):
        codes = [c.strip() for c in opts['codes'].split(',') if c.strip()]
        did_something = False

        if opts['stocks']:
            created, updated = fetcher.sync_stock_list(limit=opts['limit'])
            self.stdout.write(self.style.SUCCESS(f'股票列表: 新增 {created}, 更新 {updated}'))
            did_something = True

        if opts['daily']:
            if not codes:
                raise CommandError('--daily 需要 --codes 指定股票代码')
            result = fetcher.fetch_daily_bars(codes, days=opts['days'])
            for code, n in result.items():
                self.stdout.write(self.style.SUCCESS(f'日K {code}: {n} 条'))
            did_something = True

        if opts['minute']:
            if not codes:
                raise CommandError('--minute 需要 --codes 指定股票代码')
            result = fetcher.fetch_minute_bars(codes, period=opts['period'])
            for code, n in result.items():
                self.stdout.write(self.style.SUCCESS(f'分钟K {code}: {n} 条'))
            did_something = True

        if opts['realtime']:
            n = fetcher.fetch_realtime_quotes(codes or None)
            self.stdout.write(self.style.SUCCESS(f'实时行情: {n} 条'))
            did_something = True

        if not did_something:
            self.stdout.write(self.style.WARNING(
                '未指定动作。可用: --stocks / --daily / --minute / --realtime（配合 --codes）'))
