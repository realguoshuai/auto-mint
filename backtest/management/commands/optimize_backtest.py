"""参数网格搜索：多组参数回测并按指标排名，挑最优参数（保护低配机器）。

用法：
  python manage.py optimize_backtest --strategy sma_cross --start 2026-01-01 --end 2026-07-01 \
      --grid '{"short_period":[5,10,20],"long_period":[20,40,60]}' --metric total_return
  # 仅针对单只股票：
  python manage.py optimize_backtest --strategy sma_cross --start 2026-01-01 --end 2026-07-01 \
      --stock 000001 --grid '{"short_period":[5,10,20],"long_period":[20,40,60]}' --max-combos 30
"""
import json

import pandas as pd
from django.core.management.base import BaseCommand

from backtest.engine import grid_search
from data.models import MinuteBar


class Command(BaseCommand):
    help = '参数网格搜索：多组参数回测并按指标排名，挑最优参数'

    def add_arguments(self, parser):
        parser.add_argument('--strategy', type=str, required=True,
                            help='策略类型(sma_cross/macd/rsi/bollinger/momentum/mean_reversion)')
        parser.add_argument('--start', type=str, required=True, help='开始日期 YYYY-MM-DD')
        parser.add_argument('--end', type=str, required=True, help='结束日期 YYYY-MM-DD')
        parser.add_argument('--grid', type=str, required=True,
                            help='JSON 网格参数，如 {"short_period":[5,10],"long_period":[20,40]}')
        parser.add_argument('--base', type=str, default='{}', help='JSON 基础固定参数')
        parser.add_argument('--stock', type=str, default=None,
                            help='指定股票代码；不填则对回测区间内全部股票汇总回测')
        parser.add_argument('--metric', type=str, default='total_return',
                            choices=['total_return', 'sharpe_ratio', 'win_rate', 'final_capital',
                                     'profit_loss_ratio', 'max_drawdown'])
        parser.add_argument('--capital', type=float, default=100000)
        parser.add_argument('--max-combos', type=int, default=60, help='最大组合数上限(保护低配机器)')
        parser.add_argument('--risk', type=str, default='{}', help='JSON 风控配置(risk_config)')
        parser.add_argument('--top', type=int, default=10, help='展示排名前 N')

    def handle(self, *args, **opts):
        try:
            grid = json.loads(opts['grid'])
            base = json.loads(opts['base'])
            risk_config = json.loads(opts['risk']) or None
        except json.JSONDecodeError as e:
            self.stderr.write(f'JSON 解析失败: {e}')
            return

        if not isinstance(grid, dict) or not grid:
            self.stderr.write('--grid 必须是非空 JSON 对象')
            return

        bars = MinuteBar.objects.filter(
            timestamp__gte=opts['start'], timestamp__lte=opts['end']
        ).select_related('stock').order_by('timestamp')
        if opts['stock']:
            bars = bars.filter(stock__code=opts['stock'])
        if not bars.exists():
            self.stderr.write('回测区间内无分钟K数据')
            return

        df = pd.DataFrame(list(bars.values(
            'stock__code', 'timestamp', 'open', 'high', 'low', 'close', 'volume')))
        df.columns = ['stock_code', 'timestamp', 'open', 'high', 'low', 'close', 'volume']
        df = df.sort_values('timestamp').reset_index(drop=True)

        if opts['stock']:
            data = df
        else:
            data = {code: g.reset_index(drop=True) for code, g in df.groupby('stock__code')}
            self.stdout.write(f'多股票网格搜索：{len(data)} 只标的')

        out = grid_search(
            strategy_type=opts['strategy'], data=data, param_grid=grid, base_params=base,
            metric=opts['metric'], initial_capital=opts['capital'],
            max_combos=opts['max_combos'], risk_config=risk_config, verbose=False,
        )

        if not out['best']:
            self.stdout.write(self.style.WARNING(
                f'网格搜索完成：{out["combo_count"]} 组，有效 {out["valid_count"]} 组，'
                f'无有效结果（数据不足或策略无信号），排序指标={out["metric"]}'))
            return

        self.stdout.write(self.style.SUCCESS(
            f"\n网格搜索完成：{out['combo_count']} 组，有效 {out['valid_count']} 组，排序指标={out['metric']}"))

        top_n = min(opts['top'], out['valid_count'])
        self.stdout.write(f"\n== Top {top_n} ==")
        self.stdout.write(f"{'#':>3}  {'params':<55} {'收益%':>9} {'夏普':>7} {'回撤%':>8} {'胜率%':>7} {'交易':>5}")
        for r in out['results'][:top_n]:
            p = ','.join(f'{k}={v}' for k, v in r['params'].items())
            self.stdout.write(
                f"{r['rank']:>3}  {p:<55} {r['total_return']:>9.2f} "
                f"{r['sharpe_ratio']:>7.2f} {r['max_drawdown']:>8.2f} "
                f"{r['win_rate']:>7.2f} {r['total_trades']:>5}")

        best = out['best']
        self.stdout.write(self.style.SUCCESS(
            f"\n最优参数 JSON（可直接写入 Strategy.parameters）：\n"
            f"{json.dumps(best['params'], ensure_ascii=False)}"))
