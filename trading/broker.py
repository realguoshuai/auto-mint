import threading
import time
import random
from datetime import datetime, timedelta, date
from decimal import Decimal
from collections import defaultdict
import logging

logger = logging.getLogger(__name__)

# 延迟导入迅投官方 xtquant：未安装 QMT 客户端时不影响 Django / MockBroker 启动
try:
    from xtquant.xttrader import XtQuantTrader
    from xtquant.xttype import StockAccount
    from xtquant import xtconstant
    _XTQUANT_AVAILABLE = True
except Exception:  # pragma: no cover - 未安装 QMT 客户端
    _XTQUANT_AVAILABLE = False
    XtQuantTrader = None
    StockAccount = None
    xtconstant = None

# 模块级 QMT 连接缓存（XtQuantTrader 按 path + session_id 复用，并记录已订阅认证账户）
_QMT_CONN = {'trader': None, 'path': None, 'session': None, 'subscribed': set()}


def _to_qmt_code(stock_code):
    """将 6 位证券代码转为迅投 QMT 标准格式（如 600519.SH / 000001.SZ）。"""
    code = str(stock_code or '').strip().upper()
    if '.' in code:
        return code
    code = code.zfill(6)
    suffix = 'SH' if code.startswith(('6', '9', '5')) else 'SZ'
    return f'{code}.{suffix}'


def _from_qmt_code(qmt_code):
    """将 QMT 代码（000001.SZ）还原为本地 6 位代码（000001）。"""
    raw = str(qmt_code or '').strip()
    if not raw:
        return ''
    return raw.split('.', 1)[0].zfill(6)


def _reset_qmt_conn():
    """清理失效的 QMT 连接缓存，便于断线重连。"""
    trader = _QMT_CONN.get('trader')
    if trader is not None:
        stop_fn = getattr(trader, 'stop', None)
        if callable(stop_fn):
            try:
                stop_fn()
            except Exception:
                pass
    _QMT_CONN.update(trader=None, path=None, session=None, subscribed=set())


def _get_qmt_trader(qmt_path, session_id):
    """获取（或复用）已启动且完成 connect 握手的 XtQuantTrader 实例。"""
    session_id = int(session_id)
    if (
        _QMT_CONN['trader'] is not None
        and _QMT_CONN['path'] == qmt_path
        and _QMT_CONN['session'] == session_id
    ):
        return _QMT_CONN['trader']

    _reset_qmt_conn()
    trader = XtQuantTrader(qmt_path, session_id)
    trader.start()
    ret = trader.connect()
    if ret != 0:
        stop_fn = getattr(trader, 'stop', None)
        if callable(stop_fn):
            try:
                stop_fn()
            except Exception:
                pass
        raise RuntimeError(f'connect() 返回错误码 {ret}（请检查 miniQMT 是否登录及 userdata_mini 路径/session_id）')

    _QMT_CONN.update(trader=trader, path=qmt_path, session=session_id, subscribed=set())
    return trader


