from django.db import models


class Account(models.Model):
    """交易账户"""
    name = models.CharField(max_length=100, verbose_name='账户名称')
    broker = models.CharField(max_length=50, verbose_name='券商',
                             choices=[
                                 ('ht', '华泰证券'),
                                 ('yh', '银河证券'),
                                 ('zt', '中泰证券'),
                                 ('gf', '广发证券'),
                                 ('pa', '平安证券'),
                                 ('cms', '招商证券'),
                                 ('jy', '金元证券'),
                                 ('em', '东方财富证券'),
                                 ('qmt', '迅投QMT'),
                                 ('mock', '模拟账户'),
                             ])
    account_id = models.CharField(max_length=50, verbose_name='账户ID')
    api_key = models.CharField(max_length=200, blank=True, verbose_name='API密钥')
    api_secret = models.CharField(max_length=200, blank=True, verbose_name='API密钥')
    # 账户级默认止损/止盈比例（百分比，如 5.00 表示 5%）；未配置个股规则时生效
    default_stop_loss_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name='默认止损(%)')
    default_take_profit_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name='默认止盈(%)')
    # 账户级默认移动止盈（百分比）；未配置个股规则时生效。trailing_stop_pct 为从高点回撤比例，trailing_activation_pct 为激活所需盈利比例
    default_trailing_stop_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name='默认移动止盈回撤(%)')
    default_trailing_activation_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name='默认移动止盈激活(%)')
    # 半自动交易开关：开启后由 auto_trade 扫描待执行买入信号并自动下单（风控闸门仍生效）
    auto_execute = models.BooleanField(default=False, verbose_name='自动交易')
    max_daily_trades = models.IntegerField(default=0, verbose_name='每日自动交易上限(0=不限)')
    max_positions = models.IntegerField(default=5, verbose_name='最大持仓数')
    # 组合级风控
    max_position_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0, verbose_name='单票最大仓位(%)')
    max_daily_loss_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0, verbose_name='最大日亏损(%)')
    # 资金快照（日终对账写入，进程重启后 mock 券商内存清空时仍可保留）
    cash = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='资金余额(对账快照)')
    available_cash = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='可用资金(对账快照)')
    is_active = models.BooleanField(default=True, verbose_name='是否启用')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = '交易账户'
        verbose_name_plural = '交易账户'

    def __str__(self):
        return f'{self.name} ({self.get_broker_display()})'


class Order(models.Model):
    """委托订单"""
    ORDER_TYPES = [
        ('limit', '限价'),
        ('market', '市价'),
    ]
    
    DIRECTION_CHOICES = [
        ('buy', '买入'),
        ('sell', '卖出'),
    ]
    
    STATUS_CHOICES = [
        ('pending', '待报'),
        ('submitted', '已报'),
        ('partial_filled', '部分成交'),
        ('filled', '全部成交'),
        ('cancelled', '已撤单'),
        ('rejected', '已拒绝'),
        ('failed', '失败'),
    ]

    account = models.ForeignKey(Account, on_delete=models.CASCADE, verbose_name='账户')
    stock = models.ForeignKey('data.Stock', on_delete=models.CASCADE, verbose_name='股票')
    strategy = models.ForeignKey('strategy.Strategy', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='策略')
    order_id = models.CharField(max_length=50, unique=True, verbose_name='委托编号')
    order_type = models.CharField(max_length=10, default='limit', choices=ORDER_TYPES, verbose_name='委托类型')
    direction = models.CharField(max_length=5, choices=DIRECTION_CHOICES, verbose_name='方向')
    price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='委托价格')
    quantity = models.IntegerField(verbose_name='委托数量')
    filled_quantity = models.IntegerField(default=0, verbose_name='已成交数量')
    filled_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='已成交金额')
    avg_price = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name='成交均价')
    status = models.CharField(max_length=15, default='pending', choices=STATUS_CHOICES, verbose_name='状态')
    error_message = models.TextField(blank=True, verbose_name='错误信息')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = '委托订单'
        verbose_name_plural = '委托订单'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['account', 'created_at']),
            models.Index(fields=['stock', 'created_at']),
        ]

    def __str__(self):
        return f'{self.order_id} - {self.stock.code} - {self.get_direction_display()} - {self.get_status_display()}'


