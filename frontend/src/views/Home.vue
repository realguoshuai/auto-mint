<template>
  <div class="workbench">
    <!-- 顶部工具栏 -->
    <div class="toolbar">
      <div class="toolbar-left">
        <el-select
          v-model="accountId"
          placeholder="选择账户"
          class="account-select"
          @change="onAccountChange"
        >
          <el-option
            v-for="a in accounts"
            :key="a.id"
            :label="`${a.name}（${a.broker_display}）`"
            :value="a.id"
          />
        </el-select>
        <el-button type="primary" :loading="scanning" @click="runScan">
          <el-icon><Refresh /></el-icon> 扫描信号
        </el-button>
        <el-divider direction="vertical" />
        <el-switch
          v-model="autoExec"
          active-text="自动交易"
          inline-prompt
          :loading="savingAuto"
          @change="toggleAutoExec"
        />
        <el-button size="small" @click="openAutoDialog">
          <el-icon><Setting /></el-icon> 设置
        </el-button>
        <el-button size="small" type="success" :loading="autoTrading" @click="runAutoTrade">
          <el-icon><VideoPlay /></el-icon> 自动执行
        </el-button>
        <el-button size="small" type="danger" :loading="panicking" @click="panicStop">
          <el-icon><SwitchButton /></el-icon> 紧急停止
        </el-button>
        <el-button size="small" :loading="reconciling" @click="runReconcile">
          <el-icon><DataLine /></el-icon> 日终对账
        </el-button>
        <el-switch
          v-model="autoRefresh"
          active-text="自动刷新"
          inline-prompt
          @change="toggleAuto"
        />
        <el-switch
          v-model="dryRun"
          active-text="演练模式"
          inactive-text="实盘"
          inline-prompt
          :title="dryRun ? '演练：手动/自动下单只模拟不报单' : '实盘：下单将真正报单（花真钱）'"
        />
        <el-tag v-if="dryRun" type="warning" size="small" effect="plain">DRY-RUN</el-tag>
        <span v-if="lastScan" class="last-scan">最近扫描：{{ lastScan }}</span>
      </div>
      <div class="toolbar-right">
        <el-tag v-if="summary && summary.connected === false" type="warning" size="small" :title="summary.reason">
          券商未连接
        </el-tag>
        <el-tag v-else-if="summary && summary.connected" type="success" size="small">
          已连接
        </el-tag>
      </div>
    </div>

    <!-- 资产概览 -->
    <el-row :gutter="16" class="stat-row">
      <el-col :span="6">
        <el-card shadow="never" class="stat-card">
          <div class="stat-label">总资产</div>
          <div class="stat-value">¥{{ fmt(summary?.total_assets) }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never" class="stat-card">
          <div class="stat-label">可用资金</div>
          <div class="stat-value">¥{{ fmt(summary?.available_cash) }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never" class="stat-card">
          <div class="stat-label">持仓市值</div>
          <div class="stat-value">¥{{ fmt(summary?.market_value) }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never" class="stat-card">
          <div class="stat-label">待执行信号</div>
          <div class="stat-value accent">{{ pendingCount }}</div>
        </el-card>
      </el-col>
    </el-row>

    <!-- 主体：信号看板 + 持仓 -->
    <el-row :gutter="16" class="main-row">
      <el-col :span="15">
        <el-card shadow="never" class="panel">
          <div class="panel-head">
            <span class="panel-title">今日信号</span>
            <el-radio-group v-model="statusFilter" size="small" @change="loadSignals">
              <el-radio-button label="pending">待执行</el-radio-button>
              <el-radio-button label="all">全部</el-radio-button>
            </el-radio-group>
          </div>
          <el-table :data="signals" v-loading="loadingSignals" size="small" height="460">
            <el-table-column prop="timestamp" label="时间" width="90">
              <template #default="{ row }">{{ fmtTime(row.timestamp) }}</template>
            </el-table-column>
            <el-table-column label="标的" width="110">
              <template #default="{ row }">
                <div class="stock-cell">
                  <span class="stock-code">{{ row.stock_code }}</span>
                  <span class="stock-name">{{ row.stock_name }}</span>
                </div>
              </template>
            </el-table-column>
            <el-table-column prop="strategy_name" label="策略" width="120" />
            <el-table-column label="方向" width="70">
              <template #default="{ row }">
                <el-tag :type="row.signal_type === 'buy' ? 'danger' : 'success'" size="small" effect="dark">
                  {{ row.signal_type === 'buy' ? '买入' : '卖出' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="price" label="价格" width="80" align="right">
              <template #default="{ row }">{{ row.price }}</template>
            </el-table-column>
            <el-table-column prop="strength" label="强度" width="70" align="right">
              <template #default="{ row }">{{ row.strength }}</template>
            </el-table-column>
            <el-table-column prop="reason" label="理由" min-width="120" show-overflow-tooltip />
            <el-table-column label="状态" width="80">
              <template #default="{ row }">
                <el-tag size="small" :type="statusTag(row.status)">{{ row.status_display }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="120" fixed="right">
              <template #default="{ row }">
                <el-button
                  v-if="row.status === 'pending'"
                  type="primary" link size="small"
                  @click="executeSignal(row)"
                >执行</el-button>
                <el-button
                  v-if="row.status === 'pending'"
                  type="info" link size="small"
                  @click="ignoreSignal(row)"
                >忽略</el-button>
                <span v-else class="done-text">—</span>
              </template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-col>

      <el-col :span="9">
        <el-card shadow="never" class="panel">
          <div class="panel-head">
            <span class="panel-title">当前持仓</span>
            <div class="panel-actions">
              <el-button size="small" @click="openDefaultDialog">
                <el-icon><Setting /></el-icon> 默认风控
              </el-button>
              <el-button size="small" type="warning" :loading="checking" @click="checkExit">
                <el-icon><Bell /></el-icon> 检查止损
              </el-button>
            </div>
          </div>
          <el-table :data="positions" v-loading="loadingSummary" size="small" height="460">
            <el-table-column prop="stock_code" label="代码" width="78" />
            <el-table-column prop="quantity" label="数量" width="64" align="right" />
            <el-table-column label="成本" width="68" align="right">
              <template #default="{ row }">{{ row.avg_cost?.toFixed(2) }}</template>
            </el-table-column>
            <el-table-column label="现价" width="68" align="right">
              <template #default="{ row }">{{ row.current_price?.toFixed(2) }}</template>
            </el-table-column>
            <el-table-column label="盈亏" width="74" align="right">
              <template #default="{ row }">
                <span :class="row.unrealized_pnl >= 0 ? 'up' : 'down'">
                  {{ row.unrealized_pnl >= 0 ? '+' : '' }}{{ (row.unrealized_pnl || 0).toFixed(0) }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="风控" width="104">
              <template #default="{ row }">
                <div class="rule-cell">
                  <span class="sl" :title="`止损 ${ruleOf(row).sl ?? '默认'}`">{{ ruleOf(row).sl != null ? ruleOf(row).sl + '%' : '—' }}</span>
                  <span class="tp" :title="`止盈 ${ruleOf(row).tp != null ? ruleOf(row).tp + '%' : '默认'}`">{{ ruleOf(row).tp != null ? ruleOf(row).tp + '%' : '—' }}</span>
                  <span v-if="ruleOf(row).trail != null" class="tr" :title="`移动止盈 回撤${ruleOf(row).trail}% / 激活${ruleOf(row).trail_act ?? '0'}%`">移{{ ruleOf(row).trail }}%</span>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="116" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="openRuleDialog(row)">风控</el-button>
                <el-button link type="danger" size="small" @click="closePos(row)">平仓</el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-if="!positions.length" description="暂无持仓" :image-size="60" />
        </el-card>
      </el-col>
    </el-row>

    <!-- 个股止损止盈规则 -->
    <el-dialog v-model="ruleDialog.visible" title="设置止损止盈" width="360px">
      <div class="dlg-row">
        <span class="dlg-label">标的</span>
        <span>{{ ruleDialog.stock_name }}（{{ ruleDialog.stock_code }}）</span>
      </div>
      <div class="dlg-row">
        <span class="dlg-label">止损(%)</span>
        <el-input-number v-model="ruleDialog.sl" :min="0" :max="50" :step="0.5" :precision="2" controls-position="right" />
      </div>
      <div class="dlg-row">
        <span class="dlg-label">止盈(%)</span>
        <el-input-number v-model="ruleDialog.tp" :min="0" :max="200" :step="0.5" :precision="2" controls-position="right" />
      </div>
      <el-divider content-position="left">移动止盈</el-divider>
      <div class="dlg-row">
        <span class="dlg-label">激活涨幅(%)</span>
        <el-input-number v-model="ruleDialog.trail_act" :min="0" :max="100" :step="1" :precision="2" controls-position="right" />
      </div>
      <div class="dlg-row">
        <span class="dlg-label">回撤卖出(%)</span>
        <el-input-number v-model="ruleDialog.trail" :min="0" :max="50" :step="0.5" :precision="2" controls-position="right" />
      </div>
      <div class="dlg-tip">盈利达到“激活涨幅”后启动跟踪，价格从最高点回落“回撤卖出”比例即自动卖出锁利。</div>
      <template #footer>
        <el-button @click="ruleDialog.visible = false">取消</el-button>
        <el-button type="primary" @click="saveRule">保存</el-button>
      </template>
    </el-dialog>

    <!-- 账户默认风控 -->
    <el-dialog v-model="defaultDialog.visible" title="账户默认止损止盈" width="360px">
      <div class="dlg-row">
        <span class="dlg-label">默认止损(%)</span>
        <el-input-number v-model="defaultDialog.sl" :min="0" :max="50" :step="0.5" :precision="2" controls-position="right" />
      </div>
      <div class="dlg-row">
        <span class="dlg-label">默认止盈(%)</span>
        <el-input-number v-model="defaultDialog.tp" :min="0" :max="200" :step="0.5" :precision="2" controls-position="right" />
      </div>
      <el-divider content-position="left">默认移动止盈</el-divider>
      <div class="dlg-row">
        <span class="dlg-label">激活涨幅(%)</span>
        <el-input-number v-model="defaultDialog.trail_act" :min="0" :max="100" :step="1" :precision="2" controls-position="right" />
      </div>
      <div class="dlg-row">
        <span class="dlg-label">回撤卖出(%)</span>
        <el-input-number v-model="defaultDialog.trail" :min="0" :max="50" :step="0.5" :precision="2" controls-position="right" />
      </div>
      <div class="dlg-tip">留空表示关闭账户默认移动止盈；个股“风控”可单独覆盖。</div>
      <template #footer>
        <el-button @click="defaultDialog.visible = false">取消</el-button>
        <el-button type="primary" @click="saveDefault">保存默认</el-button>
      </template>
    </el-dialog>

    <!-- 自动交易设置 -->
    <el-dialog v-model="autoDialog.visible" title="自动交易设置" width="360px">
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="半自动：扫描出待执行买入信号后自动下单，风控闸门仍生效；卖出由止损/止盈/移动止盈处理。"
        style="margin-bottom: 14px"
      />
      <div class="dlg-row">
        <span class="dlg-label">每日自动上限</span>
        <el-input-number v-model="autoDialog.max_daily_trades" :min="0" :max="50" :step="1" controls-position="right" />
      </div>
      <div class="dlg-tip">0 = 不限制；达到上限后当日自动买入停止（手动执行不受影响）。</div>
      <div class="dlg-row" style="margin-top: 14px">
        <span class="dlg-label">最大持仓数</span>
        <el-input-number v-model="autoDialog.max_positions" :min="1" :max="20" :step="1" controls-position="right" />
      </div>
      <template #footer>
        <el-button @click="autoDialog.visible = false">取消</el-button>
        <el-button type="primary" @click="saveAuto">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import api from '@/api'

const accounts = ref([])
const accountId = ref(null)
const summary = ref(null)
const positions = ref([])
const signals = ref([])
const statusFilter = ref('pending')
const scanning = ref(false)
const loadingSignals = ref(false)
const loadingSummary = ref(false)
const autoRefresh = ref(false)
const lastScan = ref('')
let timer = null

// 自动交易 + 日终对账状态
const autoExec = ref(false)
const savingAuto = ref(false)
const autoTrading = ref(false)
const reconciling = ref(false)
const panicking = ref(false)
const dryRun = ref(true)   // 演练模式默认开：手动/自动下单只模拟不报单，接真券商初期更安全
const autoDialog = reactive({ visible: false, max_daily_trades: 0, max_positions: 5 })

// 止损/止盈/移动止盈相关状态
const exitRules = ref({})            // { stock_code: { sl, tp, trail, trail_act, enabled } }
const defaultStop = ref(null)
const defaultTake = ref(null)
const defaultTrail = ref(null)
const defaultTrailAct = ref(null)
const checking = ref(false)
const ruleDialog = reactive({ visible: false, stock_code: '', stock_name: '', sl: null, tp: null, trail: null, trail_act: null })
const defaultDialog = reactive({ visible: false, sl: null, tp: null, trail: null, trail_act: null })

const pendingCount = computed(() => signals.value.filter(s => s.status === 'pending').length)

const fmt = (v) => (v == null ? '0.00' : Number(v).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }))
const fmtTime = (t) => (t ? t.slice(11, 16) : '')
const statusTag = (s) => ({ pending: 'warning', executed: 'success', ignored: 'info', rejected: 'danger' }[s] || 'info')

async function loadAccounts() {
  try {
    const res = await api.get('/accounts/')
    accounts.value = res.results || res || []
    if (!accountId.value && accounts.value.length) {
      accountId.value = accounts.value[0].id
      onAccountChange()
    }
  } catch (e) {
    ElMessage.error('加载账户失败')
  }
}

async function loadSummary() {
  if (!accountId.value) return
  loadingSummary.value = true
  try {
    const res = await api.get(`/accounts/${accountId.value}/summary/`)
    summary.value = res
    positions.value = res.positions || []
    await loadExitRules()
  } catch (e) {
    summary.value = null
    positions.value = []
  } finally {
    loadingSummary.value = false
  }
}

async function loadExitRules() {
  if (!accountId.value) return
  try {
    const res = await api.get(`/accounts/${accountId.value}/exit_rules/`)
    defaultStop.value = res.default_stop_loss_pct
    defaultTake.value = res.default_take_profit_pct
    defaultTrail.value = res.default_trailing_stop_pct
    defaultTrailAct.value = res.default_trailing_activation_pct
    const map = {}
    for (const r of (res.rules || [])) {
      map[r.stock_code] = { sl: r.stop_loss_pct, tp: r.take_profit_pct, trail: r.trailing_stop_pct, trail_act: r.trailing_activation_pct, enabled: r.enabled }
    }
    exitRules.value = map
  } catch (e) {
    exitRules.value = {}
  }
}

function ruleOf(row) {
  const r = exitRules.value[row.stock_code]
  if (r) return { sl: r.sl, tp: r.tp, trail: r.trail, trail_act: r.trail_act }
  return { sl: defaultStop.value, tp: defaultTake.value, trail: defaultTrail.value, trail_act: defaultTrailAct.value }
}

function openRuleDialog(row) {
  const r = exitRules.value[row.stock_code] || {}
  ruleDialog.visible = true
  ruleDialog.stock_code = row.stock_code
  ruleDialog.stock_name = row.stock_name
  ruleDialog.sl = r.sl ?? null
  ruleDialog.tp = r.tp ?? null
  ruleDialog.trail = r.trail ?? null
  ruleDialog.trail_act = r.trail_act ?? null
}

async function saveRule() {
  try {
    const res = await api.post(`/accounts/${accountId.value}/set_exit_rule/`, {
      stock_code: ruleDialog.stock_code,
      stop_loss_pct: ruleDialog.sl,
      take_profit_pct: ruleDialog.tp,
      trailing_stop_pct: ruleDialog.trail,
      trailing_activation_pct: ruleDialog.trail_act,
    })
    ruleDialog.visible = false
    ElMessage.success('已保存风控规则')
    await loadExitRules()
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || '保存失败')
  }
}

function openDefaultDialog() {
  defaultDialog.visible = true
  defaultDialog.sl = defaultStop.value ?? null
  defaultDialog.tp = defaultTake.value ?? null
  defaultDialog.trail = defaultTrail.value ?? null
  defaultDialog.trail_act = defaultTrailAct.value ?? null
}

async function saveDefault() {
  try {
    await api.patch(`/accounts/${accountId.value}/`, {
      default_stop_loss_pct: defaultDialog.sl,
      default_take_profit_pct: defaultDialog.tp,
      default_trailing_stop_pct: defaultDialog.trail,
      default_trailing_activation_pct: defaultDialog.trail_act,
    })
    defaultDialog.visible = false
    ElMessage.success('已保存账户默认风控')
    await loadExitRules()
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || '保存失败')
  }
}

async function closePos(row) {
  try {
    await ElMessageBox.confirm(
      `确认对 ${row.stock_name}（${row.stock_code}）市价平仓？`, '手动平仓', { type: 'warning' }
    )
    const res = await api.post(`/accounts/${accountId.value}/close_position/`, { stock_code: row.stock_code })
    ElMessage.success(res.message || '已平仓')
    await loadSummary()
  } catch (e) {
    if (e !== 'cancel') ElMessage.error(e?.response?.data?.message || '平仓失败')
  }
}

async function checkExit() {
  checking.value = true
  try {
    const res = await api.post(`/accounts/${accountId.value}/monitor_exit/`, { dry_run: dryRun.value })
    const fired = (res.actions || []).filter(a => a.ok)
    if (res.dry_run && fired.length) {
      ElMessage.warning(`演练：将触发 ${fired.length} 笔离场（未真实卖出）：${fired.map(a => a.stock_code + a.action).join('、')}`)
    } else if (fired.length) {
      ElMessage.success(`触发 ${fired.length} 笔离场：${fired.map(a => a.stock_code + a.action).join('、')}`)
    } else {
      ElMessage.info('检查完成，无持仓触发止损/止盈')
    }
    await loadSummary()
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || '检查失败')
  } finally {
    checking.value = false
  }
}

async function panicStop() {
  if (!accountId.value) return
  try {
    await ElMessageBox.confirm(
      '⚠️ 紧急停止（kill switch）将执行：\n1. 撤销该账户全部未成交委托\n2. 市价清掉全部可用持仓\n3. 关闭自动交易\n\n此操作会真实报单（花真钱），确定执行？',
      '紧急停止',
      { type: 'warning', confirmButtonText: '确认紧急停止', cancelButtonText: '取消' }
    )
  } catch (e) {
    return  // 用户取消
  }
  panicking.value = true
  try {
    const res = await api.post(`/accounts/${accountId.value}/panic/`)
    ElMessage.success(res.message || '紧急停止执行完毕')
    await Promise.all([loadSummary(), syncAutoFromAccount()])
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || '紧急停止失败')
  } finally {
    panicking.value = false
  }
}

async function loadSignals() {
  loadingSignals.value = true
  try {
    const params = { ordering: '-timestamp' }
    if (statusFilter.value === 'pending') params.status = 'pending'
    const res = await api.get('/signals/', { params })
    signals.value = res.results || res || []
  } catch (e) {
    signals.value = []
  } finally {
    loadingSignals.value = false
  }
}

async function runScan() {
  scanning.value = true
  try {
    const res = await api.post('/signals/scan/')
    lastScan.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
    ElMessage.success(res.message || '扫描完成')
    await Promise.all([loadSignals(), loadSummary()])
  } catch (e) {
    const msg = e?.response?.data?.message || '扫描失败'
    ElMessage.error(msg)
  } finally {
    scanning.value = false
  }
}

async function executeSignal(row) {
  try {
    const { value } = await ElMessageBox.prompt(
      `对 ${row.stock_name}(${row.stock_code}) ${row.signal_type === 'buy' ? '买入' : '卖出'} ${row.price}，输入数量（100股整数倍）`,
      '确认下单',
      { inputValue: 100, inputPattern: /^[1-9]\d*$/, inputErrorMessage: '请输入正整数' }
    )
    const qty = parseInt(value, 10)
    const res = await api.post(`/signals/${row.id}/execute/`, {
      account_id: accounts.value.find(a => a.id === accountId.value)?.account_id,
      quantity: qty,
      dry_run: dryRun.value,
    })
    if (res.dry_run) {
      ElMessage.warning(`演练下单（未真实报单）：${res.data.stock_code} ${res.data.direction === 'buy' ? '买' : '卖'} ${res.data.quantity}股`)
    } else {
      ElMessage.success(`下单成功：${res.data.stock_code} ${res.data.direction === 'buy' ? '买' : '卖'} ${res.data.quantity}股`)
    }
    await Promise.all([loadSignals(), loadSummary()])
  } catch (e) {
    if (e !== 'cancel') {
      const msg = e?.response?.data?.message || '下单失败'
      ElMessage.error(msg)
    }
  }
}

async function ignoreSignal(row) {
  try {
    await api.post(`/signals/${row.id}/ignore/`)
    ElMessage.info('已忽略该信号')
    await loadSignals()
  } catch (e) {
    ElMessage.error('操作失败')
  }
}

const currentAccount = computed(() => accounts.value.find(a => a.id === accountId.value) || null)

function syncAutoFromAccount() {
  const a = currentAccount.value
  if (a) autoExec.value = !!a.auto_execute
}

async function refreshAccountInList() {
  if (!accountId.value) return
  const res = await api.get(`/accounts/${accountId.value}/`)
  const idx = accounts.value.findIndex(a => a.id === accountId.value)
  if (idx >= 0) accounts.value[idx] = res
}

async function toggleAutoExec(val) {
  if (!accountId.value) return
  savingAuto.value = true
  try {
    await api.patch(`/accounts/${accountId.value}/`, { auto_execute: val })
    ElMessage.success(val ? '已开启自动交易' : '已关闭自动交易')
    await refreshAccountInList()
  } catch (e) {
    ElMessage.error('设置失败')
    autoExec.value = !val
  } finally {
    savingAuto.value = false
  }
}

function openAutoDialog() {
  const a = currentAccount.value || {}
  autoDialog.visible = true
  autoDialog.max_daily_trades = a.max_daily_trades ?? 0
  autoDialog.max_positions = a.max_positions ?? 5
}

async function saveAuto() {
  try {
    await api.patch(`/accounts/${accountId.value}/`, {
      max_daily_trades: autoDialog.max_daily_trades,
      max_positions: autoDialog.max_positions,
    })
    autoDialog.visible = false
    ElMessage.success('已保存自动交易设置')
    await refreshAccountInList()
  } catch (e) {
    ElMessage.error('保存失败')
  }
}

async function runAutoTrade() {
  if (!accountId.value) return
  autoTrading.value = true
  try {
    const res = await api.post(`/accounts/${accountId.value}/auto_trade/`, { dry_run: dryRun.value })
    const exec = res.executed || 0
    if (res.dry_run) {
      ElMessage.warning(`演练：扫描并处理了信号，未真实报单（实际执行 ${exec} 笔）`)
    } else if (exec > 0) {
      ElMessage.success(`自动执行 ${exec} 笔买入`)
    } else {
      ElMessage.info('无待执行买入信号，或已达每日上限')
    }
    await Promise.all([loadSignals(), loadSummary()])
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || '自动执行失败')
  } finally {
    autoTrading.value = false
  }
}