class MockBroker:
    """模拟券商接口 - 用于开发和测试"""

    def __init__(self, account_id='mock_001', initial_cash=100000):
        self.account_id = account_id
        self.cash = Decimal(str(initial_cash))
        self.frozen_cash = Decimal('0')
        self.positions = {}
        self.orders = {}
        self.trades = []
        self.order_counter = 0
        self._lock = threading.Lock()
        self.market_data = {}
        self.commission_rate = Decimal('0.0003')
        self.stamp_duty_rate = Decimal('0.001')
        logger.info(f"模拟券商初始化: 账户={account_id}, 资金={initial_cash}")

    def update_market_data(self, stock_code, price, high=None, low=None, volume=0, timestamp=None):
        """更新市场行情"""
        self.market_data[stock_code] = {
            'price': Decimal(str(price)) if not isinstance(price, Decimal) else price,
            'high': Decimal(str(high)) if high else None,
            'low': Decimal(str(low)) if low else None,
            'volume': volume,
            'timestamp': timestamp or datetime.now(),
        }

    def place_order(self, stock_code, direction, price, quantity, order_type='limit', dry_run=False):
        """下单。

        dry_run=True（演练模式）：只返回模拟成功、不占用资金/持仓、不改动任何内存态，
        用于接真实券商初期先确认报单参数与风控无误，再切真钱。
        """
        if dry_run:
            logger.info('[DRY-RUN] 模拟下单 %s %s %s股 @ %.2f (账户 %s, 未真正报单)',
                        direction, stock_code, quantity, float(price), self.account_id)
            return {'success': True, 'message': '演练：未真正报单', 'order_id': None, 'dry_run': True}
        price = Decimal(str(price)) if not isinstance(price, Decimal) else price
        quantity = int(quantity)
        total_cost = Decimal('0')

        with self._lock:
            self.order_counter += 1
            order_id = f"{self.account_id}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{self.order_counter:05d}"

            if direction == 'buy':
                buy_amount = price * quantity
                commission = max(buy_amount * self.commission_rate, Decimal('5'))
                total_cost = buy_amount + commission

                if total_cost > self.cash:
                    return {
                        'success': False,
                        'message': f'可用资金不足: 需要{total_cost:.2f}, 可用{self.cash:.2f}',
                        'order_id': None,
                    }

                self.cash -= total_cost
                self.frozen_cash += total_cost

            order = {
                'order_id': order_id,
                'account_id': self.account_id,
                'frozen_amount': total_cost,
                'stock_code': stock_code,
                'direction': direction,
                'order_type': order_type,
                'price': float(price),
                'quantity': quantity,
                'filled_quantity': 0,
                'filled_amount': Decimal('0'),
                'avg_price': Decimal('0'),
                'status': 'submitted',
                'created_at': datetime.now(),
                'updated_at': datetime.now(),
                'commission': Decimal('0'),
                'stamp_duty': Decimal('0'),
            }

            self.orders[order_id] = order
            logger.info(f"下单: {order_id} {stock_code} {direction} {quantity}@{price}")

            # 模拟成交（立即成交）
            threading.Thread(target=self._fill_order, args=(order_id,), daemon=True).start()

            return {
                'success': True,
                'message': '委托已提交',
                'order_id': order_id,
                'order': order,
            }

    def _fill_order(self, order_id):
        """模拟订单成交"""
        time.sleep(random.uniform(0.1, 0.5))
        order = self.orders.get(order_id)
        if not order or order['status'] != 'submitted':
            return

        with self._lock:
            stock_code = order['stock_code']
            quantity = order['quantity']
            price = order['price']

            # 模拟市场冲击
            slippage = Decimal(str(1 + random.uniform(-0.001, 0.001)))
            fill_price = Decimal(str(price)) * slippage

            amount = fill_price * quantity
            commission = max(amount * self.commission_rate, Decimal('5'))
            stamp_duty = amount * self.stamp_duty_rate if order['direction'] == 'sell' else Decimal('0')

            order['filled_quantity'] = quantity
            order['filled_amount'] = float(amount)
            order['avg_price'] = float(fill_price)
            order['status'] = 'filled'
            order['updated_at'] = datetime.now()
            order['commission'] = float(commission)
            order['stamp_duty'] = float(stamp_duty)

            if order['direction'] == 'buy':
                self.frozen_cash -= order['frozen_amount']
                stock_pos = self.positions.get(stock_code, {
                    'quantity': 0,
                    'total_cost': Decimal('0'),
                    'avg_cost': Decimal('0'),
                    'buy_date': None,
                })
                new_quantity = stock_pos['quantity'] + quantity
                new_cost = stock_pos['total_cost'] + amount
                self.positions[stock_code] = {
                    'quantity': new_quantity,
                    'total_cost': new_cost,
                    'avg_cost': new_cost / new_quantity,
                    'current_price': fill_price,
                    'market_value': amount,
                    'buy_date': date.today(),
                }
            else:
                total_value = amount - commission - stamp_duty
                self.cash += total_value
                # 扣除持仓
                if stock_code in self.positions:
                    pos = self.positions[stock_code]
                    pre_qty = pos['quantity']
                    pos['quantity'] -= quantity
                    if pos['quantity'] <= 0:
                        del self.positions[stock_code]
                    else:
                        new_cost = pos['total_cost'] * Decimal(str(quantity)) / Decimal(str(pre_qty))
                        pos['total_cost'] -= new_cost
                        pos['avg_cost'] = pos['total_cost'] / pos['quantity'] if pos['quantity'] > 0 else Decimal('0')

            self.trades.append({
                'trade_id': f"T{order_id}",
                'order_id': order_id,
                'stock_code': stock_code,
                'direction': order['direction'],
                'price': float(fill_price),
                'quantity': quantity,
                'amount': float(amount),
                'commission': float(commission),
                'stamp_duty': float(stamp_duty),
                'timestamp': datetime.now(),
            })

            logger.info(f"成交: {order_id} {stock_code} {quantity}@{fill_price:.2f}")

    def cancel_order(self, order_id):
        """撤单"""
        with self._lock:
            order = self.orders.get(order_id)
            if not order:
                return {'success': False, 'message': '订单不存在'}
            if order['status'] not in ['submitted', 'pending']:
                return {'success': False, 'message': f'订单状态不支持撤单: {order["status"]}'}

            order['status'] = 'cancelled'
            order['updated_at'] = datetime.now()

            # 解冻资金
            if order['direction'] == 'buy':
                remaining = order['quantity'] - order['filled_quantity']
                if remaining > 0:
                    amount = Decimal(str(order['price'])) * remaining + order['commission']
                    self.cash += amount
                    self.frozen_cash -= amount

            logger.info(f"撤单: {order_id}")
            return {'success': True, 'message': '撤单成功'}

    def get_account_info(self):
        """获取账户信息"""
        total_assets = self.cash + self.frozen_cash
        market_value = Decimal('0')
        for pos in self.positions.values():
            market_value += pos['current_price'] * pos['quantity']

        return {
            'account_id': self.account_id,
            'total_assets': float(total_assets + market_value),
            'cash': float(self.cash),
            'frozen_cash': float(self.frozen_cash),
            'available_cash': float(self.cash - self.frozen_cash),
            'market_value': float(market_value),
            'positions': self._positions_view(),
        }

    def _positions_view(self):
        """构造持仓视图（含 T+1 可用数量、跟随行情的现价）。"""
        today = date.today()
        out = []
        for code, pos in self.positions.items():
            cur = pos['current_price']
            mkt = self.market_data.get(code)
            if mkt:
                cur = mkt['price']
            buy_date = pos.get('buy_date')
            avail = pos['quantity'] if (buy_date is None or buy_date < today) else 0
            cost = pos['avg_cost']
            out.append({
                'stock_code': code,
                'quantity': pos['quantity'],
                'available_quantity': avail,
                'avg_cost': float(cost),
                'current_price': float(cur),
                'market_value': float(cur * pos['quantity']),
                'unrealized_pnl': float((cur - cost) * pos['quantity']),
                'unrealized_pnl_pct': float((cur - cost) / cost * 100) if cost else 0.0,
            })
        return out

    def get_orders(self, status=None, start_time=None, end_time=None):
        """获取委托列表"""
        result = list(self.orders.values())
        if status:
            result = [o for o in result if o['status'] == status]
        return sorted(result, key=lambda x: x['created_at'], reverse=True)

    def get_trades(self, start_time=None, end_time=None):
        """获取成交列表"""
        result = list(self.trades)
        if start_time:
            result = [t for t in result if t['timestamp'] >= start_time]
        if end_time:
            result = [t for t in result if t['timestamp'] <= end_time]
        return sorted(result, key=lambda x: x['timestamp'], reverse=True)

    def get_position(self, stock_code):
        """获取指定股票持仓"""
        return self.positions.get(stock_code)


