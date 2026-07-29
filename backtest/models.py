from django.db import models


class Backtest(models.Model):
    """回测记录"""
    STATUS_CHOICES = [
        ('pending', '等待中'),
        ('running', '运行中'),
        ('completed', '已完成'),
        ('failed', '失败'),
    ]

    name = models.CharField(max_length=200, verbose_name='回测名称')
    strategy = models.ForeignKey('strategy.Strategy', on_delete=models.CASCADE, verbose_name='策略')
    start_date = models.DateTimeField(verbose_name='开始时间')
    end_date = models.DateTimeField(verbose_name='结束时间')
    initial_capital = models.DecimalField(max_digits=15, decimal_places=2, verbose_name='初始资金')
    final_capital = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='最终资金')
    commission_rate = models.DecimalField(max_digits=6, decimal_places=4, default=0.0003, verbose_name='手续费率')
    slippage_rate = models.DecimalField(max_digits=6, decimal_places=4, default=0.001, verbose_name='滑点率')
    
    # 统计指标
    total_return = models.DecimalField(max_digits=10, decimal_places=4, default=0, verbose_name='总收益率')
    annual_return = models.DecimalField(max_digits=10, decimal_places=4, default=0, verbose_name='年化收益率')
    sharpe_ratio = models.DecimalField(max_digits=10, decimal_places=4, default=0, verbose_name='夏普比率')
    max_drawdown = models.DecimalField(max_digits=10, decimal_places=4, default=0, verbose_name='最大回撤')
    win_rate = models.DecimalField(max_digits=10, decimal_places=4, default=0, verbose_name='胜率')
    profit_loss_ratio = models.DecimalField(max_digits=10, decimal_places=4, default=0, verbose_name='盈亏比')
    total_trades = models.IntegerField(default=0, verbose_name='总交易次数')
    
    status = models.CharField(max_length=10, default='pending', choices=STATUS_CHOICES, verbose_name='状态')
    error_message = models.TextField(blank=True, verbose_name='错误信息')
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name='完成时间')

    class Meta:
        verbose_name = '回测记录'
        verbose_name_plural = '回测记录'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.name} - {self.get_status_display()}'


class BacktestTrade(models.Model):
    """回测交易记录"""
    DIRECTION_CHOICES = [
        ('buy', '买入'),
        ('sell', '卖出'),
    ]

    backtest = models.ForeignKey(Backtest, on_delete=models.CASCADE, related_name='trades', verbose_name='回测')
    stock = models.ForeignKey('data.Stock', on_delete=models.CASCADE, verbose_name='股票')
    direction = models.CharField(max_length=5, choices=DIRECTION_CHOICES, verbose_name='方向')
    price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='成交价格')
    quantity = models.IntegerField(verbose_name='成交数量')
    amount = models.DecimalField(max_digits=15, decimal_places=2, verbose_name='成交金额')
    commission = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name='手续费')
    stamp_duty = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name='印花税')
    timestamp = models.DateTimeField(verbose_name='成交时间')
    
    # 盈亏计算（卖出时）
    profit_loss = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='盈亏')
    profit_loss_pct = models.DecimalField(max_digits=10, decimal_places=4, default=0, verbose_name='盈亏比例')

    class Meta:
        verbose_name = '回测交易记录'
        verbose_name_plural = '回测交易记录'
        ordering = ['timestamp']
        indexes = [
            models.Index(fields=['backtest', 'timestamp']),
        ]

    def __str__(self):
        return f'{self.backtest.name} - {self.stock.code} - {self.get_direction_display()} - {self.timestamp}'


class BacktestEquity(models.Model):
    """回测资金曲线"""
    backtest = models.ForeignKey(Backtest, on_delete=models.CASCADE, related_name='equity', verbose_name='回测')
    timestamp = models.DateTimeField(verbose_name='时间戳')
    equity = models.DecimalField(max_digits=15, decimal_places=2, verbose_name='账户净值')
    cash = models.DecimalField(max_digits=15, decimal_places=2, verbose_name='可用资金')
    market_value = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='持仓市值')
    drawdown = models.DecimalField(max_digits=10, decimal_places=4, default=0, verbose_name='回撤')
    
    class Meta:
        verbose_name = '回测资金曲线'
        verbose_name_plural = '回测资金曲线'
        ordering = ['timestamp']
        unique_together = ['backtest', 'timestamp']
        indexes = [
            models.Index(fields=['backtest', 'timestamp']),
        ]

    def __str__(self):
        return f'{self.backtest.name} - {self.timestamp} - {self.equity}'


class BacktestPosition(models.Model):
    """回测持仓记录"""
    backtest = models.ForeignKey(Backtest, on_delete=models.CASCADE, related_name='positions', verbose_name='回测')
    stock = models.ForeignKey('data.Stock', on_delete=models.CASCADE, verbose_name='股票')
    timestamp = models.DateTimeField(verbose_name='时间戳')
    quantity = models.IntegerField(verbose_name='持仓数量')
    avg_cost = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='平均成本')
    current_price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='当前价格')
    market_value = models.DecimalField(max_digits=15, decimal_places=2, verbose_name='持仓市值')
    unrealized_pnl = models.DecimalField(max_digits=15, decimal_places=2, verbose_name='浮动盈亏')
    weight = models.DecimalField(max_digits=8, decimal_places=4, default=0, verbose_name='仓位占比')

    class Meta:
        verbose_name = '回测持仓记录'
        verbose_name_plural = '回测持仓记录'
        ordering = ['timestamp']
        indexes = [
            models.Index(fields=['backtest', 'timestamp']),
        ]

    def __str__(self):
        return f'{self.backtest.name} - {self.stock.code} - {self.timestamp}'
