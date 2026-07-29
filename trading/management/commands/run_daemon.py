"""无人值守守护进程：编排 扫描信号→自动执行→止损监控→订单同步→日终对账。

把分散的半自动命令整合为一个可常驻循环：
  - 交易轮（--trade-interval，默认 60s）：run_trade_cycle() 扫描信号+自动下单+订单同步
  - 风控轮（--monitor-interval，默认 30s）：manage_positions() 止损/止盈/移动止盈自动离场
  - 收盘对账（交易日 15:00 后且当日未对账）：reconcile 全部账户
  - 单实例锁（pid 文件）防重复运行
  - SIGINT/SIGTERM 优雅退出；单轮异常不中断整体（自动续跑）
  - 关键事件经 notifications 模块推送（成交成功 / 风控离场 / 异常）

配合 scripts/auto_mint_daemon.bat + scripts/auto_mint_task.xml 挂到 Windows 任务计划。
"""
import os
import time
import signal
import logging
from datetime import date

from django.utils import timezone
from django.core.management.base import BaseCommand

from strategy.management.commands.auto_trade import run_trade_cycle
from trading.exits import manage_positions
from trading.reconcile import reconcile_account
from trading.models import Account
from trading.notifications import notify

logger = logging.getLogger(__name__)

try:
    import msvcrt
    _HAVE_LOCK = True
except ImportError:  # 非 Windows（如 WSL）退化为无锁
    _HAVE_LOCK = False


class _SingleInstance:
    """基于文件排它锁的单实例保护（Windows 用 msvcrt.locking）。"""

    def __init__(self, path):
        self.path = path
        self.f = None

    def acquire(self):
        if not _HAVE_LOCK:
            return True
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.f = open(self.path, 'w')
        try:
            msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self.f.close()
            self.f = None
            return False
        self.f.write(str(os.getpid()))
        self.f.flush()
        return True

    def release(self):
        if self.f:
            if _HAVE_LOCK:
                try:
                    msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            self.f.close()
            self.f = None