class QmtBroker:
    """迅投 miniQMT（xtquant）真实券商接口（支持平安/招商/华泰/银河等）。

    认证流程：XtQuantTrader(path, session_id) -> start() -> connect() -> subscribe(StockAccount) -> query_stock_asset()。
    使用前需安装并登录券商 miniQMT（极简模式），并将客户端 bin.x64\\Lib\\site-packages 加入 PYTHONPATH。
    """

    def __init__(self, account_id, qmt_path=None, session_id=None):
        from django.conf import settings
        self.account_id = str(account_id)
        self.qmt_path = qmt_path or getattr(settings, 'QMT_MINI_PATH', r'D:\平安证券QMT\userdata_mini')
        self.session_id = int(session_id if session_id is not None else getattr(settings, 'QMT_SESSION_ID', 111))
        self._connected = False
        self._trader = None
        self._account = None
        self.connection_error = None
        self.auth_stage = 'uninitialized'
        if not _XTQUANT_AVAILABLE:
            logger.warning('xtquant 未安装，QmtBroker(%s) 不可用', account_id)
            self.auth_stage = 'missing_sdk'
            self.connection_error = (
                'xtquant 未安装：请先安装并登录券商 miniQMT（极简模式）客户端，'
                '将其 bin.x64\\Lib\\site-packages 加入 PYTHONPATH，并配置 QMT_MINI_PATH 与 QMT_SESSION_ID'
            )
            return

        self._account = StockAccount(self.account_id, 'STOCK')
        self._authenticate()

    def _authenticate(self):
        """执行 miniQMT 握手、资金账号订阅与资产实查认证。"""
        try:
            trader = _get_qmt_trader(self.qmt_path, self.session_id)
            if self.account_id not in _QMT_CONN['subscribed']:
                sub_ret = trader.subscribe(self._account)
                if sub_ret != 0:
                    self.auth_stage = 'subscribe_failed'
                    self.connection_error = (
                        f'资金账号订阅认证失败(code={sub_ret})：请确认 miniQMT 已登录账号 {self.account_id} 且 QMT_SESSION_ID 正确'
                    )
                    return
                _QMT_CONN['subscribed'].add(self.account_id)

            asset = trader.query_stock_asset(self._account)
            if asset is None:
                # 若缓存连接已失效，重置后重连试一次
                _reset_qmt_conn()
                trader = _get_qmt_trader(self.qmt_path, self.session_id)
                sub_ret = trader.subscribe(self._account)
                if sub_ret != 0:
                    self.auth_stage = 'subscribe_failed'
                    self.connection_error = f'资金账号重连订阅失败(code={sub_ret})：请确认 miniQMT 已登录账号 {self.account_id}'
                    return
                _QMT_CONN['subscribed'].add(self.account_id)
                asset = trader.query_stock_asset(self._account)
                if asset is None:
                    self.auth_stage = 'asset_query_failed'
                    self.connection_error = f'资金账号 {self.account_id} 资产查询为空：请确认客户端已登录且账号填写正确'
                    return

            self._trader = trader
            self._connected = True
            self.auth_stage = 'authenticated'
            self.connection_error = None
            logger.info('QMT 认证成功: account=%s path=%s session=%s',
                        self.account_id, self.qmt_path, self.session_id)
        except Exception as e:
            logger.error('QMT 认证失败: %s', e)
            self.auth_stage = 'connect_failed'
            self.connection_error = f'miniQMT 连接认证失败：{e}'

    # ---------- 内部工具 ----------
    def _direction_name(self, d):
        if d == xtconstant.STOCK_BUY:
            return 'buy'
        if d == xtconstant.STOCK_SELL:
            return 'sell'
        return str(d)

    def _order_status_name(self, raw_status):
        """将 xtconstant 委托状态码映射为本地 Order 状态名。"""
        mapping = {
            getattr(xtconstant, 'ORDER_UNREPORTED', None): 'submitted',
            getattr(xtconstant, 'ORDER_WAIT_REPORTING', None): 'submitted',
            getattr(xtconstant, 'ORDER_REPORTED', None): 'submitted',
            getattr(xtconstant, 'ORDER_REPORTED_CANCEL', None): 'submitted',
            getattr(xtconstant, 'ORDER_PARTSUCC_CANCEL', None): 'partial_filled',
            getattr(xtconstant, 'ORDER_PART_CANCEL', None): 'cancelled',
            getattr(xtconstant, 'ORDER_CANCELED', None): 'cancelled',
            getattr(xtconstant, 'ORDER_PART_SUCC', None): 'partial_filled',
            getattr(xtconstant, 'ORDER_SUCCEEDED', None): 'filled',
            getattr(xtconstant, 'ORDER_JUNK', None): 'rejected',
        }
        return mapping.get(raw_status, str(raw_status).lower())

    def _not_ready(self):
        return {'success': False, 'message': self.connection_error or 'QMT 未连接或未通过认证', 'order_id': None}

    def connection_status(self):
        """返回连接与认证状态，供命令行/前端展示诊断信息。"""
        return {
            'connected': self._connected,
            'stage': self.auth_stage,
            'reason': self.connection_error,
        }

    # ---------- 接口方法 ----------
    def place_order(self, stock_code, direction, price, quantity, order_type='limit', dry_run=False):
        if dry_run:
            logger.info('[DRY-RUN] 模拟下单 %s %s %s股 @ %.2f (账户 %s, 未触发实盘QMT报单)',
                        direction, stock_code, int(quantity), float(price), self.account_id)
            return {'success': True, 'message': '演练：未真正报单(实盘QMT未调用)', 'order_id': None, 'dry_run': True}
        if not self._connected:
            return self._not_ready()
        price = float(price)
        quantity = int(quantity)
        qmt_code = _to_qmt_code(stock_code)
        local_code = _from_qmt_code(stock_code)
        op_type = xtconstant.STOCK_BUY if direction == 'buy' else xtconstant.STOCK_SELL
        price_type = xtconstant.FIX_PRICE if order_type == 'limit' else xtconstant.LATEST_PRICE
        try:
            order_id = self._trader.order_stock(
                self._account, qmt_code, op_type, quantity,
                price_type, price, 'auto_mint', '',
            )
            if not order_id or int(order_id) <= 0:
                return {'success': False, 'message': f'下单被拒（返回单号={order_id}，请检查资金/可卖股数/交易时段）', 'order_id': None}
            now = datetime.now()
            return {
                'success': True,
                'message': '委托已提交',
                'order_id': str(order_id),
                'order': {
                    'order_id': str(order_id),
                    'account_id': self.account_id,
                    'stock_code': local_code,
                    'direction': direction,
                    'order_type': order_type,
                    'price': price,
                    'quantity': quantity,
                    'filled_quantity': 0,
                    'filled_amount': 0,
                    'avg_price': 0,
                    'status': 'submitted',
                    'created_at': now,
                    'updated_at': now,
                    'commission': 0,
                    'stamp_duty': 0,
                },
            }
        except Exception as e:
            logger.error('QMT 下单异常: %s', e)
            return {'success': False, 'message': str(e), 'order_id': None}

    def cancel_order(self, order_id):
        if not self._connected:
            return {'success': False, 'message': self.connection_error or 'QMT 未连接'}
        try:
            ret = self._trader.cancel_order_stock(self._account, int(order_id))
            if ret == 0:
                return {'success': True, 'message': '撤单请求已发送'}
            return {'success': False, 'message': f'撤单失败，返回码={ret}'}
        except Exception as e:
            logger.error('QMT 撤单异常: %s', e)
            return {'success': False, 'message': str(e)}

    def get_account_info(self):
        if not self._connected:
            return {'account_id': self.account_id, 'total_assets': 0.0, 'cash': 0.0,
                    'frozen_cash': 0.0, 'available_cash': 0.0, 'market_value': 0.0, 'positions': []}
        asset = self._trader.query_stock_asset(self._account)
        if asset is None:
            return {'account_id': self.account_id, 'total_assets': 0.0, 'cash': 0.0,
                    'frozen_cash': 0.0, 'available_cash': 0.0, 'market_value': 0.0, 'positions': []}
        # XtAsset.cash 为可用资金，frozen_cash 为冻结资金
        cash = float(getattr(asset, 'cash', 0) or 0)
        frozen = float(getattr(asset, 'frozen_cash', 0) or 0)
        mv = float(getattr(asset, 'market_value', 0) or 0)
        total = float(getattr(asset, 'total_asset', cash + frozen + mv) or (cash + frozen + mv))
        positions = []
        for p in (self._trader.query_stock_positions(self._account) or []):
            qty = int(getattr(p, 'volume', 0) or 0)
            if qty <= 0:
                continue
            avail = int(getattr(p, 'can_use_volume', 0) or 0)
            cost = float(getattr(p, 'open_price', 0) or 0)
            pmv = float(getattr(p, 'market_value', 0) or 0)
            cur = float(getattr(p, 'current_price', 0) or 0) or (pmv / qty if qty else 0.0)
            raw_pnl = getattr(p, 'profit', None)
            pnl = float(raw_pnl) if raw_pnl is not None else (pmv - cost * qty)
            raw_pct = getattr(p, 'profit_pct', None)
            pnl_pct = float(raw_pct) if raw_pct is not None else ((cur - cost) / cost * 100 if cost else 0.0)
            positions.append({
                'stock_code': _from_qmt_code(getattr(p, 'stock_code', '')),
                'quantity': qty,
                'available_quantity': avail,
                'avg_cost': cost,
                'current_price': cur,
                'market_value': pmv,
                'unrealized_pnl': pnl,
                'unrealized_pnl_pct': pnl_pct,
            })
        return {
            'account_id': self.account_id,
            'total_assets': total,
            'cash': cash,
            'frozen_cash': frozen,
            'available_cash': cash,
            'market_value': mv,
            'positions': positions,
        }

    def get_orders(self, status=None, start_time=None, end_time=None):
        if not self._connected:
            return []
        orders = []
        for o in (self._trader.query_stock_orders(self._account) or []):
            qty = int(getattr(o, 'order_volume', getattr(o, 'volume', 0)) or 0)
            filled = int(getattr(o, 'traded_volume', getattr(o, 'filled_volume', 0)) or 0)
            raw_st = getattr(o, 'order_status', getattr(o, 'status', ''))
            st = self._order_status_name(raw_st)
            orders.append({
                'order_id': str(getattr(o, 'order_id', '')),
                'stock_code': _from_qmt_code(getattr(o, 'stock_code', '')),
                'direction': self._direction_name(getattr(o, 'order_type', getattr(o, 'direction', 0))),
                'price': float(getattr(o, 'price', 0) or 0),
                'quantity': qty,
                'filled_quantity': filled,
                'status': st,
            })
        if status:
            orders = [x for x in orders if x['status'] == status]
        return sorted(orders, key=lambda x: x['order_id'], reverse=True)

    def get_trades(self, start_time=None, end_time=None):
        if not self._connected:
            return []
        trades = []
        for t in (self._trader.query_stock_trades(self._account) or []):
            raw_ts = getattr(t, 'traded_time', getattr(t, 'trade_time', None))
            if isinstance(raw_ts, datetime):
                ts = raw_ts
            elif isinstance(raw_ts, (int, float)) and raw_ts > 0:
                ts = datetime.fromtimestamp(raw_ts)
            else:
                ts = datetime.now()
            qty = int(getattr(t, 'traded_volume', getattr(t, 'volume', 0)) or 0)
            price = float(getattr(t, 'traded_price', getattr(t, 'price', 0)) or 0)
            amt = float(getattr(t, 'traded_amount', 0) or 0) or (price * qty)
            trades.append({
                'trade_id': str(getattr(t, 'traded_id', getattr(t, 'trade_id', ''))),
                'order_id': str(getattr(t, 'order_id', '')),
                'stock_code': _from_qmt_code(getattr(t, 'stock_code', '')),
                'direction': self._direction_name(getattr(t, 'order_type', getattr(t, 'direction', 0))),
                'price': price,
                'quantity': qty,
                'amount': amt,
                'commission': float(getattr(t, 'commission', 0) or 0),
                'stamp_duty': 0.0,
                'timestamp': ts,
            })
        return sorted(trades, key=lambda x: x['trade_id'], reverse=True)

    def get_position(self, stock_code):
        if not self._connected:
            return None
        target = _from_qmt_code(stock_code)
        for p in (self._trader.query_stock_positions(self._account) or []):
            if _from_qmt_code(getattr(p, 'stock_code', '')) == target:
                return p
        return None

    def update_market_data(self, *args, **kwargs):
        """实盘行情由 QMT 客户端提供，无需手动更新。"""
        return None

    def sync_to_db(self, account):
        """将券商侧持仓同步进本地 Position 模型（保留真实 T+1 可卖股数）。"""
        from trading.models import Position
        from data.models import Stock
        info = self.get_account_info()
        seen = set()
        for p in info.get('positions', []):
            code = p['stock_code']
            stock = Stock.objects.filter(code=code).first()
            if not stock:
                logger.warning('QMT 持仓 %s 不在本地股票表，跳过同步', code)
                continue
            seen.add(code)
            Position.objects.update_or_create(
                account=account, stock=stock,
                defaults={
                    'quantity': p['quantity'],
                    'available_quantity': p['available_quantity'],
                    'avg_cost': p['avg_cost'],
                    'current_price': p['current_price'],
                    'market_value': p['market_value'],
                    'unrealized_pnl': p['unrealized_pnl'],
                    'unrealized_pnl_pct': p['unrealized_pnl_pct'],
                })
        Position.objects.filter(account=account).exclude(stock__code__in=seen).delete()
        return len(seen)


