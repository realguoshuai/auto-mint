<template>
  <div class="trading">
    <div class="toolbar">
      <el-select
        v-model="accountId"
        placeholder="选择账户"
        class="account-select"
        :disabled="!accounts.length"
        @change="onAccountChange"
      >
        <el-option
          v-for="a in accounts"
          :key="a.id"
          :label="`${a.name}（${a.broker_display}）`"
          :value="a.id"
        />
      </el-select>
      <el-button :loading="loading" @click="loadAll">
        <el-icon><Refresh /></el-icon> 刷新
      </el-button>
      <el-button type="danger" :loading="panicking" @click="panicStop">
        <el-icon><SwitchButton /></el-icon> 紧急停止
      </el-button>
    </div>

    <el-tabs v-model="activeTab">
      <!-- 持仓管理 -->
      <el-tab-pane label="持仓管理" name="positions">
        <el-card>
          <template #header><span>当前持仓</span></template>
          <el-table :data="positions" v-loading="loadingPositions" style="width: 100%">
            <el-table-column prop="stock_code" label="股票代码" width="100" />
            <el-table-column prop="stock_name" label="股票名称" width="120" />
            <el-table-column prop="quantity" label="持仓数量" width="100" />
            <el-table-column prop="available_quantity" label="可用数量" width="100" />
            <el-table-column label="成本价" width="100">
              <template #default="{ row }">{{ Number(row.avg_cost).toFixed(2) }}</template>
            </el-table-column>
            <el-table-column label="现价" width="100">
              <template #default="{ row }">{{ Number(row.current_price).toFixed(2) }}</template>
            </el-table-column>
            <el-table-column label="市值" width="120">
              <template #default="{ row }">{{ Number(row.market_value).toLocaleString() }}</template>
            </el-table-column>
            <el-table-column label="浮动盈亏" width="120">
              <template #default="{ row }">
                <span :class="Number(row.unrealized_pnl) >= 0 ? 'positive' : 'negative'">
                  {{ Number(row.unrealized_pnl) >= 0 ? '+' : '' }}{{ Number(row.unrealized_pnl).toLocaleString() }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="盈亏比例" width="100">
              <template #default="{ row }">
                <span :class="Number(row.unrealized_pnl_pct) >= 0 ? 'positive' : 'negative'">
                  {{ Number(row.unrealized_pnl_pct) >= 0 ? '+' : '' }}{{ Number(row.unrealized_pnl_pct).toFixed(2) }}%
                </span>
              </template>
            </el-table-column>
            <el-table-column prop="strategy_name" label="策略" width="120" />
            <el-table-column label="操作" width="120" fixed="right">
              <template #default="{ row }">
                <el-button type="danger" size="small" @click="closePosition(row)">卖出</el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-if="!loadingPositions && !positions.length" description="暂无持仓" />
        </el-card>
      </el-tab-pane>

      <!-- 委托记录 -->
      <el-tab-pane label="委托记录" name="orders">
        <el-card>
          <template #header><span>委托记录</span></template>
          <el-table :data="orders" v-loading="loadingOrders" style="width: 100%">
            <el-table-column label="委托时间" width="170">
              <template #default="{ row }">{{ fmtTime(row.created_at) }}</template>
            </el-table-column>
            <el-table-column prop="stock_code" label="股票代码" width="100" />
            <el-table-column prop="stock_name" label="股票名称" width="120" />
            <el-table-column label="方向" width="80">
              <template #default="{ row }">
                <el-tag :type="row.direction === 'buy' ? 'danger' : 'success'" size="small">
                  {{ row.direction === 'buy' ? '买入' : '卖出' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="委托价" width="100">
              <template #default="{ row }">{{ Number(row.price).toFixed(2) }}</template>
            </el-table-column>
            <el-table-column prop="quantity" label="委托量" width="100" />
            <el-table-column prop="filled_quantity" label="成交量" width="100" />
            <el-table-column label="成交价" width="100">
              <template #default="{ row }">{{ row.filled_price ? Number(row.filled_price).toFixed(2) : '—' }}</template>
            </el-table-column>
            <el-table-column label="状态" width="100">
              <template #default="{ row }">
                <el-tag :type="orderStatusTypes[row.status]?.type || 'info'" size="small">
                  {{ orderStatusTypes[row.status]?.label || row.status }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="100" fixed="right">
              <template #default="{ row }">
                <el-button
                  v-if="['pending', 'submitted', 'partial_filled'].includes(row.status)"
                  type="warning" size="small" @click="cancelOrder(row)"
                >撤单</el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-if="!loadingOrders && !orders.length" description="暂无委托" />
        </el-card>
      </el-tab-pane>

      <!-- 成交记录 -->
      <el-tab-pane label="成交记录" name="trades">
        <el-card>
          <template #header><span>成交记录</span></template>
          <el-table :data="trades" v-loading="loadingTrades" style="width: 100%">
            <el-table-column label="成交时间" width="170">
              <template #default="{ row }">{{ fmtTime(row.timestamp) }}</template>
            </el-table-column>
            <el-table-column prop="stock_code" label="股票代码" width="100" />
            <el-table-column prop="stock_name" label="股票名称" width="120" />
            <el-table-column label="方向" width="80">
              <template #default="{ row }">
                <el-tag :type="row.direction === 'buy' ? 'danger' : 'success'" size="small">
                  {{ row.direction === 'buy' ? '买入' : '卖出' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="成交价" width="100">
              <template #default="{ row }">{{ Number(row.price).toFixed(2) }}</template>
            </el-table-column>
            <el-table-column prop="quantity" label="成交量" width="100" />
            <el-table-column label="成交额" width="120">
              <template #default="{ row }">{{ Number(row.amount).toLocaleString() }}</template>
            </el-table-column>
            <el-table-column label="手续费" width="100">
              <template #default="{ row }">{{ Number(row.commission).toFixed(2) }}</template>
            </el-table-column>
            <el-table-column label="印花税" width="100">
              <template #default="{ row }">{{ Number(row.stamp_duty || 0).toFixed(2) }}</template>
            </el-table-column>
            <el-table-column prop="strategy_name" label="策略" width="120" />
          </el-table>
          <el-empty v-if="!loadingTrades && !trades.length" description="暂无成交" />
        </el-card>
      </el-tab-pane>

      <!-- 每日盈亏 -->
      <el-tab-pane label="每日盈亏" name="pnl">
        <el-card>
          <template #header><span>每日盈亏曲线</span></template>
          <div ref="pnlChart" class="pnl-chart"></div>
          <el-empty v-if="!loadingPnl && !pnlList.length" description="暂无日终对账数据" />
        </el-card>
      </el-tab-pane>

      <!-- 手动交易 -->
      <el-tab-pane label="手动交易" name="manual">
        <el-card>
          <template #header><span>手动下单</span></template>
          <el-row :gutter="20">
            <el-col :span="12">
              <el-form :model="orderForm" label-width="80px">
                <el-form-item label="股票代码">
                  <el-input v-model="orderForm.code" placeholder="如 000001" @blur="resolveStock" />
                </el-form-item>
                <el-form-item label="股票名称">
                  <span>{{ orderForm.name || '--' }}</span>
                </el-form-item>
                <el-form-item label="委托方向">
                  <el-radio-group v-model="orderForm.direction">
                    <el-radio-button value="buy">买入</el-radio-button>
                    <el-radio-button value="sell">卖出</el-radio-button>
                  </el-radio-group>
                </el-form-item>
                <el-form-item label="委托价格">
                  <el-input-number v-model="orderForm.price" :min="0.01" :step="0.01" :precision="2" />
                </el-form-item>
                <el-form-item label="委托数量">
                  <el-input-number v-model="orderForm.quantity" :min="100" :step="100" />
                  <span class="hint">（100股整数倍）</span>
                </el-form-item>
                <el-form-item label="演练模式">
                  <el-switch
                    v-model="dryRun"
                    active-text="演练"
                    inactive-text="实盘"
                    inline-prompt
                    :title="dryRun ? '演练：只模拟不报单' : '实盘：将真正报单（花真钱）'"
                  />
                  <span class="hint">{{ dryRun ? '只模拟，不真正下单' : '将真正向券商报单' }}</span>
                </el-form-item>
                <el-form-item label="预估金额">
                  <span class="amount">¥{{ (orderForm.price * orderForm.quantity).toLocaleString() }}</span>
                </el-form-item>
                <el-form-item>
                  <el-button type="danger" @click="submitOrder('buy')" :disabled="orderForm.direction !== 'buy'">买入下单</el-button>
                  <el-button type="success" @click="submitOrder('sell')" :disabled="orderForm.direction !== 'sell'">卖出下单</el-button>
                </el-form-item>
              </el-form>
            </el-col>
            <el-col :span="12">
              <div class="order-info">
                <h4>交易说明</h4>
                <ul>
                  <li>A股交易时间：09:30-11:30，13:00-15:00</li>
                  <li>最小交易单位：100股（1手）</li>
                  <li>价格最小变动：0.01元</li>
                  <li>手续费：约万分之三</li>
                  <li>印花税：卖出时千分之零点五</li>
                </ul>
              </div>
            </el-col>
          </el-row>
        </el-card>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, watch, nextTick } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import * as echarts from 'echarts'
import api from '@/api'

const accounts = ref([])
const accountId = ref(null)
const activeTab = ref('positions')
const pnlChart = ref(null)

const positions = ref([])
const orders = ref([])
const trades = ref([])
const pnlList = ref([])

const loading = ref(false)
const loadingPositions = ref(false)
const loadingOrders = ref(false)
const loadingTrades = ref(false)
const loadingPnl = ref(false)
const panicking = ref(false)

const orderStatusTypes = {
  pending: { label: '待报', type: 'info' },
  submitted: { label: '已报', type: 'warning' },
  partial_filled: { label: '部分成交', type: 'warning' },
  filled: { label: '全部成交', type: 'success' },
  cancelled: { label: '已撤单', type: 'info' },
  rejected: { label: '已拒绝', type: 'danger' },
}

const orderForm = reactive({
  code: '',
  name: '',
  stockId: null,
  direction: 'buy',
  price: 0,
  quantity: 100,
})
const dryRun = ref(true)   // 手动下单演练模式默认开

const fmtTime = (t) => (t ? String(t).slice(0, 19).replace('T', ' ') : '—')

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

function onAccountChange() {
  loadAll()
}

function loadAll() {
  if (!accountId.value) return
  loading.value = true
  Promise.all([loadPositions(), loadOrders(), loadTrades(), loadDailyPnl()])
    .finally(() => { loading.value = false })
}

async function loadPositions() {
  if (!accountId.value) return
  loadingPositions.value = true
  try {
    const res = await api.get('/positions/', { params: { account: accountId.value, ordering: '-market_value' } })
    positions.value = res.results || res || []
  } catch (e) {
    positions.value = []
  } finally {
    loadingPositions.value = false
  }
}

async function loadOrders() {
  if (!accountId.value) return
  loadingOrders.value = true
  try {
    const res = await api.get('/orders/', { params: { account: accountId.value, ordering: '-created_at' } })
    orders.value = res.results || res || []
  } catch (e) {
    orders.value = []
  } finally {
    loadingOrders.value = false
  }
}

async function loadTrades() {
  if (!accountId.value) return
  loadingTrades.value = true
  try {
    const res = await api.get('/trades/', { params: { account: accountId.value, ordering: '-timestamp' } })
    trades.value = res.results || res || []
  } catch (e) {
    trades.value = []
  } finally {
    loadingTrades.value = false
  }
}

async function loadDailyPnl() {
  if (!accountId.value) return
  loadingPnl.value = true
  try {
    const res = await api.get('/daily-pnl/', { params: { account: accountId.value, ordering: 'date' } })
    pnlList.value = res.results || res || []
  } catch (e) {
    pnlList.value = []
  } finally {
    loadingPnl.value = false
    if (activeTab.value === 'pnl') nextTick(drawPnl)
  }
}

function drawPnl() {
  if (!pnlChart.value) return
  const chart = echarts.init(pnlChart.value)
  const dates = pnlList.value.map(p => p.date)
  const pnl = pnlList.value.map(p => Number(p.daily_pnl || 0))
  const assets = pnlList.value.map(p => Number(p.total_assets || 0))
  chart.setOption({
    tooltip: { trigger: 'axis' },
    legend: { data: ['当日盈亏', '总资产'] },
    grid: { left: 70, right: 70, top: 40, bottom: 30 },
    xAxis: { type: 'category', data: dates },
    yAxis: [
      { type: 'value', name: '盈亏(元)' },
      { type: 'value', name: '总资产(元)' },
    ],
    series: [
      { name: '当日盈亏', type: 'bar', data: pnl, itemStyle: { color: '#c47d1a' } },
      { name: '总资产', type: 'line', yAxisIndex: 1, data: assets, smooth: true, itemStyle: { color: '#0e8f6f' } },
    ],
  })
}

async function closePosition(row) {
  try {
    await ElMessageBox.confirm(`确定平仓 ${row.stock_name}（${row.stock_code}）？`, '提示', { type: 'warning' })
    await api.post(`/accounts/${accountId.value}/close_position/`, { stock_code: row.stock_code })
    ElMessage.success('平仓委托已提交')
    await loadPositions()
  } catch (e) {
    if (e !== 'cancel') ElMessage.error(e?.response?.data?.message || '平仓失败')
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
    await loadAll()
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || '紧急停止失败')
  } finally {
    panicking.value = false
  }
}

async function cancelOrder(row) {
  try {
    await ElMessageBox.confirm('确定撤单吗？', '提示', { type: 'warning' })
    await api.post(`/orders/${row.id}/cancel/`)
    ElMessage.success('撤单成功')
    await loadOrders()
  } catch (e) {
    if (e !== 'cancel') ElMessage.error(e?.response?.data?.message || '撤单失败')
  }
}

async function resolveStock() {
  if (!orderForm.code) { orderForm.name = ''; orderForm.stockId = null; return }
  try {
    const res = await api.get('/stocks/', { params: { code: orderForm.code } })
    const list = res.results || res || []
    if (list.length) {
      orderForm.stockId = list[0].id
      orderForm.name = list[0].name
    } else {
      orderForm.stockId = null
      orderForm.name = '未找到该股票'
    }
  } catch (e) {
    orderForm.stockId = null
  }
}

async function submitOrder(direction) {
  if (!accountId.value) { ElMessage.warning('请先选择账户'); return }
  if (!orderForm.code || !orderForm.stockId || !orderForm.price || !orderForm.quantity) {
    ElMessage.warning('请填写完整的委托信息（需先在券商中录入该股票）')
    return
  }
  try {
    await ElMessageBox.confirm(
      `确认${direction === 'buy' ? '买入' : '卖出'} ${orderForm.code} ${orderForm.quantity} 股，价格 ${orderForm.price} 元？`,
      '确认下单', { type: 'warning' }
    )
    await api.post('/orders/', {
      account: accountId.value,
      stock: orderForm.stockId,
      direction,
      price: orderForm.price,
      quantity: orderForm.quantity,
      order_type: 'limit',
      dry_run: dryRun.value,
    })
    if (dryRun.value) {
      ElMessage.warning('演练下单成功（未真实报单）')
    } else {
      ElMessage.success('委托已提交')
    }
    orderForm.code = ''
    orderForm.name = ''
    orderForm.stockId = null
    orderForm.price = 0
    orderForm.quantity = 100
    await loadOrders()
  } catch (e) {
    if (e !== 'cancel') ElMessage.error(e?.response?.data?.message || '下单失败')
  }
}

watch(activeTab, (t) => { if (t === 'pnl') nextTick(drawPnl) })

onMounted(loadAccounts)
</script>

<style lang="scss" scoped>
.trading {
  .toolbar {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 16px;
    .account-select { width: 240px; }
  }

  .positive { color: var(--am-up, #d5443a); }
  .negative { color: var(--am-down, #0f9d68); }

  .hint { color: #909399; font-size: 12px; margin-left: 10px; }
  .amount { font-size: 18px; font-weight: bold; color: var(--am-accent, #0e8f6f); }

  .pnl-chart { height: 360px; }

  .order-info {
    background: #faf9f6;
    padding: 20px;
    border-radius: 10px;
    h4 { margin-bottom: 15px; }
    ul { padding-left: 20px; li { margin-bottom: 10px; color: #606266; } }
  }
}
</style>