class Trade(models.Model):
    """成交记录"""
    account = models.ForeignKey(Account, on_delete=models.CASCADE, verbose_name='账户')
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='trades', verbose_name='委托')
    stock = models.ForeignKey('data.Stock', on_delete=models.CASCADE, verbose_name='股票')
    strategy = models.ForeignKey('strategy.Strategy', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='策略')
    trade_id = models.CharField(max_length=50, unique=True, verbose_name='成交编号')
    direction = models.CharField(max_length=5, choices=[('buy', '买入'), ('sell', '卖出')], verbose_name='方向')
    price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='成交价格')
    quantity = models.IntegerField(verbose_name='成交数量')
    amount = models.DecimalField(max_digits=15, decimal_places=2, verbose_name='成交金额')
    commission = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name='手续费')
    stamp_duty = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name='印花税')
    timestamp = models.DateTimeField(verbose_name='成交时间')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = '成交记录'
        verbose_name_plural = '成交记录'
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['account', 'timestamp']),
            models.Index(fields=['stock', 'timestamp']),
        ]

    def __str__(self):
        return f'{self.trade_id} - {self.stock.code} - {self.get_direction_display()}'


class Position(models.Model):
    """持仓"""
    account = models.ForeignKey(Account, on_delete=models.CASCADE, verbose_name='账户')
    stock = models.ForeignKey('data.Stock', on_delete=models.CASCADE, verbose_name='股票')
    strategy = models.ForeignKey('strategy.Strategy', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='策略')
    quantity = models.IntegerField(default=0, verbose_name='持仓数量')
    available_quantity = models.IntegerField(default=0, verbose_name='可用数量')
    avg_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name='平均成本')
    current_price = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name='当前价格')
    market_value = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='持仓市值')
    unrealized_pnl = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='浮动盈亏')
    unrealized_pnl_pct = models.DecimalField(max_digits=10, decimal_places=4, default=0, verbose_name='浮动盈亏比例')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = '持仓'
        verbose_name_plural = '持仓'
        unique_together = ['account', 'stock']
        ordering = ['-market_value']

    def __str__(self):
        return f'{self.account.name} - {self.stock.code} - {self.quantity}股'


class ExitRule(models.Model):
    """持仓级止损/止盈/移动止盈规则（半自动风控离场层配置）。

    监控时按 (账户, 股票) 查找；若不存在则回退到账户的默认比例。
    stop_loss_pct / take_profit_pct / trailing_stop_pct / trailing_activation_pct 均为百分比（如 5.00 表示 5%）。
    trailing_peak_price 为移动止盈运行时记录的价格峰值（持久化，清仓后重置）。
    """
    account = models.ForeignKey(Account, on_delete=models.CASCADE, verbose_name='账户')
    stock = models.ForeignKey('data.Stock', on_delete=models.CASCADE, verbose_name='股票')
    stop_loss_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name='止损比例(%)')
    take_profit_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name='止盈比例(%)')
    # 移动止盈：盈利达到 activation% 后启动跟踪，价格从峰值回撤 stop% 即卖出
    trailing_activation_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name='移动止盈激活(%)')
    trailing_stop_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name='移动止盈回撤(%)')
    trailing_peak_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, verbose_name='移动止盈峰值价')
    enabled = models.BooleanField(default=True, verbose_name='是否启用')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = '止损止盈规则'
        verbose_name_plural = '止损止盈规则'
        unique_together = ['account', 'stock']
        ordering = ['account', 'stock']

    def __str__(self):
        return f'{self.account.name} - {self.stock.code} - 止损{self.stop_loss_pct}%/止盈{self.take_profit_pct}%'


class DailyPnL(models.Model):
    """每日盈亏"""
    account = models.ForeignKey(Account, on_delete=models.CASCADE, verbose_name='账户')
    date = models.DateField(verbose_name='日期')
    total_assets = models.DecimalField(max_digits=15, decimal_places=2, verbose_name='总资产')
    cash = models.DecimalField(max_digits=15, decimal_places=2, verbose_name='可用资金')
    market_value = models.DecimalField(max_digits=15, decimal_places=2, verbose_name='持仓市值')
    daily_pnl = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='当日盈亏')
    daily_pnl_pct = models.DecimalField(max_digits=10, decimal_places=4, default=0, verbose_name='当日盈亏比例')
    cumulative_pnl = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='累计盈亏')
    total_commission = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='累计手续费')
    total_stamp_duty = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='累计印花税')

    class Meta:
        verbose_name = '每日盈亏'
        verbose_name_plural = '每日盈亏'
        unique_together = ['account', 'date']
        ordering = ['date']

    def __str__(self):
        return f'{self.account.name} - {self.date} - {self.daily_pnl}'