class EastMoneyBroker:
    """东方财富证券适配器（基于 easytrader 驱动 PC 客户端，个人用户可用路径）。

    ⚠️ 重要风险提示（务必先确认你接受再用于实盘）：
      - 东方财富未向个人投资者开放官方量化 API；其 EMT 机构 API 需将程序托管在券商机房、
        且门槛百万级，不适用于个人本地项目。
      - easytrader 通过模拟操作「东方财富 PC 客户端」的界面来下单，依赖客户端窗口/分辨率/焦点，
        客户端一更新就容易失效；且本质上违反东方财富客户端用户协议，存在账号被限制/封禁的风险。
      - 仅建议极小资金试验，且确认你接受上述风险。
    使用前：安装并登录东方财富 PC 客户端；`pip install easytrader`。
    """

    def __init__(self, account_id, **kwargs):
        self.account_id = str(account_id)
        self._user = None
        self.connection_error = None
        try:
            import easytrader
            self._easytrader = easytrader
            try:
                self._user = easytrader.use('东方财富')
                self._user.connect()
                logger.info('东方财富客户端已连接: account=%s', account_id)
            except Exception as e:
                logger.error('东方财富客户端连接失败: %s', e)
                self.connection_error = '东方财富客户端未连接或未登录：请打开并登录东方财富 PC 客户端后重试'
        except Exception:
            logger.warning('easytrader 未安装，EastMoneyBroker(%s) 不可用（pip install easytrader）', account_id)
            self._easytrader = None
            self.connection_error = 'easytrader 未安装：pip install easytrader 并安装登录东方财富 PC 客户端'

    def _ready(self):
        return self._user is not None

    def connection_status(self):
        """返回连接状态与失败原因，供前端展示具体指引。"""
        return {'connected': self._user is not None, 'reason': self.connection_error}

    def place_order(self, stock_code, direction, price, quantity, order_type='limit', dry_run=False):
        if dry_run:
            logger.info('[DRY-RUN] 模拟下单 %s %s %s股 @ %.2f (账户 %s, 未触发东方财富报单)',
                        direction, stock_code, int(quantity), float(price), self.account_id)
            return {'success': True, 'message': '演练：未真正报单(东方财富未调用)', 'order_id': None, 'dry_run': True}
        if not self._ready():
            return {'success': False, 'message': '东方财富客户端未连接或 easytrader 未安装', 'order_id': None}
        try:
            if direction == 'buy':
                entrust = self._user.buy(security=stock_code, price=float(price), amount=int(quantity))
            else:
                entrust = self._user.sell(security=stock_code, price=float(price), amount=int(quantity))
            if not entrust:
                return {'success': False, 'message': '下单未返回委托号', 'order_id': None}
            now = datetime.now()
            return {
                'success': True,
                'message': '委托已提交',
                'order_id': str(entrust),
                'order': {
                    'order_id': str(entrust),
                    'account_id': self.account_id,
                    'stock_code': stock_code,
                    'direction': direction,
                    'order_type': order_type,
                    'price': float(price),
                    'quantity': int(quantity),
                    'filled_quantity': 0,
                    'filled_amount': 0,
                    'avg_price': 0,
                    'status': 'submitted',
                    'created_at': now,
                    'updated_at': now,
                    'commission': 0,
                    'stamp_duty': 0,
                },
            }
        except Exception as e:
            logger.error('东方财富下单异常: %s', e)
            return {'success': False, 'message': str(e), 'order_id': None}

    def cancel_order(self, order_id):
        if not self._ready():
            return {'success': False, 'message': '东方财富客户端未连接'}
        try:
            self._user.cancel_entrust(order_id)
            return {'success': True, 'message': '撤单成功'}
        except Exception as e:
            logger.error('东方财富撤单异常: %s', e)
            return {'success': False, 'message': str(e)}

    def get_account_info(self):
        if not self._ready():
            return {'account_id': self.account_id, 'total_assets': 0.0, 'cash': 0.0,
                    'frozen_cash': 0.0, 'available_cash': 0.0, 'market_value': 0.0, 'positions': []}
        try:
            bal = (self._user.get_balance() or [{}])[0]
            cash = float(bal.get('可用资金', bal.get('可用的余额', 0)) or 0)
            total = float(bal.get('总资产', cash) or cash)
            market_value = float(bal.get('市值', bal.get('股票市值', 0)) or 0)
            positions = []
            for p in (self._user.get_position() or []):
                qty = int(p.get('可用余额', p.get('股票余额', p.get('持仓', 0)) or 0))
                cur = float(p.get('市价', p.get('当前价', 0) or 0))
                cost = float(p.get('成本价', 0) or 0)
                pmv = float(p.get('市值', 0) or 0)
                pnl = float(p.get('盈亏', 0) or 0)
                positions.append({
                    'stock_code': str(p.get('证券代码', p.get('stock_code', ''))),
                    'quantity': qty,
                    'avg_cost': cost,
                    'current_price': cur,
                    'market_value': pmv,
                    'unrealized_pnl': pnl,
                    'unrealized_pnl_pct': (float(p.get('盈亏比例', 0) or 0)),
                })
            return {
                'account_id': self.account_id,
                'total_assets': total,
                'cash': cash,
                'frozen_cash': 0.0,
                'available_cash': cash,
                'market_value': market_value,
                'positions': positions,
            }
        except Exception as e:
            logger.error('东方财富查询异常: %s', e)
            return {'account_id': self.account_id, 'total_assets': 0.0, 'cash': 0.0,
                    'frozen_cash': 0.0, 'available_cash': 0.0, 'market_value': 0.0, 'positions': []}

    def get_orders(self, status=None, start_time=None, end_time=None):
        if not self._ready():
            return []
        try:
            return [{
                'order_id': str(o.get('委托号', o.get('order_id', ''))),
                'stock_code': str(o.get('证券代码', o.get('stock_code', ''))),
                'direction': 'buy' if str(o.get('操作', '')).find('买') >= 0 else 'sell',
                'price': float(o.get('委托价格', 0) or 0),
                'quantity': int(o.get('委托数量', o.get('数量', 0) or 0)),
                'filled_quantity': int(o.get('成交数量', 0) or 0),
                'status': str(o.get('状态', '')),
            } for o in (self._user.today_entrusts or [])]
        except Exception:
            return []

    def get_trades(self, start_time=None, end_time=None):
        if not self._ready():
            return []
        try:
            return [{
                'trade_id': str(t.get('成交编号', t.get('trade_id', ''))),
                'order_id': str(t.get('委托号', '')),
                'stock_code': str(t.get('证券代码', '')),
                'direction': 'buy' if str(t.get('操作', '')).find('买') >= 0 else 'sell',
                'price': float(t.get('成交均价', t.get('价格', 0) or 0)),
                'quantity': int(t.get('成交数量', 0) or 0),
                'amount': float(t.get('成交金额', 0) or 0),
                'commission': float(t.get('手续费', 0) or 0),
                'stamp_duty': 0.0,
                'timestamp': datetime.now(),
            } for t in (self._user.today_trades or [])]
        except Exception:
            return []

    def get_position(self, stock_code):
        if not self._ready():
            return None
        for p in (self._user.get_position() or []):
            if str(p.get('证券代码', p.get('stock_code', ''))) == stock_code:
                return p
        return None

    def update_market_data(self, *args, **kwargs):
        """行情由东方财富客户端提供，无需手动更新。"""
        return None


