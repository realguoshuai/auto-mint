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
      
      <el-table :data="backtests" style="width: 100%">
        <el-table-column prop="name" label="回测名称" width="200" />
        <el-table-column prop="strategy_name" label="策略" width="150" />
        <el-table-column prop="date_range" label="回测区间" width="250" />
        <el-table-column prop="initial_capital" label="初始资金" width="120">
          <template #default="{ row }">
            {{ row.initial_capital.toLocaleString() }}
          </template>
        </el-table-column>
        <el-table-column prop="total_return" label="总收益" width="120">
          <template #default="{ row }">
            <span :class="row.total_return >= 0 ? 'positive' : 'negative'">
              {{ row.total_return >= 0 ? '+' : '' }}{{ row.total_return.toFixed(2) }}%
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="sharpe_ratio" label="夏普比率" width="100" />
        <el-table-column prop="max_drawdown" label="最大回撤" width="100">
          <template #default="{ row }">
            <span class="negative">{{ row.max_drawdown.toFixed(2) }}%</span>
          </template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="statusTypes[row.status].type">
              {{ statusTypes[row.status].label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" size="small" @click="viewResult(row)">
              查看
            </el-button>
            <el-button 
              v-if="row.status === 'completed'" 
              type="success" 
              size="small" 
              @click="runBacktest(row)"
            >
              重跑
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <!-- 回测结果对话框 -->
    <el-dialog v-model="showResult" title="回测结果" width="90%" top="5vh">
      <div class="backtest-result" v-if="selectedBacktest">
        <el-row :gutter="20">
          <el-col :span="6">
            <el-statistic title="总收益率" :value="selectedBacktest.total_return" suffix="%" />
          </el-col>
          <el-col :span="6">
            <el-statistic title="年化收益率" :value="selectedBacktest.annual_return" suffix="%" />
          </el-col>
          <el-col :span="6">
            <el-statistic title="夏普比率" :value="selectedBacktest.sharpe_ratio" :precision="2" />
          </el-col>
          <el-col :span="6">
            <el-statistic title="最大回撤" :value="selectedBacktest.max_drawdown" suffix="%" />
          </el-col>
        </el-row>
        
        <el-row :gutter="20" style="margin-top: 20px;">
          <el-col :span="24">
            <div class="chart-placeholder" style="height: 300px; background: #f5f7fa; display: flex; align-items: center; justify-content: center; border-radius: 4px;">
              资金曲线图表（ECharts）
            </div>
          </el-col>
        </el-row>
        
        <el-row :gutter="20" style="margin-top: 20px;">
          <el-col :span="12">
            <el-card>
              <template #header>交易统计</template>
              <el-descriptions :column="2" border>
                <el-descriptions-item label="总交易次数">{{ selectedBacktest.total_trades }}</el-descriptions-item>
                <el-descriptions-item label="胜率">{{ selectedBacktest.win_rate.toFixed(2) }}%</el-descriptions-item>
                <el-descriptions-item label="盈亏比">{{ selectedBacktest.profit_loss_ratio.toFixed(2) }}</el-descriptions-item>
                <el-descriptions-item label="平均持仓天数">2.5</el-descriptions-item>
              </el-descriptions>
            </el-card>
          </el-col>
          <el-col :span="12">
            <el-card>
              <template #header>最近交易</template>
              <el-table :data="recentTrades" style="width: 100%" max-height="200">
                <el-table-column prop="time" label="时间" width="160" />
                <el-table-column prop="stock" label="股票" width="100" />
                <el-table-column prop="direction" label="方向" width="80">
                  <template #default="{ row }">
                    <el-tag :type="row.direction === 'buy' ? 'danger' : 'success'" size="small">
                      {{ row.direction === 'buy' ? '买' : '卖' }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="price" label="价格" />
                <el-table-column prop="pnl" label="盈亏">
                  <template #default="{ row }">
                    <span :class="row.pnl >= 0 ? 'positive' : 'negative'">
                      {{ row.pnl >= 0 ? '+' : '' }}{{ row.pnl.toFixed(2) }}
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
    <el-dialog v-model="showDialog" title="新建回测" width="500px">
      <el-form :model="form" label-width="100px">
        <el-form-item label="回测名称">
          <el-input v-model="form.name" placeholder="请输入回测名称" />
        </el-form-item>
        <el-form-item label="选择策略">
          <el-select v-model="form.strategy_id" placeholder="请选择策略" style="width: 100%;">
            <el-option 
              v-for="s in availableStrategies" 
              :key="s.id" 
              :label="s.name" 
              :value="s.id" 
            />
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
        <el-button type="primary" @click="createBacktest">开始回测</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive } from 'vue'
import { ElMessage } from 'element-plus'

const statusTypes = {
  pending: { label: '等待中', type: 'info' },
  running: { label: '运行中', type: 'warning' },
  completed: { label: '已完成', type: 'success' },
  failed: { label: '失败', type: 'danger' },
}

const showDialog = ref(false)
const showResult = ref(false)
const selectedBacktest = ref(null)

const form = reactive({
  name: '',
  strategy_id: null,
  dateRange: [],
  initial_capital: 100000,
  commission_rate: 0.0003,
  slippage_rate: 0.001,
})

const availableStrategies = [
  { id: 1, name: '均线策略' },
  { id: 2, name: 'RSI均值回归' },
  { id: 3, name: '动量突破' },
]

const backtests = ref([
  { 
    id: 1, 
    name: '均线策略回测1', 
    strategy_name: '均线策略', 
    date_range: '2026-01-01 至 2026-03-31',
    initial_capital: 100000,
    total_return: 15.32,
    annual_return: 61.28,
    sharpe_ratio: 1.85,
    max_drawdown: -8.52,
    total_trades: 45,
    win_rate: 62.22,
    profit_loss_ratio: 1.85,
    status: 'completed',
  },
  { 
    id: 2, 
    name: 'RSI策略回测1', 
    strategy_name: 'RSI均值回归', 
    date_range: '2026-01-01 至 2026-03-31',
    initial_capital: 100000,
    total_return: 8.65,
    annual_return: 34.60,
    sharpe_ratio: 1.23,
    max_drawdown: -12.35,
    total_trades: 78,
    win_rate: 58.97,
    profit_loss_ratio: 1.45,
    status: 'completed',
  },
])

const recentTrades = ref([
  { time: '2026-03-31 14:55:00', stock: '000001', direction: 'sell', price: 12.45, pnl: 2.35 },
  { time: '2026-03-31 10:30:00', stock: '000001', direction: 'buy', price: 12.15, pnl: 0 },
  { time: '2026-03-30 14:50:00', stock: '600519', direction: 'sell', price: 1685.00, pnl: 5.50 },
])

const viewResult = (row) => {
  selectedBacktest.value = row
  showResult.value = true
}

const runBacktest = (row) => {
  row.status = 'running'
  ElMessage.info('回测任务已提交')
}

const createBacktest = () => {
  if (!form.name || !form.strategy_id || !form.dateRange) {
    ElMessage.warning('请填写必填项')
    return
  }
  
  const strategy = availableStrategies.find(s => s.id === form.strategy_id)
  backtests.value.push({
    id: Date.now(),
    name: form.name,
    strategy_name: strategy.name,
    date_range: `${form.dateRange[0]} 至 ${form.dateRange[1]}`,
    initial_capital: form.initial_capital,
    total_return: 0,
    annual_return: 0,
    sharpe_ratio: 0,
    max_drawdown: 0,
    total_trades: 0,
    win_rate: 0,
    profit_loss_ratio: 0,
    status: 'pending',
  })
  
  showDialog.value = false
  ElMessage.success('回测任务已创建')
}
</script>

<style lang="scss" scoped>
.backtest {
  .card-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
  }
  
  .positive {
    color: var(--am-up, #d5443a);
  }
  
  .negative {
    color: var(--am-down, #0f9d68);
  }
  
  .backtest-result {
    .el-statistic {
      text-align: center;
    }
  }
}
</style>
