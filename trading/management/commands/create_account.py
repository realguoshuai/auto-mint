"""快速创建券商资金账户记录。

用法示例：
  # 创建平安证券实盘账户（资金账号填你在平安开的账号）
  python manage.py create_account --broker pa --account-id 你的资金账号 --name "平安实盘"

  # 创建招商证券账户
  python manage.py create_account --broker cms --account-id 你的资金账号 --name "招商实盘"

  # 创建模拟账户
  python manage.py create_account --broker mock --account-id mock_001 --name "模拟账户"

创建后立即用对应 broker 适配器做一次连接自检（QMT 未装时只提示、不报错）。
"""
from django.core.management.base import BaseCommand, CommandError

from trading.models import Account
from trading.broker import get_broker, QMT_BROKERS


class Command(BaseCommand):
    help = '创建券商资金账户记录并做连接自检（平安/招商/金元/东财/模拟等）'

    def add_arguments(self, parser):
        parser.add_argument('--broker', type=str, required=True,
                            help='券商代码: pa(平安) cms(招商) jy(金元) em(东方财富) '
                                 'ht/yh/zt/gf qmt mock')
        parser.add_argument('--account-id', type=str, required=True, help='资金账号')
        parser.add_argument('--name', type=str, default='', help='账户名称（默认按券商生成）')

    def handle(self, *args, **opts):
        broker = opts['broker'].lower()
        account_id = opts['account_id']
        valid = dict(Account._meta.get_field('broker').choices)
        if broker not in valid:
            raise CommandError(f'不支持的券商代码 {broker}，可选: {", ".join(valid)}')

        name = opts['name'] or f'{valid[broker]}账户'

        account, created = Account.objects.get_or_create(
            account_id=account_id,
            defaults={'name': name, 'broker': broker, 'is_active': True},
        )
        if not created:
            account.name = name
            account.broker = broker
            account.is_active = True
            account.save(update_fields=['name', 'broker', 'is_active'])
            self.stdout.write(self.style.WARNING(f'账户已存在，已更新: {account_id} -> {valid[broker]}'))
        else:
            self.stdout.write(self.style.SUCCESS(f'账户创建成功: {account_id} ({valid[broker]})'))

        # 连接与认证自检
        self.stdout.write('正在执行连接与认证自检...')
        b = get_broker(account_id, broker_type=broker)
        info = b.get_account_info()
        cs = b.connection_status() if hasattr(b, 'connection_status') else {'connected': broker == 'mock'}
        if broker in QMT_BROKERS:
            if cs.get('connected'):
                self.stdout.write(self.style.SUCCESS(
                    f"QMT 认证通过 ✓ 总资产: {info['total_assets']:.2f}, "
                    f"可用资金: {info['available_cash']:.2f}, 持仓: {len(info['positions'])} 只"))
            else:
                stage = cs.get('stage', 'unknown')
                reason = cs.get('reason') or 'miniQMT 客户端未启动或未登录'
                self.stdout.write(self.style.WARNING(
                    f'QMT 认证未通过（stage={stage}）：{reason}\n'
                    '账户记录已保存，配置好 miniQMT 客户端并登录后重跑本命令即可自检。参考 docs/qmt-setup.md'))
        elif broker == 'mock':
            self.stdout.write(self.style.SUCCESS(
                f"模拟账户就绪 ✓ 初始资金: {info['cash']:.2f}"))
        else:
            if cs.get('connected'):
                self.stdout.write(self.style.SUCCESS(
                    f"券商已连接 ✓ 总资产: {info['total_assets']:.2f}"))
            else:
                self.stdout.write(self.style.WARNING(
                    f"账户已保存但未连接：{cs.get('reason') or '请确认客户端已登录'}"))