class Command(BaseCommand):
    help = '无人值守守护进程：自动交易 + 风控离场 + 日终对账 一体化常驻循环'

    def add_arguments(self, parser):
        parser.add_argument('--account', type=str, default=None, help='指定账户ID（不填则对所有开启 auto_execute 的账户）')
        parser.add_argument('--side', type=str, default='both', choices=['buy', 'sell', 'both'], help='自动执行方向（默认 both）')
        parser.add_argument('--trade-interval', type=int, default=60, help='交易轮间隔秒数')
        parser.add_argument('--monitor-interval', type=int, default=30, help='风控监控轮间隔秒数')
        parser.add_argument('--no-reconcile', action='store_true', help='关闭日终自动对账')
        parser.add_argument('--tick', type=int, default=5, help='主循环休眠秒数')
        parser.add_argument('--dry-run', dest='dry_run', action='store_true', default=None,
                            help='演练模式（覆盖 settings）：实盘不真正报单/卖出，仅风控预演+通知')

    def _install_signal_handlers(self):
        self._stop = False

        def _handler(signum, frame):
            self._stop = True

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, _handler)
            except (ValueError, OSError):
                pass

    def handle(self, *args, **opts):
        if opts['account']:
            accounts = list(Account.objects.filter(account_id=opts['account']))
        else:
            accounts = list(Account.objects.filter(auto_execute=True, is_active=True))
        if not accounts:
            self.stdout.write(self.style.WARNING('无开启自动交易的账户，守护进程无事可做。'))
            return

        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        lock_path = os.path.join(root, 'logs', 'auto_mint_daemon.lock')
        lock = _SingleInstance(lock_path)
        if not lock.acquire():
            self.stderr.write(self.style.ERROR(f'已有守护进程在运行（锁文件 {lock_path}），退出。'))
            return

        self._install_signal_handlers()
        tick = max(1, opts['tick'])
        trade_interval = max(tick, opts['trade_interval'])
        monitor_interval = max(tick, opts['monitor_interval'])
        side = opts['side']
        # 演练模式：命令行 --dry-run 优先；否则取 settings.AUTO_MINT_DRY_RUN（默认开启，保护实盘）
        from django.conf import settings as _settings
        dry_run = opts['dry_run'] if opts['dry_run'] is not None else getattr(_settings, 'AUTO_MINT_DRY_RUN', True)
        do_reconcile = not opts['no_reconcile']

        mode = '演练(DRY-RUN, 实盘不报单)' if dry_run else '实盘(真钱)'
        notify('守护进程启动', f'监控 {len(accounts)} 个账户，模式={mode}，交易轮 {trade_interval}s / 风控轮 {monitor_interval}s',
               level='info', account=None)
        self.stdout.write(self.style.SUCCESS(
            f'守护进程启动：{len(accounts)} 个账户，模式={mode}，交易轮 {trade_interval}s / 风控轮 {monitor_interval}s'))

        reconcile_done_date = None
        last_trade = last_monitor = 0.0
        try:
            while not self._stop:
                now = time.time()
                today = timezone.localdate()

                if now - last_trade >= trade_interval:
                    for acc in accounts:
                        try:
                            executed, synced = run_trade_cycle(acc, side, dry_run=dry_run)
                            if executed or synced:
                                self.stdout.write(f'[{acc.name}] 交易轮：执行 {executed} 笔 / 同步 {synced}')
                        except Exception as e:
                            logger.exception('交易轮异常 account=%s', acc.account_id)
                            notify('守护进程异常(交易轮)', f'{acc.name}: {e}', level='error', account=acc.account_id)
                    last_trade = now

                if now - last_monitor >= monitor_interval:
                    for acc in accounts:
                        try:
                            results = manage_positions(account_id=acc.account_id,
                                                       dry_run=dry_run and acc.broker != 'mock')
                            for item in results:
                                aacc = item['account']
                                for a in item['actions']:
                                    if a.get('ok') and a.get('action'):
                                        msg = f'{a["stock_code"]} 现价={a["price"]} 可用={a["available"]} 单号={a.get("order_id")}'
                                        self.stdout.write(self.style.WARNING(f'[{aacc}] 风控离场：{a["action"]} {msg}'))
                                        notify(f'风控离场触发：{a["action"]}', msg, level='warning', account=aacc)
                                    elif a.get('error'):
                                        logger.error('风控轮错误 account=%s: %s', aacc, a['error'])
                        except Exception as e:
                            logger.exception('风控轮异常 account=%s', acc.account_id)
                            notify('守护进程异常(风控轮)', f'{acc.name}: {e}', level='error', account=acc.account_id)
                    last_monitor = now

                # 日终对账：交易日 15:00 后，且当日尚未对账
                if do_reconcile:
                    now_local = timezone.localtime()
                    after_close = now_local.hour >= 15 and now_local.weekday() < 5
                    if after_close and reconcile_done_date != today:
                        for acc in accounts:
                            try:
                                r = reconcile_account(acc)
                                self.stdout.write(self.style.SUCCESS(
                                    f'[{acc.name}] 日终对账：总资产 {r["total_assets"]:.2f} 当日盈亏 {r["daily_pnl"]:.2f}'))
                                notify('日终对账完成', f'{acc.name} 总资产 {r["total_assets"]:.2f} 当日盈亏 {r["daily_pnl"]:.2f}',
                                       level='info', account=acc.account_id)
                            except Exception as e:
                                logger.exception('对账异常 account=%s', acc.account_id)
                                notify('日终对账失败', f'{acc.name}: {e}', level='error', account=acc.account_id)
                        reconcile_done_date = today

                time.sleep(tick)
        except (KeyboardInterrupt, SystemExit):
            pass
        finally:
            lock.release()
            notify('守护进程停止', '已优雅退出', level='info', account=None)
            self.stdout.write(self.style.WARNING('守护进程已退出。'))
