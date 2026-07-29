from django.db import models


class Stock(models.Model):
    """股票基本信息"""
    code = models.CharField(max_length=20, unique=True, verbose_name='股票代码')
    name = models.CharField(max_length=100, verbose_name='股票名称')
    exchange = models.CharField(max_length=10, verbose_name='交易所', 
                               choices=[('SH', '上海'), ('SZ', '深圳')])
    industry = models.CharField(max_length=50, blank=True, verbose_name='行业')
    status = models.CharField(max_length=10, default='active', verbose_name='状态',
                             choices=[('active', '正常'), ('delisted', '退市'), ('suspended', '停牌')])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = '股票'
        verbose_name_plural = '股票'
        ordering = ['code']

    def __str__(self):
        return f'{self.code} - {self.name}'


class MinuteBar(models.Model):
    """分钟K线数据"""
    stock = models.ForeignKey(Stock, on_delete=models.CASCADE, verbose_name='股票')
    timestamp = models.DateTimeField(verbose_name='时间戳')
    open = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='开盘价')
    high = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='最高价')
    low = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='最低价')
    close = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='收盘价')
    volume = models.BigIntegerField(verbose_name='成交量')
    amount = models.DecimalField(max_digits=15, decimal_places=2, verbose_name='成交额')

    class Meta:
        verbose_name = '分钟K线'
        verbose_name_plural = '分钟K线'
        unique_together = ['stock', 'timestamp']
        ordering = ['timestamp']
        indexes = [
            models.Index(fields=['stock', 'timestamp']),
            models.Index(fields=['timestamp']),
        ]

    def __str__(self):
        return f'{self.stock.code} - {self.timestamp}'


class DailyBar(models.Model):
    """日K线数据"""
    stock = models.ForeignKey(Stock, on_delete=models.CASCADE, verbose_name='股票')
    date = models.DateField(verbose_name='日期')
    open = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='开盘价')
    high = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='最高价')
    low = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='最低价')
    close = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='收盘价')
    volume = models.BigIntegerField(verbose_name='成交量')
    amount = models.DecimalField(max_digits=15, decimal_places=2, verbose_name='成交额')
    turnover_rate = models.DecimalField(max_digits=8, decimal_places=4, default=0, verbose_name='换手率')
    amplitude = models.DecimalField(max_digits=8, decimal_places=4, default=0, verbose_name='振幅')

    class Meta:
        verbose_name = '日K线'
        verbose_name_plural = '日K线'
        unique_together = ['stock', 'date']
        ordering = ['date']

    def __str__(self):
        return f'{self.stock.code} - {self.date}'


class RealtimeQuote(models.Model):
    """实时行情"""
    stock = models.ForeignKey(Stock, on_delete=models.CASCADE, verbose_name='股票')
    timestamp = models.DateTimeField(verbose_name='时间戳')
    price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='当前价')
    open = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='开盘价')
    high = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='最高价')
    low = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='最低价')
    pre_close = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='昨收价')
    volume = models.BigIntegerField(verbose_name='成交量')
    amount = models.DecimalField(max_digits=15, decimal_places=2, verbose_name='成交额')
    buy_price = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name='买一价')
    sell_price = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name='卖一价')
    change_pct = models.DecimalField(max_digits=8, decimal_places=4, default=0, verbose_name='涨跌幅')

    class Meta:
        verbose_name = '实时行情'
        verbose_name_plural = '实时行情'
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['stock', 'timestamp']),
        ]

    def __str__(self):
        return f'{self.stock.code} - {self.timestamp} - {self.price}'