async function runReconcile() {
  if (!accountId.value) return
  reconciling.value = true
  try {
    const res = await api.post(`/accounts/${accountId.value}/reconcile/`)
    const d = res.data || {}
    ElMessage.success(`日终对账完成：持仓${d.positions_upserted} 清仓${d.positions_closed} 总资产¥${fmt(d.total_assets)}`)
    await loadSummary()
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || '对账失败')
  } finally {
    reconciling.value = false
  }
}

function onAccountChange() {
  syncAutoFromAccount()
  loadSummary()
}

function toggleAuto(val) {
  if (val) {
    timer = setInterval(() => { loadSignals(); loadSummary() }, 15000)
  } else if (timer) {
    clearInterval(timer)
    timer = null
  }
}

onMounted(() => {
  loadAccounts()
  loadSignals()
})
onUnmounted(() => { if (timer) clearInterval(timer) })
</script>

<style lang="scss" scoped>
.workbench { display: flex; flex-direction: column; gap: 16px; }

.toolbar {
  display: flex; align-items: center; justify-content: space-between;
  background: #fff; border: 1px solid var(--am-line); border-radius: 14px;
  padding: 12px 16px;
  .toolbar-left { display: flex; align-items: center; gap: 12px; }
  .account-select { width: 220px; }
  .last-scan { font-size: 12px; color: var(--am-ink-2); margin-left: 4px; }
}

