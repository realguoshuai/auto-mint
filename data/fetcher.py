"""数据采集模块（基于 akshare 免费数据源）。

功能：
  - sync_stock_list()        同步 A 股股票列表 -> Stock
  - fetch_daily_bars()       拉取日K历史 -> DailyBar
  - fetch_minute_bars()      拉取分钟K历史 -> MinuteBar（akshare 仅提供近几个交易日）
  - fetch_realtime_quotes()  拉取实时行情快照 -> RealtimeQuote

设计约束（针对低配机器）：
  - 串行拉取 + 请求间隔限速（REQUEST_INTERVAL），不开多线程
  - bulk_create(ignore_conflicts=True) 幂等写入，可重复执行
  - akshare 延迟导入，未安装时给出明确错误而非崩溃
"""
import logging
import time
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.utils import timezone

from .models import Stock, DailyBar, MinuteBar, RealtimeQuote

logger = logging.getLogger(__name__)

# 每次请求之间的间隔（秒），避免被数据源限流、也降低本机负载
REQUEST_INTERVAL = 0.5


def _ak():
    """延迟导入 akshare。"""
    try:
        import akshare as ak
        return ak
    except ImportError:
        raise RuntimeError('akshare 未安装，请先执行: pip install akshare')


def _dec(value, default='0'):
    """安全转 Decimal。"""
    try:
        if value is None:
            return Decimal(default)
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return Decimal(default)


def _exchange_of(code):
    """按代码前缀判断交易所。"""
    code = str(code)
    if code.startswith(('6', '9', '5')):
        return 'SH'
    return 'SZ'


# ---------------------------------------------------------------------------
# 股票列表
# ---------------------------------------------------------------------------

def sync_stock_list(limit=None):
    """同步 A 股股票列表到 Stock 表。

    :param limit: 仅同步前 N 只（调试用），None 为全部
    :return: (created, updated) 数量
    """
    ak = _ak()
    df = ak.stock_info_a_code_name()  # columns: code, name
    if limit:
        df = df.head(limit)

    existing = {s.code: s for s in Stock.objects.all()}
    to_create = []
    updated = 0
    for _, row in df.iterrows():
        code, name = str(row['code']).zfill(6), str(row['name'])
        # 跳过北交所（8/4 开头），当前系统只做沪深
        if code.startswith(('8', '4')):
            continue
        if code in existing:
            stock = existing[code]
            if stock.name != name:
                stock.name = name
                stock.save(update_fields=['name', 'updated_at'])
                updated += 1
        else:
            to_create.append(Stock(code=code, name=name, exchange=_exchange_of(code)))
    Stock.objects.bulk_create(to_create, ignore_conflicts=True, batch_size=500)
    logger.info('股票列表同步完成: 新增 %s, 更新 %s', len(to_create), updated)
    return len(to_create), updated


# ---------------------------------------------------------------------------
# 日K
# ---------------------------------------------------------------------------

def fetch_daily_bars(codes, days=250, adjust='qfq'):
    """拉取日K历史并入库。

    :param codes: 股票代码列表，如 ['000001', '600519']
    :param days: 回溯天数（默认约一年交易日）
    :param adjust: 复权方式 qfq/hfq/''（回测建议前复权）
    :return: dict {code: 写入条数}
    """
    ak = _ak()
    end = datetime.now().strftime('%Y%m%d')
    start = (datetime.now() - timedelta(days=int(days * 1.6))).strftime('%Y%m%d')
    result = {}

    for code in codes:
        code = str(code).zfill(6)
        stock = Stock.objects.filter(code=code).first()
        if not stock:
            logger.warning('股票 %s 不在本地列表，先执行 sync_stock_list', code)
            result[code] = 0
            continue
        try:
            df = ak.stock_zh_a_hist(symbol=code, period='daily',
                                    start_date=start, end_date=end, adjust=adjust)
        except Exception as e:
            logger.error('拉取 %s 日K失败: %s', code, e)
            result[code] = 0
            time.sleep(REQUEST_INTERVAL)
            continue

        if df is None or df.empty:
            result[code] = 0
            time.sleep(REQUEST_INTERVAL)
            continue

        bars = []
        for _, row in df.iterrows():
            try:
                bars.append(DailyBar(
                    stock=stock,
                    date=row['日期'],
                    open=_dec(row['开盘']),
                    high=_dec(row['最高']),
                    low=_dec(row['最低']),
                    close=_dec(row['收盘']),
                    volume=int(row['成交量'] or 0),
                    amount=_dec(row['成交额']),
                    turnover_rate=_dec(row.get('换手率', 0)),
                    amplitude=_dec(row.get('振幅', 0)),
                ))
            except Exception as e:
                logger.debug('跳过 %s 异常行: %s', code, e)
        DailyBar.objects.bulk_create(bars, ignore_conflicts=True, batch_size=500)
        result[code] = len(bars)
        logger.info('日K入库: %s %s 条', code, len(bars))
        time.sleep(REQUEST_INTERVAL)
    return result


