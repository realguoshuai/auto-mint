# Auto-Mint 量化交易系统设计文档

## 项目概述

**项目名称：** Auto-Mint 量化交易系统

**目标：** 开发一个支持A股股票的分钟级日内量化交易系统，包含策略回测、实时行情、账户管理和自动交易执行功能。

**技术栈：**
- 后端：Python 3.10+ / Django 4.x / Django REST Framework
- 前端：Vue 3 / Element Plus / ECharts
- 数据库：PostgreSQL / TimescaleDB（时序数据）
- 消息队列：Redis / Celery
- 数据源：AkShare、Tushare（免费API）

---

## 核心功能模块

### 1. 数据采集模块
- 从AkShare/Tushare获取分钟级K线数据
- 实时行情订阅（WebSocket推送）
- 数据清洗与存储
- 定时任务更新历史数据

### 2. 策略引擎模块
- 策略基类（Strategy Base）
- 趋势策略（均线、动量）
- 均值回归策略
- 策略参数配置
- 信号生成与执行

### 3. 回测系统模块
- 历史数据回放
- 模拟交易引擎
- 收益曲线计算
- 风险指标计算（夏普率、最大回撤等）
- 回测报告生成

### 4. 交易执行模块
- 证券公司API对接（华泰/银河）
- 下单/撤单接口
- 持仓管理
- 委托成交查询

### 5. 风控模块
- 单笔止损
- 日内止损
- 持仓上限控制
- 流动性检查

### 6. 前端展示模块
- 实时行情看板
- 策略配置界面
- 回测结果可视化
- 交易记录与持仓
- 收益曲线图表

---

## 系统架构

```
┌─────────────────────────────────────────────────────────────┐
│                        Vue 3 前端                            │
│  ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐           │
│  │行情看板  │ │策略配置  │ │回测报告  │ │交易管理  │           │
│  └─────────┘ └─────────┘ └─────────┘ └─────────┘           │
└─────────────────────────────────────────────────────────────┘
                              │
                         REST API / WebSocket
                              │
┌─────────────────────────────────────────────────────────────┐
│                       Django 后端                            │
│  ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐           │
│  │数据采集  │ │策略引擎  │ │回测系统  │ │交易执行  │           │
│  └─────────┘ └─────────┘ └─────────┘ └─────────┘           │
│  ┌─────────────────────────────────────────────┐            │
│  │              Celery 任务队列                  │            │
│  └─────────────────────────────────────────────┘            │
└─────────────────────────────────────────────────────────────┘
                              │
┌─────────────────────────────────────────────────────────────┐
│                    PostgreSQL / TimescaleDB                   │
│  ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐           │
│  │行情数据  │ │策略配置  │ │交易记录  │ │账户信息  │           │
│  └─────────┘ └─────────┘ └─────────┘ └─────────┘           │
└─────────────────────────────────────────────────────────────┘
```

---

## 数据模型

### 核心表设计

```python
# 股票基本信息
class Stock(models.Model):
    code = CharField(max_length=20)      # 股票代码
    name = CharField(max_length=100)     # 股票名称
    exchange = CharField(max_length=10)  # 交易所
    status = CharField(max_length=10)    # 状态

# 分钟K线数据
class MinuteBar(models.Model):
    stock = ForeignKey(Stock)
    timestamp = DateTimeField()          # 时间戳
    open = DecimalField()                # 开盘价
    high = DecimalField()                # 最高价
    low = DecimalField()                 # 最低价
    close = DecimalField()               # 收盘价
    volume = BigIntegerField()           # 成交量
    amount = DecimalField()              # 成交额

# 策略配置
class Strategy(models.Model):
    name = CharField(max_length=100)     # 策略名称
    type = CharField(max_length=50)      # 策略类型
    parameters = JSONField()             # 策略参数
    status = CharField(max_length=10)    # 状态

# 回测记录
class Backtest(models.Model):
    strategy = ForeignKey(Strategy)
    start_date = DateTimeField()
    end_date = DateTimeField()
    initial_capital = DecimalField()     # 初始资金
    final_capital = DecimalField()       # 最终资金
    sharpe_ratio = DecimalField()        # 夏普率
    max_drawdown = DecimalField()        # 最大回撤

# 交易记录
class Trade(models.Model):
    stock = ForeignKey(Stock)
    strategy = ForeignKey(Strategy)
    direction = CharField(max_length=5)  # buy/sell
    price = DecimalField()               # 成交价格
    quantity = IntegerField()            # 成交数量
    amount = DecimalField()              # 成交金额
    timestamp = DateTimeField()

# 持仓
class Position(models.Model):
    stock = ForeignKey(Stock)
    strategy = ForeignKey(Strategy)
    quantity = IntegerField()            # 持仓数量
    avg_cost = DecimalField()            # 平均成本
    current_price = DecimalField()       # 当前价格
    unrealized_pnl = DecimalField()      # 浮动盈亏
```

---

## API 设计

### 核心接口

```
# 数据相关
GET  /api/stocks/                    # 获取股票列表
GET  /api/stocks/{code}/bars/        # 获取K线数据
GET  /api/market/quote/{code}        # 获取实时行情
WS   /ws/market/                     # WebSocket行情推送

# 策略相关
GET  /api/strategies/                # 获取策略列表
POST /api/strategies/                # 创建策略
PUT  /api/strategies/{id}/           # 更新策略
POST /api/strategies/{id}/start/     # 启动策略
POST /api/strategies/{id}/stop/      # 停止策略

# 回测相关
POST /api/backtests/                 # 创建回测任务
GET  /api/backtests/{id}/            # 获取回测结果
GET  /api/backtests/{id}/trades/     # 获取回测交易记录
GET  /api/backtests/{id}/equity/     # 获取资金曲线

# 交易相关
GET  /api/positions/                 # 获取持仓
GET  /api/orders/                    # 获取委托记录
POST /api/orders/                    # 手动下单
DELETE /api/orders/{id}/             # 撤单
```

---

## 实现顺序

1. **基础框架搭建** - Django项目初始化、数据库配置
2. **数据采集模块** - AkShare/Tushare数据接入
3. **回测系统** - 历史数据回测
4. **策略引擎** - 趋势和均值回归策略
5. **前端界面** - Vue3项目搭建、页面开发
6. **交易执行** - 证券API对接
7. **风控系统** - 止损和仓位控制
8. **联调测试** - 完整流程测试

---

## 风险提示

1. A股T+1交易限制：日内交易需考虑持仓
2. 免费API数据延迟：AkShare/Tushare可能有延迟
3. 实盘交易风险：建议先用模拟盘测试
4. 合规性：需符合证监会相关规定

---

**设计完成，准备开始实现？**
