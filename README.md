# Auto-Mint

A 股日内量化交易系统：策略信号 → 一键下单 → 持仓管理。支持**模拟账户**与**券商实盘**（迅投 miniQMT，含平安证券等；东方财富 easytrader）。

## 技术栈
- 后端：Django 4.2 + Django REST Framework + Token 认证
- 前端：Vue 3 + Element Plus + ECharts + Vite
- 行情：akshare；券商接口：`MockBroker` / `QmtBroker`(xt_trader) / `EastMoneyBroker`(easytrader)

## 快速开始
```bash
# 1. 后端
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
venv\Scripts\python.exe manage.py migrate
venv\Scripts\python.exe manage.py runserver

# 2. 前端（另开终端）
cd frontend
npm install
npm run dev
```
或一键启动（Windows）：双击 `start.bat`。

## 功能
- **交易台**：扫描当日信号、一键执行、持仓 / 资金看板
- **策略**：均线 / RSI / MACD / 布林 / 动量 / 均值回归
- **回测**、**账户中心**（模拟 + 实盘券商接入）

### 交易模型（A 股 T+1）
采用**底仓 ticking 模型**：
- 当日买入的股票 `T+1` 锁定（可用持仓为 0，风控自动拦截当日卖出）
- 卖出只作用于**昨日可用持仓**，今日新开仓不进入当日可卖
- 实盘信号与回测共用同一套 `strategy/engine.py` 信号生成器，保证「回测即实盘」

### 自动交易
开启账户 `auto_execute` 后，可扫描待执行信号并自动下单：
- 管理命令：`python manage.py auto_trade --account <id> [--loop --interval 60] [--side buy|sell|both] [--dry-run]`
- API：`POST /api/accounts/<id>/auto_trade/`
- 受 `auto_execute` / `max_daily_trades` / 风控闸门约束；交易日 15:00 前 5 分钟停止新开仓
- 下单与风控离场（止损 / 止盈 / 移动止盈）共用 `strategy/execution.py::execute_signal`
- **演练模式（DRY-RUN）**：接真券商前默认只跑风控并通知、不真正报单。命令加 `--dry-run`、前端「演练模式」开关均可控制；详见下节。

### 组合级风控（`trading/risk.py`）
- 停牌 / 退市：买卖均禁；ST / `*ST`：仅禁买入（持仓可正常离场）
- 账户日亏损熔断：`max_daily_loss_pct` 触顶自动停止买入
- 单票仓位上限：`max_position_pct` 按账户权益比例校验

### 订单全生命周期（`trading/order_sync.py`）
- `Order` 状态机：`submitted → partial_filled → filled / cancelled`
- 成交落库 `Trade`（按 `order_id` 关联 `Order`）
- 管理命令：`python manage.py sync_orders [--account <id> | --all]`
- `auto_trade` 循环 / 视图接入自动同步

### 日终对账（`trading/reconcile.py`）
- 管理命令：`python manage.py reconcile [--account <id> | --all]`
- 券商持仓 → `Position`、资金 → 账户快照、`DailyPnL` 回写

### 实盘安全网：DRY_RUN 演练模式
接真券商前，系统默认处于**演练模式**：所有报单 / 卖出只跑风控并推送通知，**不真正向券商报单、不落库、不消耗信号**。这是接真钱前最重要的安全网。

- **默认即演练**：`backend/settings.py` 中 `AUTO_MINT_DRY_RUN` 默认 `True`；前端「演练模式」开关（顶部工具栏 / 手动下单面板）默认也开。
- **手动演练**：信号「执行」、账户「自动执行」、「监控离场」、手动下单——均带演练开关，演练时返回「未真实报单」提示，且不落库。
- **守护进程演练**：`run_daemon` 默认按 settings 走演练；可加 `--dry-run` 强制演练、`--no-reconcile` 关对账。
- **一键平安演练**：`scripts/run_pingan_dryrun.bat <平安资金账号>`，强制 `--dry-run` 常驻跑完整流程（信号扫描 → 风控预演 → 自动执行 / 离场演练 → 通知）。
- **切真钱**：确认演练无误后，设 `AUTO_MINT_DRY_RUN=0` 并关闭前端「演练模式」开关，再启动守护进程 / `auto_trade`。
- 平安证券等 QMT 券商接入与演练细节，见 `docs/qmt-setup.md` 第 7 节。

### 紧急停止（kill switch）+ 守护进程自愈
真钱交易的最后保险，两层兜底：

- **一键紧急停止**：前端工作台 / 交易页顶部的红色「紧急停止」按钮（或 `POST /api/accounts/<id>/panic/`）。默认**真实执行**（不受演练开关影响，点了就真撤真平）：撤销该账户全部未成交委托 + 市价清掉全部可用持仓 + 关闭自动交易，并推送告警。想先看影响范围可传 `?dry_run=true` 仅预览。
- **守护进程自愈**：`run_daemon` 每轮重新读取账户状态，并**交易前检测券商连接**；断线 / 交易轮异常时立即暂停该账户自动交易、节流推送告警、累计失败计数；连续失败达 `--max-failures`（默认 3）次则**永久关闭该账户自动交易**（需人工排查后重开），避免失控报单。恢复连接后自动续跑。

## 管理命令一览
| 命令 | 作用 |
|---|---|
| `auto_trade` | 扫描信号并自动下单（支持 `--loop` 守护、`--dry-run` 演练） |
| `run_daemon` | 无人值守守护进程：自动交易 + 风控离场 + 日终对账 一体化常驻循环（支持 `--dry-run` / `--account` / `--side` / `--trade-interval` / `--monitor-interval` / `--no-reconcile` / `--max-failures` 连续失败阈值）。交易前检测券商连接，断线/异常即暂停并累计失败，达阈值永久关闭该账户自动交易 |
| `sync_orders` | 回查券商成交，更新 `Order` 状态机与 `Trade` |
| `reconcile` | 日终对账，券商持仓 / 资金回写数据库 |

## 安全说明
- `db.sqlite3`、`.env`、`venv/`、`.workbuddy/` 等含敏感信息的文件已 gitignore，不会上传。
- 接入实盘前请看 `docs/qmt-setup.md`。

## 文档
- `docs/daily-workflow.md`：每日操作流程与定时自动扫描
- `docs/qmt-setup.md`：券商实盘接入指南