# ---------------------------------------------------------------------------
# 分钟K
# ---------------------------------------------------------------------------

def fetch_minute_bars(codes, period='1', days=5):
    """拉取分钟K并入库（akshare 分钟数据仅覆盖最近几个交易日）。

    :param codes: 股票代码列表
    :param period: '1'/'5'/'15'/'30'/'60' 分钟
    :param days: 回溯自然日数
    :return: dict {code: 写入条数}
    """
    ak = _ak()
    end = datetime.now()
    start = end - timedelta(days=days)
    fmt = '%Y-%m-%d %H:%M:%S'
    result = {}
    tz = timezone.get_current_timezone()

    for code in codes:
        code = str(code).zfill(6)
        stock = Stock.objects.filter(code=code).first()
        if not stock:
            logger.warning('股票 %s 不在本地列表，跳过', code)
            result[code] = 0
            continue
        try:
            df = ak.stock_zh_a_hist_min_em(symbol=code, period=period,
                                           start_date=start.strftime(fmt),
                                           end_date=end.strftime(fmt), adjust='')
        except Exception as e:
            logger.error('拉取 %s 分钟K失败: %s', code, e)
            result[code] = 0
            time.sleep(REQUEST_INTERVAL)
            continue

        if df is None or df.empty:
            result[code] = 0
            time.sleep(REQUEST_INTERVAL)
            continue

        bars = []
        for _, row in df.iterrows():
            try:
                ts = datetime.strptime(str(row['时间']), fmt)
                bars.append(MinuteBar(
                    stock=stock,
                    timestamp=timezone.make_aware(ts, tz),
                    open=_dec(row['开盘']),
                    high=_dec(row['最高']),
                    low=_dec(row['最低']),
                    close=_dec(row['收盘']),
                    volume=int(row['成交量'] or 0),
                    amount=_dec(row['成交额']),
                ))
            except Exception as e:
                logger.debug('跳过 %s 异常行: %s', code, e)
        MinuteBar.objects.bulk_create(bars, ignore_conflicts=True, batch_size=500)
        result[code] = len(bars)
        logger.info('分钟K入库: %s %s 条 (period=%s)', code, len(bars), period)
        time.sleep(REQUEST_INTERVAL)
    return result


# ---------------------------------------------------------------------------
# 实时行情
# ---------------------------------------------------------------------------

def fetch_realtime_quotes(codes=None):
    """拉取实时行情快照入库（一次请求覆盖全市场，再本地过滤）。

    :param codes: 需要保存的股票代码列表；None 表示保存本地 Stock 表里全部股票
    :return: 写入条数
    """
    ak = _ak()
    df = ak.stock_zh_a_spot_em()
    if df is None or df.empty:
        return 0

    if codes is not None:
        wanted = {str(c).zfill(6) for c in codes}
    else:
        wanted = set(Stock.objects.values_list('code', flat=True))

    stocks = {s.code: s for s in Stock.objects.filter(code__in=wanted)}
    now = timezone.now()
    quotes = []
    for _, row in df.iterrows():
        code = str(row['代码']).zfill(6)
        if code not in stocks:
            continue
        try:
            quotes.append(RealtimeQuote(
                stock=stocks[code],
                timestamp=now,
                price=_dec(row['最新价']),
                open=_dec(row['今开']),
                high=_dec(row['最高']),
                low=_dec(row['最低']),
                pre_close=_dec(row['昨收']),
                volume=int(row['成交量'] or 0),
                amount=_dec(row['成交额']),
                change_pct=_dec(row['涨跌幅']),
            ))
        except Exception as e:
            logger.debug('跳过 %s 异常行: %s', code, e)
    RealtimeQuote.objects.bulk_create(quotes, batch_size=500)
    logger.info('实时行情入库: %s 条', len(quotes))
    return len(quotes)
