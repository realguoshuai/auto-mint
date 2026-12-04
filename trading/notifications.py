"""交易事件通知模块（守护进程 / 自动交易 / 风控离场 共用）。

设计：可插拔多后端，按配置组合。
  - log        默认后端：写入 logs/notifications.log（开箱即用，无需任何外部依赖）
  - agent_mail 通过 HTTP webhook 推送到 Agent Mail 中继（配置 AGENT_MAIL_WEBHOOK 后生效）

配置方式（backend/settings.py）：
  NOTIFIER_BACKENDS = ['log']                 # 仅写日志
  NOTIFIER_BACKENDS = ['log', 'agent_mail']  # 日志 + Agent Mail

环境变量：
  AGENT_MAIL_WEBHOOK   Agent Mail 中继地址（POST JSON {subject, body, level, account}）
  AGENT_MAIL_TOKEN     可选 Bearer 鉴权

调用方无需感知后端，统一用模块级 notify(title, message, level, account)。
"""
import os
import logging
import urllib.request
import urllib.error
import json
from datetime import datetime

logger = logging.getLogger(__name__)

_LEVELS = ('info', 'success', 'warning', 'error', 'critical')


class Notifier:
    def notify(self, title, message, level='info', account=None):
        raise NotImplementedError


class LogNotifier(Notifier):
    """默认后端：追加写入日志文件，零依赖、永远可用。"""

    def __init__(self, path=None):
        if path:
            self.path = path
        else:
            try:
                from django.conf import settings
                log_dir = str(getattr(settings, 'LOG_DIR', ''))
            except Exception:
                log_dir = ''
            if not log_dir:
                base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                log_dir = os.path.join(base, 'logs')
            self.path = os.path.join(log_dir, 'notifications.log')
        os.makedirs(os.path.dirname(self.path), exist_ok=True)

    def notify(self, title, message, level='info', account=None):
        ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        tag = f'[{account}] ' if account else ''
        line = f'{ts} {level.upper():8s} {tag}{title} | {message}\n'
        try:
            with open(self.path, 'a', encoding='utf-8') as f:
                f.write(line)
        except Exception as e:  # 通知失败绝不应影响主流程
            logger.warning('写通知日志失败: %s', e)


class AgentMailNotifier(Notifier):
    """通过 HTTP webhook 推送到 Agent Mail 中继（需配置 AGENT_MAIL_WEBHOOK）。"""

    def __init__(self, endpoint=None, token=None):
        self.endpoint = endpoint or os.environ.get('AGENT_MAIL_WEBHOOK')
        self.token = token or os.environ.get('AGENT_MAIL_TOKEN')

    def notify(self, title, message, level='info', account=None):
        if not self.endpoint:
            logger.warning('AgentMailNotifier 未配置 AGENT_MAIL_WEBHOOK，跳过推送')
            return
        payload = {
            'subject': title,
            'body': message,
            'level': level if level in _LEVELS else 'info',
            'account': account or '',
        }
        headers = {'Content-Type': 'application/json'}
        if self.token:
            headers['Authorization'] = f'Bearer {self.token}'
        data = json.dumps(payload).encode('utf-8')
        try:
            req = urllib.request.Request(self.endpoint, data=data, headers=headers, method='POST')
            with urllib.request.urlopen(req, timeout=10) as resp:
                if resp.status >= 400:
                    logger.warning('Agent Mail 推送返回 %s', resp.status)
        except urllib.error.URLError as e:
            logger.warning('Agent Mail 推送失败: %s', e)
        except Exception as e:
            logger.warning('Agent Mail 推送异常: %s', e)


class CompositeNotifier(Notifier):
    def __init__(self, notifiers):
        self.notifiers = notifiers

    def notify(self, title, message, level='info', account=None):
        for n in self.notifiers:
            try:
                n.notify(title, message, level=level, account=account)
            except Exception as e:
                logger.warning('通知后端异常: %s', e)


def get_notifier():
    """按 settings.NOTIFIER_BACKENDS 构建通知器，缺省仅 log。"""
    try:
        from django.conf import settings
        backends = list(getattr(settings, 'NOTIFIER_BACKENDS', ['log']) or ['log'])
    except Exception:
        backends = ['log']
    notifiers = []
    for b in backends:
        if b == 'log':
            notifiers.append(LogNotifier())
        elif b == 'agent_mail':
            notifiers.append(AgentMailNotifier())
    if not notifiers:
        notifiers.append(LogNotifier())
    return CompositeNotifier(notifiers) if len(notifiers) > 1 else notifiers[0]


_notifier_cache = None


def notify(title, message, level='info', account=None):
    """模块级便捷入口：构建（缓存）通知器并发送。"""
    global _notifier_cache
    if _notifier_cache is None:
        _notifier_cache = get_notifier()
    _notifier_cache.notify(title, message, level=level, account=account)
