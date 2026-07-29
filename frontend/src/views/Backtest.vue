<template>
  <div class="backtest">
    <el-card>
      <template #header>
        <div class="card-header">
          <span>回测中心</span>
          <el-button type="primary" @click="showDialog = true">
            <el-icon><Plus /></el-icon>
            新建回测
          </el-button>
        </div>
      </template>

      <el-table :data="backtests" v-loading="loading" style="width: 100%">
        <el-table-column prop="name" label="回测名称" min-width="160" />
        <el-table-column prop="strategy_name" label="策略" width="140" />
        <el-table-column label="回测区间" width="240">
          <template #default="{ row }">{{ row.start_date }} 至 {{ row.end_date }}</template>
        </el-table-column>
        <el-table-column label="初始资金" width="120">
          <template #default="{ row }">{{ Number(row.initial_capital).toLocaleString() }}</template>
        </el-table-column>
        <el-table-column label="总收益" width="110">
          <template #default="{ row }">
            <span :class="Number(row.total_return) >= 0 ? 'positive' : 'negative'">
              {{ Number(row.total_return) >= 0 ? '+' : '' }}{{ Number(row.total_return).toFixed(2) }}%
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="sharpe_ratio" label="夏普比率" width="100" />
        <el-table-column label="最大回撤" width="100">
          <template #default="{ row }">
            <span class="negative">{{ Number(row.max_drawdown).toFixed(2) }}%</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="statusTypes[row.status]?.type || 'info'">{{ statusTypes[row.status]?.label || row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="160" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" size="small" @click="viewResult(row)">查看</el-button>
            <el-button
              v-if="row.status === 'completed'"
              type="success" size="small" :loading="row._running"
              @click="runBacktest(row)"
            >重跑</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!loading && !backtests.length" description="暂无回测记录，点击右上角新建" />
    </el-card>

    <!-- 回测结果对话框 -->
    <el-dialog v-model="showResult" title="回测结果" width="92%" top="5vh">
      <div class="backtest-result" v-if="selectedBacktest">
        <el-row :gutter="20">
          <el-col :span="6">
            <el-statistic title="总收益率" :value="Number(selectedBacktest.total_return)" :precision="2" suffix="%" />
          </el-col>
          <el-col :span="6">
            <el-statistic title="年化收益率" :value="Number(selectedBacktest.annual_return || 0)" :precision="2" suffix="%" />
          </el-col>
          <el-col :span="6">
            <el-statistic title="夏普比率" :value="Number(selectedBacktest.sharpe_ratio || 0)" :precision="2" />
          </el-col>
          <el-col :span="6">
            <el-statistic title="最大回撤" :value="Number(selectedBacktest.max_drawdown)" :precision="2" suffix="%" />
          </el-col>
        </el-row>

        <el-row :gutter="20" style="margin-top: 20px;">
          <el-col :span="24">
            <el-card>
              <template #header>资金曲线</template>
              <div ref="equityChart" class="equity-chart"></div>
            </el-card>
          </el-col>
        </el-row>

        <el-row :gutter="20" style="margin-top: 20px;">
          <el-col :span="12">
            <el-card>
              <template #header>交易统计</template>
              <el-descriptions :column="2" border>
                <el-descriptions-item label="总交易次数">{{ selectedBacktest.total_trades || 0 }}</el-descriptions-item>
                <el-descriptions-item label="胜率">{{ Number(selectedBacktest.win_rate || 0).toFixed(2) }}%</el-descriptions-item>
                <el-descriptions-item label="盈亏比">{{ Number(selectedBacktest.profit_loss_ratio || 0).toFixed(2) }}</el-descriptions-item>
                <el-descriptions-item label="最终资产">¥{{ Number(selectedBacktest.final_capital || 0).toLocaleString() }}</el-descriptions-item>
              </el-descriptions>
            </el-card>
          </el-col>
          <el-col :span="12">
            <el-card>
              <template #header>最近交易</template>
              <el-table :data="recentTrades" style="width: 100%" max-height="220">
                <el-table-column label="时间" width="160">
                  <template #default="{ row }">{{ fmtTime(row.timestamp) }}</template>
                </el-table-column>
                <el-table-column prop="stock_code" label="股票" width="100" />
                <el-table-column label="方向" width="80">
                  <template #default="{ row }">
                    <el-tag :type="row.direction === 'buy' ? 'danger' : 'success'" size="small">
                      {{ row.direction === 'buy' ? '买' : '卖' }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="价格" width="100">
                  <template #default="{ row }">{{ Number(row.price).toFixed(2) }}</template>
                </el-table-column>
                <el-table-column label="盈亏">
                  <template #default="{ row }">
                    <span :class="Number(row.profit_loss || 0) >= 0 ? 'positive' : 'negative'">
                      {{ Number(row.profit_loss || 0) >= 0 ? '+' : '' }}{{ Number(row.profit_loss || 0).toFixed(2) }}
                    </span>
                  </template>
                </el-table-column>
              </el-table>
            </el-card>
          </el-col>
        </el-row>
      </div>
    </el-dialog>

    <!-- 新建回测对话框 -->
    <el-dialog v-model="showDialog" title="新建回测" width="520px">
      <el-form :model="form" label-width="100px">
        <el-form-item label="回测名称">
          <el-input v-model="form.name" placeholder="如：均线策略-2026H1" />
        </el-form-item>
        <el-form-item label="选择策略">
          <el-select v-model="form.strategy_id" placeholder="请选择策略" style="width: 100%;">
            <el-option v-for="s in availableStrategies" :key="s.id" :label="s.name" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="回测区间">
          <el-date-picker
            v-model="form.dateRange"
            type="daterange"
            range-separator="至"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            style="width: 100%;"
          />
        </el-form-item>
        <el-form-item label="初始资金">
          <el-input-number v-model="form.initial_capital" :min="10000" :step="10000" />
        </el-form-item>
        <el-form-item label="手续费率">
          <el-input-number v-model="form.commission_rate" :min="0" :max="0.01" :step="0.0001" :precision="4" />
        </el-form-item>
        <el-form-item label="滑点率">
          <el-input-number v-model="form.slippage_rate" :min="0" :max="0.01" :step="0.001" :precision="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showDialog = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="createBacktest">开始回测</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, nextTick } from 'vue'
import { ElMessage } from 'element-plus'
import * as echarts from 'echarts'
import dayjs from 'dayjs'
import api from '@/api'

const statusTypes = {
  pending: { label: '等待中', type: 'info' },
  running: { label: '运行中', type: 'warning' },
  completed: { label: '已完成', type: 'success' },
  failed: { label: '失败', type: 'danger' },
}

const loading = ref(false)
const showDialog = ref(false)
const submitting = ref(false)
const showResult = ref(false)
const selectedBacktest = ref(null)
const equityChart = ref(null)

const backtests = ref([])
const recentTrades = ref([])
const availableStrategies = ref([])

const form = reactive({
  name: '',
  strategy_id: null,
  dateRange: [],
  initial_capital: 100000,
  commission_rate: 0.0003,
  slippage_rate: 0.001,
})

const fmtTime = (t) => (t ? String(t).slice(0, 19).replace('T', ' ') : '—')

async function loadBacktests() {
  loading.value = true
  try {
    const res = await api.get('/backtests/')
    backtests.value = res.results || res || []
  } catch (e) {
    ElMessage.error('加载回测列表失败')
  } finally {
    loading.value = false
  }
}

async function loadStrategies() {
  try {
    const res = await api.get('/strategies/')
    availableStrategies.value = res.results || res || []
  } catch (e) {
    availableStrategies.value = []
  }
}

async function viewResult(row) {
  try {
    const detail = await api.get(`/backtests/${row.id}/`)
    selectedBacktest.value = detail
    showResult.value = true

    const tRes = await api.get(`/backtests/${row.id}/trades/`)
    recentTrades.value = tRes.results || tRes || []

    const eRes = await api.get(`/backtests/${row.id}/equity/`)
    const equity = eRes.results || eRes || []
    nextTick(() => drawEquity(equity))
  } catch (e) {
    ElMessage.error('加载回测详情失败')
  }
}

function drawEquity(equity) {
  if (!equityChart.value) return
  const chart = echarts.init(equityChart.value)
  const x = equity.map(e => (e.timestamp ? String(e.timestamp).slice(0, 16) : ''))
  const y = equity.map(e => Number(e.equity || 0))
  chart.setOption({
    tooltip: { trigger: 'axis' },
    grid: { left: 70, right: 30, top: 30, bottom: 40 },
    xAxis: { type: 'category', data: x, axisLabel: { rotate: 30 } },
    yAxis: { type: 'value', name: '净值(元)', scale: true },
    series: [{ name: '资金曲线', type: 'line', data: y, smooth: true, itemStyle: { color: '#0e8f6f' }, areaStyle: { opacity: 0.08 } }],
  })
}

async function runBacktest(row) {
  row._running = true
  try {
    await api.post(`/backtests/${row.id}/run/`)
    ElMessage.success('已重新运行回测')
    await loadBacktests()
    await viewResult(row)
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || '重跑失败')
  } finally {
    row._running = false
  }
}

async function createBacktest() {
  if (!form.name || !form.strategy_id || !form.dateRange || form.dateRange.length !== 2) {
    ElMessage.warning('请填写回测名称、策略和区间')
    return
  }
  submitting.value = true
  try {
    await api.post('/backtests/', {
      name: form.name,
      strategy: form.strategy_id,
      start_date: dayjs(form.dateRange[0]).format('YYYY-MM-DD'),
      end_date: dayjs(form.dateRange[1]).format('YYYY-MM-DD'),
      initial_capital: form.initial_capital,
      commission_rate: form.commission_rate,
      slippage_rate: form.slippage_rate,
    })
    ElMessage.success('回测已创建并运行')
    showDialog.value = false
    form.name = ''
    form.strategy_id = null
    form.dateRange = []
    await loadBacktests()
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || JSON.stringify(e?.response?.data) || '创建失败')
  } finally {
    submitting.value = false
  }
}

onMounted(() => {
  loadBacktests()
  loadStrategies()
})
</script>

<style lang="scss" scoped>
.backtest {
  .card-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
  }

  .positive { color: var(--am-up, #d5443a); }
  .negative { color: var(--am-down, #0f9d68); }

  .equity-chart { height: 340px; }

  .backtest-result {
    .el-statistic { text-align: center; }
  }
}
</style>
