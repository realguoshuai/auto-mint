# Auto-Mint

A 股日内量化交易系统：策略信号 → 一键下单 → 持仓管理。支持**模拟账户**与**券商实盘**（迅投 miniQMT / 东方财富）。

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

## 安全说明
- `db.sqlite3`、`.env`、`venv/`、`.workbuddy/` 等含敏感信息的文件已 gitignore，不会上传。
- 接入实盘前请看 `docs/qmt-setup.md`。

## 文档
- `docs/daily-workflow.md`：每日操作流程与定时自动扫描
- `docs/qmt-setup.md`：券商实盘接入指南