.stat-row .stat-card {
  border-radius: 14px; border: 1px solid var(--am-line);
  .stat-label { font-size: 13px; color: var(--am-ink-2); }
  .stat-value { font-size: 22px; font-weight: 700; color: var(--am-ink); margin-top: 6px; }
  .stat-value.accent { color: var(--am-accent); }
}

.main-row { align-items: stretch; }
.panel {
  border-radius: 14px; border: 1px solid var(--am-line); height: 100%;
  .panel-head {
    display: flex; align-items: center; justify-content: space-between;
    margin-bottom: 12px;
    .panel-title { font-size: 15px; font-weight: 600; color: var(--am-ink); }
  }
}

.stock-cell { display: flex; flex-direction: column; line-height: 1.3; }
.stock-code { font-weight: 600; color: var(--am-ink); }
.stock-name { font-size: 12px; color: var(--am-ink-2); }

.up { color: #d5443a; }
.down { color: #0f9d68; }
.done-text { color: var(--am-ink-2); }

.rule-cell { display: flex; flex-direction: column; line-height: 1.3; font-size: 12px; }
.rule-cell .sl { color: #d5443a; }
.rule-cell .tp { color: #0f9d68; }
.rule-cell .tr { color: #c47d1a; }
.panel-actions { display: flex; gap: 8px; }

.dlg-row { display: flex; align-items: center; justify-content: space-between; margin-bottom: 14px; }
.dlg-label { color: var(--am-ink-2); font-size: 13px; }
.dlg-tip { font-size: 12px; color: var(--am-ink-2); line-height: 1.5; margin-top: 4px; }
</style>
