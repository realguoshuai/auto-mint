"""扫描全部启用策略的当日信号。

用法：
  # 扫描一次（最常用，可被 Windows 任务计划程序定时调用）
  python manage.py scan_signals

  # 持续扫描：每 180 秒一次（适合长时间挂机，替代 Celery，零额外依赖）
  python manage.py scan_signals --loop --interval 180
"""
import time
import logging

from django.core.management.base import BaseCommand
from django.utils import timezone

from strategy.scanner import scan_all

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = '扫描全部启用策略，生成当日待执行信号'

    def add_arguments(self, parser):
        parser.add_argument('--loop', action='store_true', help='持续扫描模式')
        parser.add_argument('--interval', type=int, default=180, help='持续扫描间隔(秒)')

    def handle(self, *args, **options):
        loop = options['loop']
        interval = max(30, options['interval'])

        def run_once():
            day = timezone.localdate()
            summary = scan_all(trade_date=day, save=True)
            total_created = sum(s.get('created', 0) for s in summary)
            self.stdout.write(
                self.style.SUCCESS(
                    f"[{timezone.now():%H:%M:%S}] 扫描完成：{len(summary)} 个策略，"
                    f"新增信号 {total_created} 条"
                )
            )
            for s in summary:
                if s.get('reason'):
                    self.stdout.write(f"  - {s['strategy']}: {s['reason']}")
                else:
                    self.stdout.write(
                        f"  - {s['strategy']}: 信号 {s.get('total_signals',0)} / "
                        f"新增 {s.get('created',0)} / 跳过 {s.get('skipped',0)} / 错误 {s.get('errors',0)}"
                    )

        run_once()
        if loop:
            self.stdout.write(self.style.WARNING(f'进入持续扫描模式，每 {interval} 秒一次（Ctrl+C 退出）'))
            try:
                while True:
                    time.sleep(interval)
                    run_once()
            except KeyboardInterrupt:
                self.stdout.write(self.style.WARNING('已停止扫描'))
