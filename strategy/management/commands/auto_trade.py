"""半自动交易守护命令：扫描信号 -> 自动下单（受 auto_execute / 每日上限 / 风控闸门约束）。

用法：
  python manage.py auto_trade --account mock_001
  python manage.py auto_trade --loop --interval 60          # 对所有开启 auto_execute 的账户
  python manage.py auto_trade --account mock_001 --side both  # 默认 both：买建底仓 + 卖昨日可用持仓

run_trade_cycle() 为模块级函数，供 run_daemon 守护进程复用，避免逻辑重复。
"""
import time
from django.utils import timezone
from django.core.management.base import BaseCommand
from strategy.models import Signal
from strategy.scanner import scan_all
from strategy.execution import execute_signal
from trading.models import Account, Order
from trading.order_sync import sync_order_status
from trading.notifications import notify


def run_trade_cycle(account, side='both', notifier=None, dry_run=False):
    """单个账户的一轮交易（扫描+下单+同步）。返回 (executed, synced)。

    供 auto_trade 命令与 run_daemon 守护进程共用。
    notifier: 可选外部传入的通知器（未传则使用模块级 notify）。
    """
    if not account.auto_execute:
        return 0, 0
    from trading.risk import is_near_market_close

    send = notifier.notify if notifier else notify
    today = timezone.localdate()
    limit = account.max_daily_trades
    done = Order.objects.filter(account=account, created_at__date=today).count()
    if limit and done >= limit:
        send('已达每日交易上限', f'{account.name} 今日上限 {limit} 已用尽，暂停自动买入', level='warning', account=account.account_id)
        return 0, 0

    # 传入账户：扫描时对卖信号按可用持仓过滤（底仓 ticking 语义）
    scan_all(trade_date=today, save=True, account=account)
    executed = 0
    sig_qs = Signal.objects.filter(status='pending')
    if side == 'buy':
        sig_qs = sig_qs.filter(signal_type='buy')
    elif side == 'sell':
        sig_qs = sig_qs.filter(signal_type='sell')
    # side == 'both' 不过滤，买+卖都处理

    for sig in sig_qs.select_related('stock'):
        # 临近收盘停止新开仓，但卖出仍可执行（底仓 ticking）
        if sig.signal_type == 'buy' and is_near_market_close():
            continue
        if limit and (done + executed) >= limit:
            send('已达每日交易上限', f'{account.name} 今日上限 {limit} 已用尽，余下信号跳过', level='warning', account=account.account_id)
            break
        success, payload = execute_signal(sig, account, dry_run=dry_run)
        if success:
            if payload.get('dry_run'):
                verb = '演练买入' if sig.signal_type == 'buy' else '演练卖出'
                send(f'{verb}(未真实报单)', f'{payload["stock_code"]} {payload["quantity"]}股 @ {payload["price"]}（{account.name}）',
                     level='info', account=account.account_id)
                continue
            executed += 1
            verb = '自动买入' if sig.signal_type == 'buy' else '自动卖出'
            send(f'{verb}成交', f'{payload["stock_code"]} {payload["quantity"]}股 @ {payload["price"]}（{account.name}）',
                 level='success', account=account.account_id)
        else:
            msg = payload.get('message', '')
            # 仅对真正的风控拦截推提醒，过滤掉「无可用持仓(T+1)」这类预期内跳过
            if any(k in msg for k in ('风控', '上限', '亏损', '停牌', 'ST', '退市', '不足')):
                send('下单被风控拦截', f'{sig.stock.code}（{sig.signal_type}）：{msg}', level='warning', account=account.account_id)

    synced = sync_order_status(account, dry_run=dry_run)
    return executed, synced


class Command(BaseCommand):
    help = '半自动：扫描信号并自动执行（受账户 auto_execute / 每日上限 / 风控闸门约束）'

    def add_arguments(self, parser):
        parser.add_argument('--account', type=str, default=None, help='指定账户ID（不填则对所有开启自动交易的账户）')
        parser.add_argument('--loop', action='store_true', help='循环运行')
        parser.add_argument('--interval', type=int, default=60, help='循环间隔秒数')
        parser.add_argument('--side', type=str, default='both', choices=['buy', 'sell', 'both'],
                            help='自动执行方向（默认 both：买建底仓+卖昨日可用持仓；卖出由 T+1 可用持仓约束）')
        parser.add_argument('--dry-run', dest='dry_run', action='store_true',
                            help='演练模式：实盘不真正报单（仅风控预演+通知）。mock 账户不受影响。')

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
                        executed, synced = run_trade_cycle(acc, opts['side'], dry_run=opts['dry_run'])
                        self.stdout.write(f'>> {acc.name} 本轮自动执行 {executed} 笔，订单同步 {synced}')
                    time.sleep(opts['interval'])
            except KeyboardInterrupt:
                self.stdout.write('已停止。')
        else:
            for acc in accounts:
                executed, synced = run_trade_cycle(acc, opts['side'], dry_run=opts['dry_run'])
                self.stdout.write(f'>> {acc.name} 本轮自动执行 {executed} 笔，订单同步 {synced}')
