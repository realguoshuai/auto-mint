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
        <el-switch
          v-model="autoRefresh"
          active-text="自动刷新"
          inline-prompt
          @change="toggleAuto"
        />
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
          </div>
          <el-table :data="positions" v-loading="loadingSummary" size="small" height="460">
            <el-table-column prop="stock_code" label="代码" width="90" />
            <el-table-column prop="quantity" label="数量" width="80" align="right" />
            <el-table-column label="成本价" width="80" align="right">
              <template #default="{ row }">{{ row.avg_cost?.toFixed(2) }}</template>
            </el-table-column>
            <el-table-column label="现价" width="80" align="right">
              <template #default="{ row }">{{ row.current_price?.toFixed(2) }}</template>
            </el-table-column>
            <el-table-column label="盈亏" width="90" align="right">
              <template #default="{ row }">
                <span :class="row.unrealized_pnl >= 0 ? 'up' : 'down'">
                  {{ row.unrealized_pnl >= 0 ? '+' : '' }}{{ row.unrealized_pnl?.toFixed(0) }}
                </span>
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-if="!positions.length" description="暂无持仓" :image-size="60" />
        </el-card>
      </el-col>
    </el-row>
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
  } catch (e) {
    summary.value = null
    positions.value = []
  } finally {
    loadingSummary.value = false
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
    const res = await api.post(`/signals/${row.id}/execute/`, { account_id: accounts.value.find(a => a.id === accountId.value)?.account_id, quantity: qty })
    ElMessage.success(`下单成功：${res.data.stock_code} ${res.data.direction === 'buy' ? '买' : '卖'} ${res.data.quantity}股`)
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

function onAccountChange() {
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
</style>
