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
from trading.broker import get_broker
from trading.risk import is_trading_day, is_trading_session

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
        parser.add_argument('--max-failures', type=int, default=3,
                            help='连续失败(断线/异常)达此次数则永久关闭该账户自动交易，需人工排查后重开（默认3）')

    def _install_signal_handlers(self):
        self._stop = False

        def _handler(signum, frame):
            self._stop = True

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, _handler)
            except (ValueError, OSError):
                pass

    def _broker_health(self, account):
        """返回 (broker, connected, reason)。实盘断开时 connected=False。"""
        try:
            broker = get_broker(account_id=account.account_id, broker_type=account.broker)
            status_fn = getattr(broker, 'connection_status', None)
            if callable(status_fn):
                cs = status_fn()
                return broker, cs.get('connected', True), cs.get('reason')
            return broker, True, None
        except Exception as e:
            return None, False, str(e)

    def _maybe_alert(self, alerted, acc, title, msg, level='error', cooldown=300):
        """节流告警：同一账户同一类问题 5 分钟内只推一次，避免刷屏。"""
        now = time.time()
        key = f'{acc.account_id}:{title}'
        if now - alerted.get(key, 0) >= cooldown:
            notify(title, msg, level=level, account=acc.account_id)
            alerted[key] = now

    def handle(self, *args, **opts):
        if opts['account']:
            acc_filter = Account.objects.filter(account_id=opts['account'])
        else:
            acc_filter = Account.objects.filter(auto_execute=True, is_active=True)
        init_accounts = list(acc_filter)
        if not init_accounts:
            self.stdout.write(self.style.WARNING('无开启自动交易的账户，守护进程无事可做。'))
            return

        from django.conf import settings as _settings
        log_dir = str(getattr(_settings, 'LOG_DIR', ''))
        if not log_dir:
            root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
            log_dir = os.path.join(root, 'logs')
        lock_path = os.path.join(log_dir, 'auto_mint_daemon.lock')
        lock = _SingleInstance(lock_path)
        if not lock.acquire():
            self.stderr.write(self.style.ERROR(f'已有守护进程在运行（锁文件 {lock_path}），退出。'))
            return

        self._install_signal_handlers()
        tick = max(1, opts['tick'])
        trade_interval = max(tick, opts['trade_interval'])
        monitor_interval = max(tick, opts['monitor_interval'])
        max_failures = max(1, opts['max_failures'])
        side = opts['side']
        # 演练模式：命令行 --dry-run 优先；否则取 settings.AUTO_MINT_DRY_RUN（默认开启，保护实盘）
        from django.conf import settings as _settings
        dry_run = opts['dry_run'] if opts['dry_run'] is not None else getattr(_settings, 'AUTO_MINT_DRY_RUN', True)
        do_reconcile = not opts['no_reconcile']

        mode = '演练(DRY-RUN, 实盘不报单)' if dry_run else '实盘(真钱)'
        notify('守护进程启动', f'模式={mode}，交易轮 {trade_interval}s / 风控轮 {monitor_interval}s，连续失败阈值={max_failures}',
               level='info', account=None)
        self.stdout.write(self.style.SUCCESS(
            f'守护进程启动：模式={mode}，交易轮 {trade_interval}s / 风控轮 {monitor_interval}s'))

        reconcile_done_date = None
        last_trade = {}
        last_monitor = {}
        fail_count = {}
        alerted = {}
        idle_logged_date = None
        try:
            while not self._stop:
                now = time.time()
                now_local = timezone.localtime()
                today = now_local.date()

                # 每轮重新取账户：panic / 手动关闭 auto_execute 后立即生效（不再自动报单）
                accounts = list(acc_filter)
                if not is_trading_session(now_local):
                    if idle_logged_date != today:
                        self.stdout.write(f'[{now_local.strftime("%Y-%m-%d %H:%M:%S")}] 非连续竞价时段，守护进程待机中...')
                        idle_logged_date = today
                else:
                    idle_logged_date = None
                    for acc in accounts:
                        if not acc.auto_execute:
                            continue
                        broker, connected, reason = self._broker_health(acc)
                        if not connected:
                            # 断线即停：跳过本轮，节流告警，累计失败
                            self._maybe_alert(alerted, acc, '券商连接断开',
                                              f'{acc.name}：{reason or "未连接"}，已暂停自动交易（恢复后自动续跑）', level='error')
                            fail_count[acc.account_id] = fail_count.get(acc.account_id, 0) + 1
                            # 断线达阈值：永久关闭该账户自动交易，需人工排查后重开
                            if fail_count[acc.account_id] >= max_failures:
                                acc.auto_execute = False
                                acc.save(update_fields=['auto_execute'])
                                notify('自动交易已停止', f'{acc.name} 连续 {max_failures} 次连接失败，已关闭自动交易', level='error', account=acc.account_id)
                                self.stdout.write(self.style.ERROR(f'[{acc.name}] 连续连接失败达阈值，已关闭自动交易'))
                            continue

                        # —— 交易轮 ——
                        if now - last_trade.get(acc.account_id, 0) >= trade_interval:
                            try:
                                executed, synced = run_trade_cycle(acc, side, dry_run=dry_run)
                                fail_count[acc.account_id] = 0
                                if executed or synced:
                                    self.stdout.write(f'[{acc.name}] 交易轮：执行 {executed} 笔 / 同步 {synced}')
                            except Exception as e:
                                logger.exception('交易轮异常 account=%s', acc.account_id)
                                self._maybe_alert(alerted, acc, '交易轮异常', f'{acc.name}: {e}', level='error')
                                fail_count[acc.account_id] = fail_count.get(acc.account_id, 0) + 1
                                if fail_count[acc.account_id] >= max_failures:
                                    acc.auto_execute = False
                                    acc.save(update_fields=['auto_execute'])
                                    notify('自动交易已停止', f'{acc.name} 连续 {max_failures} 次失败，已关闭自动交易（请排查后手动重开）', level='error', account=acc.account_id)
                                    self.stdout.write(self.style.ERROR(f'[{acc.name}] 连续失败达阈值，已关闭自动交易'))
                            last_trade[acc.account_id] = now

                        # —— 风控轮 ——
                        if now - last_monitor.get(acc.account_id, 0) >= monitor_interval:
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
                                self._maybe_alert(alerted, acc, '风控轮异常', f'{acc.name}: {e}', level='error')
                            last_monitor[acc.account_id] = now

                # 日终对账：交易日 15:00 后，且当日尚未对账（仅对仍开启 auto_execute 的账户）
                if do_reconcile:
                    after_close = now_local.hour >= 15 and is_trading_day(today)
                    if after_close and reconcile_done_date != today:
                        for acc in accounts:
                            if not acc.auto_execute:
                                continue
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