# Broker注册表（模拟多券商）
_brokers = {}


# 支持迅投 QMT(miniQMT) 的券商 -> 统一走 QmtBroker（xt_trader）
# 招商/平安/金元 以及华泰/银河/中泰/广发 均支持 QMT
QMT_BROKERS = {'qmt', 'ht', 'yh', 'zt', 'gf', 'pa', 'cms', 'jy'}


def get_broker(account_id='mock_001', initial_cash=100000, broker_type=None):
    """根据账户类型获取券商实例。

    - broker_type in QMT_BROKERS -> QmtBroker（迅投 miniQMT 实盘）
    - broker_type == 'em'        -> EastMoneyBroker（东方财富，easytrader，个人可用但有风险）
    - 其他 / mock                -> MockBroker（模拟）
    """
    if broker_type is None:
        try:
            from trading.models import Account
            acc = Account.objects.filter(account_id=account_id).first()
            broker_type = acc.broker if acc else 'mock'
        except Exception:
            broker_type = 'mock'
    if broker_type == 'mock':
        if account_id not in _brokers:
            _brokers[account_id] = MockBroker(account_id, initial_cash)
        return _brokers[account_id]
    if broker_type in QMT_BROKERS:
        return QmtBroker(account_id)
    if broker_type == 'em':
        return EastMoneyBroker(account_id)
    # 兜底：未知类型按模拟处理
    if account_id not in _brokers:
        _brokers[account_id] = MockBroker(account_id, initial_cash)
    return _brokers[account_id]


def reset_broker(account_id='mock_001'):
    """重置券商"""
    if account_id in _brokers:
        del _brokers[account_id]


def create_placeholder_account_data(account_id='mock_001', user_id=1):
    """创建模拟账户初始数据（用于前端展示）"""
    from trading.models import Account, Position, Order, Trade, DailyPnL
    from data.models import Stock
    from datetime import date

    # 检查是否已有账户
    if Account.objects.filter(account_id=account_id).exists():
        return None

    account = Account.objects.create(
        name='模拟账户',
        broker='mock',
        account_id=account_id,
        is_active=True,
    )

    # 创建一些模拟数据
    mock_stocks = ['000001', '000002', '600519', '601318']
    stock_objects = Stock.objects.filter(code__in=mock_stocks)

    for stock in stock_objects:
        import random
        qty = random.randint(500, 2000)
        price = random.uniform(10, 100)
        Position.objects.create(
            account=account,
            stock=stock,
            quantity=qty,
            available_quantity=qty,
            avg_cost=price * 0.95 if random.random() > 0.5 else price * 1.05,
            current_price=price,
            market_value=qty * price,
            unrealized_pnl=qty * price - qty * price * 0.95,
        )

    return account