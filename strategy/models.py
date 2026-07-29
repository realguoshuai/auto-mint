from django.db import models


class Strategy(models.Model):
    """策略配置"""
    STRATEGY_TYPES = [
        ('sma_cross', '均线交叉'),
        ('macd', 'MACD'),
        ('rsi', 'RSI'),
        ('bollinger', '布林带'),
        ('momentum', '动量'),
        ('mean_reversion', '均值回归'),
    ]
    
    STATUS_CHOICES = [
        ('stopped', '已停止'),
        ('running', '运行中'),
        ('paused', '已暂停'),
        ('error', '异常'),
    ]

    name = models.CharField(max_length=100, verbose_name='策略名称')
    type = models.CharField(max_length=50, choices=STRATEGY_TYPES, verbose_name='策略类型')
    description = models.TextField(blank=True, verbose_name='策略描述')
    parameters = models.TextField(default='{}', verbose_name='策略参数')
    status = models.CharField(max_length=10, default='stopped', choices=STATUS_CHOICES, verbose_name='状态')
    is_active = models.BooleanField(default=True, verbose_name='是否启用')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = '策略'
        verbose_name_plural = '策略'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.name} ({self.get_type_display()})'


class StrategyStock(models.Model):
    """策略关联的股票"""
    strategy = models.ForeignKey(Strategy, on_delete=models.CASCADE, related_name='stocks', verbose_name='策略')
    stock = models.ForeignKey('data.Stock', on_delete=models.CASCADE, verbose_name='股票')
    weight = models.DecimalField(max_digits=5, decimal_places=2, default=1.0, verbose_name='权重')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = '策略股票'
        verbose_name_plural = '策略股票'
        unique_together = ['strategy', 'stock']

    def __str__(self):
        return f'{self.strategy.name} - {self.stock.code}'


class Signal(models.Model):
    """交易信号"""
    SIGNAL_TYPES = [
        ('buy', '买入'),
        ('sell', '卖出'),
        ('hold', '持有'),
    ]

    # 半自动工作流状态：待执行 -> 已执行 / 已忽略 / 已拒绝
    STATUS_CHOICES = [
        ('pending', '待执行'),
        ('approved', '已确认'),
        ('executed', '已执行'),
        ('rejected', '已拒绝'),
        ('ignored', '已忽略'),
    ]

    strategy = models.ForeignKey(Strategy, on_delete=models.CASCADE, verbose_name='策略')
    stock = models.ForeignKey('data.Stock', on_delete=models.CASCADE, verbose_name='股票')
    signal_type = models.CharField(max_length=10, choices=SIGNAL_TYPES, verbose_name='信号类型')
    price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='信号价格')
    quantity = models.IntegerField(default=0, verbose_name='建议数量')
    strength = models.DecimalField(max_digits=5, decimal_places=2, default=1.0, verbose_name='信号强度')
    reason = models.CharField(max_length=200, blank=True, verbose_name='信号理由')
    timestamp = models.DateTimeField(verbose_name='信号时间')
    status = models.CharField(max_length=10, default='pending', choices=STATUS_CHOICES, verbose_name='状态')
    is_executed = models.BooleanField(default=False, verbose_name='是否已执行')
    executed_at = models.DateTimeField(null=True, blank=True, verbose_name='执行时间')
    # 执行结果关联
    account = models.ForeignKey('trading.Account', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='执行账户')
    order_id = models.CharField(max_length=50, blank=True, verbose_name='委托编号')
    executed_price = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name='执行价格')
    executed_quantity = models.IntegerField(default=0, verbose_name='执行数量')
    note = models.CharField(max_length=200, blank=True, verbose_name='备注')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = '交易信号'
        verbose_name_plural = '交易信号'
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['strategy', 'timestamp']),
            models.Index(fields=['stock', 'timestamp']),
            models.Index(fields=['status', 'timestamp']),
        ]

    def __str__(self):
        return f'{self.strategy.name} - {self.stock.code} - {self.get_signal_type_display()} - {self.timestamp}'