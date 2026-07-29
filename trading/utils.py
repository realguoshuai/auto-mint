"""交易相关的小工具函数。"""
from django.conf import settings


def resolve_dry_run(request):
    """从请求解析「演练模式(dry_run)」开关。

    优先级：请求体显式传入的 dry_run > 全局设置 AUTO_MINT_DRY_RUN（默认 True）。
    设计为「默认保护实盘」：前端不传或传 None 时，按 settings 决策；
    而 settings 默认 AUTO_MINT_DRY_RUN=True，因此任何未显式关闭的请求都不会真报单。
    """
    raw = request.data.get('dry_run') if hasattr(request, 'data') else None
    if raw is None:
        return getattr(settings, 'AUTO_MINT_DRY_RUN', True)
    return bool(raw)
