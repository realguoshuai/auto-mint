# Auto-Mint 接入迅投 miniQMT（实盘券商接口）

本文档说明如何在 Windows 上将 Auto-Mint 对接真实券商，使用**迅投 miniQMT（xt_trader）** 官方 Python API。

> 当前 `trading/broker.py` 已内置 `QmtBroker`，与 `MockBroker` 接口完全一致，前端/视图无需改动。本步骤只需：装客户端 → 配路径 → 建 qmt 账户。

---

## 0. 券商支持矩阵（优先：平安 / 招商 / 金元 / 东方财富）

| 券商 | 官方接口 | 本项目适配器 | 备注 |
|------|----------|--------------|------|
| 招商证券 | 迅投 QMT(miniQMT) / Ptrade | `QmtBroker`（xt_trader） | 需开通 QMT 权限（门槛约 50-100 万） |
| 平安证券 | 迅投 QMT / Ptrade（PAQuant+） | `QmtBroker` | 需开通 QMT 权限（约 50 万） |
| 金元证券 | 多接迅投/恒生（**需向客户经理确认**） | `QmtBroker`（假设 QMT） | 开户时确认是否提供 miniQMT |
| 东方财富 | **个人无官方 API**；机构 EMT 需托管机房 | `EastMoneyBroker`（easytrader） | 个人唯一自动路径，UI 自动化，**有封号/合规风险** ⚠️ |
| 华泰/银河/中泰/广发 | 迅投 QMT | `QmtBroker` | 同 QMT 路径 |
| 模拟 | — | `MockBroker` | 本地内存模拟，无需客户端 |

账户 `broker` 字段对应值：`cms`(招商) / `pa`(平安) / `jy`(金元) / `em`(东方财富) / `ht` `yh` `zt` `gf` / `qmt` / `mock`。
`get_broker()` 会按账户 `broker` 自动选择适配器，前端与视图无需改动。

> 东方财富特别说明：其 EMT 机构 API 需把程序托管在券商机房、百万级起，不适合个人本地项目；
> 本项目的 `EastMoneyBroker` 走 easytrader 驱动 PC 客户端，属半官方/灰色路径，请确认你接受风险后再用。

---

## 1. 前置条件

- Windows 电脑（已装好 Auto-Mint 的 Python 环境，见 `start.bat` / `requirements.txt`）。
- 在券商（国金、国盛、招商、广发等多数头部券商均支持）**开通 QMT / 量化交易权限**（通常有资金门槛，具体咨询开户券商）。
- 从券商处获取并安装 **miniQMT 客户端**，启用「极简模式 / miniQMT」。

## 2. 让 Python 能 import xt_trader

`xt_trader` 不是 PyPI 包，由 QMT 客户端自带。两种办法二选一：

**办法 A（推荐，环境变量）：** 把客户端自带的包目录加入 `PYTHONPATH`
```
# 客户端安装目录下的 Python 包路径（含 xt_trader 的目录），示例（新版客户端）：
D:\平安证券QMT\bin.x64
# 旧版客户端路径可能是 D:\平安证券QMT\bin.x64\Lib\site-packages，以你实际目录为准
```
在「系统环境变量 → PYTHONPATH」追加上述路径，或在启动后端前执行：
```bat
set PYTHONPATH=D:\平安证券QMT\bin.x64;%PYTHONPATH%
```

**办法 B：** 将 `xt_trader` 目录直接复制到项目的 `venv\Lib\site-packages` 下。

验证：`python -c "import xt_trader; print('ok')"` 不报错即成功。

## 3. 配置 QMT 路径

在 `backend/settings.py` 已新增：
```python
QMT_MINI_PATH = os.environ.get('QMT_MINI_PATH', r'D:\平安证券QMT\userdata_mini')
QMT_SESSION_ID = int(os.environ.get('QMT_SESSION_ID', '111'))
```
把 `QMT_MINI_PATH` 指向你客户端真实的 `userdata_mini` 目录（在环境变量里设最干净），例如：
```bat
set QMT_MINI_PATH=D:\国金QMT\userdata_mini
```

## 4. 新建 qmt 交易账户

通过 Django 管理后台或 API 新建一个 `Account`，关键字段：
- `broker` 选择 **迅投QMT**（值 `qmt`）
- `account_id` 填你的**券商资金账号**（即 QMT 登录的账号）
- `is_active` 勾选

前端账户下拉、API 的 `broker` 过滤都会自动出现「迅投QMT」。

## 5. 启动并验证

```bat
# 1) 先启动 miniQMT 客户端并登录（极简模式）
# 2) 启动后端
python manage.py runserver
```
调用账户汇总接口 `GET /api/accounts/{id}/summary`：
- 能返回真实总资产/持仓 → 接入成功。
- 返回空或日志报 `xt_trader 未安装` / `QMT 连接失败` → 检查第 2、3 步路径与客户端是否登录。

## 6. 同步持仓到本地库（可选）

`QmtBroker.sync_to_db(account)` 可把券商侧持仓刷进本地 `Position` 表，建议由 Celery 定时任务周期性调用（例如每 3 秒）。未配置也不影响下单/撤单/查询。

## 7. 平安证券专属接入指南（资金账户）

平安证券官方支持迅投 QMT，走 `QmtBroker`，全流程如下：

### 7.1 开通权限
1. 联系平安证券客户经理（或 App 内「量化交易」入口）申请 **QMT / 量化交易权限**。
   - 门槛通常为账户资产约 50 万（以客户经理答复为准，部分渠道有活动门槛更低）。
   - 说明用途：「个人程序化交易，使用 miniQMT 极简模式 + Python API 下单」。
2. 审核通过后，券商会给你 **平安版 QMT 客户端** 下载地址和登录方式（登录账号 = 你的资金账号）。

### 7.2 安装与配置
1. 安装平安 QMT 客户端（假设装在 `D:\平安证券QMT`），登录时勾选**「极简模式」（miniQMT）**。
2. 把客户端 Python 包加入 PYTHONPATH：
   ```bat
   set PYTHONPATH=D:\平安证券QMT\bin.x64;%PYTHONPATH%
   ```
3. 设置 QMT 数据目录环境变量：
   ```bat
   set QMT_MINI_PATH=D:\平安证券QMT\userdata_mini
   ```

### 7.3 在系统里创建平安资金账户（一条命令）
```bat
venv\Scripts\python.exe manage.py create_account --broker pa --account-id 你的平安资金账号 --name "平安实盘"
```
该命令会：创建/更新 `Account` 记录（broker=`pa`，自动路由到 `QmtBroker`）→ 立即做一次**连接自检**：
- 打印「QMT 已连接 ✓ 总资产 …」→ 接入成功；
- 提示「QMT 未连接」→ 客户端没启动/没登录/PYTHONPATH 未生效，账户记录已保存，装好后重跑命令即可。

### 7.4 验证下单链路（建议先小额）
1. 启动后端，前端「交易」页选择「平安实盘」账户；
2. 先查询：`GET /api/accounts/{id}/summary` 应显示真实资金与持仓；
3. 实盘首单建议 100 股低价 ETF/股票，确认成交后再放开策略。

### 7.5 接平安后先做演练（强烈建议，先不花真钱）
系统内置 `DRY_RUN` 演练开关：开启时，自动交易（守护进程/auto_trade）、**前端手动执行**、风控离场与手动下单**都不会真正报单或卖出**，仅跑完风控并把「将要下的单」推送通知给你，便于核对信号与报单参数。

- **默认即演练**：`backend/settings.py` 中 `AUTO_MINT_DRY_RUN` 默认 `True`；命令行 `--dry-run` 可强制，未显式关闭时任何路径都不会真报单。
- **前端手动演练**：看板「工作台」顶部有 **演练模式 / 实盘** 开关（默认演练）；交易页「手动下单」面板也有同款开关。演练时点击「执行 / 自动执行 / 监控离场 / 买入下单」只会模拟、不落库、不消耗信号。
- **手动演练一轮（命令行）**：
  ```bat
  venv\Scripts\python.exe manage.py auto_trade --account 你的平安资金账号 --dry-run
  ```
  观察通知里的「演练买入/演练卖出」是否与你预期一致。
- **一键演练（推荐）**：直接用脚本启动平安演练守护进程：
  ```bat
  scripts\run_pingan_dryrun.bat 你的平安资金账号
  ```
  脚本会设好 `QMT_MINI_PATH` / `QMT_SESSION_ID` / `PYTHONPATH` 并以 `--dry-run` 常驻运行（先按脚本顶部注释填好你的真实客户号与目录）。守护进程启动会打印 `模式=演练(DRY-RUN)`。
- **守护进程演练**：直接 `run_daemon` 会在演练模式下常驻，只模拟不下单。
- **切真钱**：确认无误后，关闭前端「演练模式」开关，并设环境变量 `AUTO_MINT_DRY_RUN=0` 再启动守护进程/auto_trade，即切换为真实报单。

> 注意：`QMT_SESSION_ID` 是迅投分配的客户号（**不是**平安资金账号），由开户券商提供，请向客户经理索取真实值；填错会导致连接失败。

> 安全网覆盖说明：演练模式对 `broker != 'mock'` 的账户，在 `execute_signal` 与三个券商 `place_order`（Mock / Qmt / 东方财富）中**提前返回、绝不触碰券商**；`monitor_exit` 也支持演练不真卖。这样接真券商初期即使手滑也能先零成本试跑。

- **真钱兜底（kill switch）**：前端工作台 / 交易页顶部红色「紧急停止」按钮（`POST /api/accounts/<id>/panic/`）。默认真实执行——撤销该账户全部未成交委托 + 市价清掉全部可用持仓 + 关闭自动交易，并推送告警。演练预览用 `?dry_run=true`。守护进程 `run_daemon` 另含自愈：交易前检测券商连接，断线/异常即暂停并累计失败，达 `--max-failures`（默认 3）次永久关闭该账户自动交易，避免失控报单。

---

## 8. 已知约束 / 注意事项

- **T+1**：A 股当日买入不可当日卖出，`QmtBroker` 不做此校验，请在策略层处理。
- **xt_trader 版本差异**：不同券商客户端的 `xt_trader` 方法名/常量可能略有差异；本适配器已对字段做 `getattr` 容错，若某券商版本接口签名不同，以该券商提供的 `xt_trader` 文档为准微调 `trading/broker.py`。
- **合规性**：实盘交易请遵守证监会及券商规定，建议先用模拟盘（`broker='mock'`）跑通完整流程，再切换 `qmt`。
- **稳定性**：`xt_trader.connect` 为进程级单例，已在模块内做连接缓存，多个 `QmtBroker` 实例共用同一连接。
