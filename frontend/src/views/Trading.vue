<template>
  <div class="trading">
    <el-tabs v-model="activeTab">
      <!-- 持仓管理 -->
      <el-tab-pane label="持仓管理" name="positions">
        <el-card>
          <template #header>
            <span>当前持仓</span>
          </template>
          <el-table :data="positions" style="width: 100%">
            <el-table-column prop="code" label="股票代码" width="100" />
            <el-table-column prop="name" label="股票名称" width="120" />
            <el-table-column prop="quantity" label="持仓数量" width="100" />
            <el-table-column prop="available" label="可用数量" width="100" />
            <el-table-column prop="avg_cost" label="成本价" width="100">
              <template #default="{ row }">
                {{ row.avg_cost.toFixed(2) }}
              </template>
            </el-table-column>
            <el-table-column prop="current_price" label="现价" width="100">
              <template #default="{ row }">
                {{ row.current_price.toFixed(2) }}
              </template>
            </el-table-column>
            <el-table-column prop="market_value" label="市值" width="120">
              <template #default="{ row }">
                {{ row.market_value.toLocaleString() }}
              </template>
            </el-table-column>
            <el-table-column prop="profit" label="盈亏" width="120">
              <template #default="{ row }">
                <span :class="row.profit >= 0 ? 'positive' : 'negative'">
                  {{ row.profit >= 0 ? '+' : '' }}{{ row.profit.toLocaleString() }}
                </span>
              </template>
            </el-table-column>
            <el-table-column prop="profit_pct" label="盈亏比例" width="100">
              <template #default="{ row }">
                <span :class="row.profit_pct >= 0 ? 'positive' : 'negative'">
                  {{ row.profit_pct >= 0 ? '+' : '' }}{{ row.profit_pct.toFixed(2) }}%
                </span>
              </template>
            </el-table-column>
            <el-table-column prop="strategy" label="策略" width="120" />
            <el-table-column label="操作" width="150" fixed="right">
              <template #default="{ row }">
                <el-button type="danger" size="small" @click="sellPosition(row)">
                  卖出
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-tab-pane>

      <!-- 委托记录 -->
      <el-tab-pane label="委托记录" name="orders">
        <el-card>
          <template #header>
            <div class="card-header">
              <span>委托记录</span>
              <el-date-picker
                v-model="orderDate"
                type="date"
                placeholder="选择日期"
              />
            </div>
          </template>
          <el-table :data="orders" style="width: 100%">
            <el-table-column prop="time" label="委托时间" width="160" />
            <el-table-column prop="code" label="股票代码" width="100" />
            <el-table-column prop="name" label="股票名称" width="120" />
            <el-table-column prop="direction" label="方向" width="80">
              <template #default="{ row }">
                <el-tag :type="row.direction === 'buy' ? 'danger' : 'success'">
                  {{ row.direction === 'buy' ? '买入' : '卖出' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="order_price" label="委托价" width="100" />
            <el-table-column prop="order_qty" label="委托量" width="100" />
            <el-table-column prop="filled_qty" label="成交量" width="100" />
            <el-table-column prop="filled_price" label="成交价" width="100" />
            <el-table-column prop="status" label="状态" width="100">
              <template #default="{ row }">
                <el-tag :type="orderStatusTypes[row.status].type" size="small">
                  {{ orderStatusTypes[row.status].label }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="100" fixed="right">
              <template #default="{ row }">
                <el-button 
                  v-if="['pending', 'submitted'].includes(row.status)"
                  type="warning" 
                  size="small" 
                  @click="cancelOrder(row)"
                >
                  撤单
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-tab-pane>

      <!-- 成交记录 -->
      <el-tab-pane label="成交记录" name="trades">
        <el-card>
          <template #header>
            <div class="card-header">
              <span>成交记录</span>
              <el-date-picker
                v-model="tradeDate"
                type="date"
                placeholder="选择日期"
              />
            </div>
          </template>
          <el-table :data="trades" style="width: 100%">
            <el-table-column prop="time" label="成交时间" width="160" />
            <el-table-column prop="code" label="股票代码" width="100" />
            <el-table-column prop="name" label="股票名称" width="120" />
            <el-table-column prop="direction" label="方向" width="80">
              <template #default="{ row }">
                <el-tag :type="row.direction === 'buy' ? 'danger' : 'success'">
                  {{ row.direction === 'buy' ? '买入' : '卖出' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="price" label="成交价" width="100" />
            <el-table-column prop="quantity" label="成交量" width="100" />
            <el-table-column prop="amount" label="成交额" width="120">
              <template #default="{ row }">
                {{ row.amount.toLocaleString() }}
              </template>
            </el-table-column>
            <el-table-column prop="commission" label="手续费" width="100" />
            <el-table-column prop="strategy" label="策略" width="120" />
          </el-table>
        </el-card>
      </el-tab-pane>

      <!-- 手动交易 -->
      <el-tab-pane label="手动交易" name="manual">
        <el-card>
          <template #header>
            <span>手动下单</span>
          </template>
          <el-row :gutter="20">
            <el-col :span="12">
              <el-form :model="orderForm" label-width="80px">
                <el-form-item label="股票代码">
                  <el-input v-model="orderForm.code" placeholder="请输入股票代码" />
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
                  <span class="hint">（100股的整数倍）</span>
                </el-form-item>
                <el-form-item label="预估金额">
                  <span class="amount">{{ (orderForm.price * orderForm.quantity).toLocaleString() }} 元</span>
                </el-form-item>
                <el-form-item>
                  <el-button 
                    type="danger" 
                    @click="submitOrder('buy')"
                    :disabled="orderForm.direction !== 'buy'"
                  >
                    买入下单
                  </el-button>
                  <el-button 
                    type="success" 
                    @click="submitOrder('sell')"
                    :disabled="orderForm.direction !== 'sell'"
                  >
                    卖出下单
                  </el-button>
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
                  <li>印花税：卖出时千分之一</li>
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
import { ref, reactive } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

const activeTab = ref('positions')
const orderDate = ref(null)
const tradeDate = ref(null)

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
  direction: 'buy',
  price: 0,
  quantity: 100,
})

const positions = ref([
  { code: '000001', name: '平安银行', quantity: 2000, available: 2000, avg_cost: 12.15, current_price: 12.35, market_value: 24700, profit: 400, profit_pct: 1.65, strategy: '均线策略' },
  { code: '000858', name: '五粮液', quantity: 500, available: 500, avg_cost: 155.20, current_price: 156.80, market_value: 78400, profit: 800, profit_pct: 1.03, strategy: '动量突破' },
])

const orders = ref([
  { time: '2026-04-01 10:30:00', code: '000001', name: '平安银行', direction: 'buy', order_price: 12.35, order_qty: 1000, filled_qty: 1000, filled_price: 12.35, status: 'filled' },
  { time: '2026-04-01 10:25:00', code: '600519', name: '贵州茅台', direction: 'sell', order_price: 1680.00, order_qty: 100, filled_qty: 0, filled_price: 0, status: 'submitted' },
])

const trades = ref([
  { time: '2026-04-01 10:30:00', code: '000001', name: '平安银行', direction: 'buy', price: 12.35, quantity: 1000, amount: 12350, commission: 3.71, strategy: '均线策略' },
  { time: '2026-04-01 10:25:00', code: '600519', name: '贵州茅台', direction: 'sell', price: 1680.00, quantity: 100, amount: 168000, commission: 50.40, strategy: 'RSI均值回归' },
])

const sellPosition = (row) => {
  ElMessageBox.confirm(`确定卖出 ${row.name} ${row.quantity} 股吗？`, '提示', {
    type: 'warning',
  }).then(() => {
    ElMessage.success('卖出委托已提交')
  }).catch(() => {})
}

const cancelOrder = (row) => {
  ElMessageBox.confirm('确定撤单吗？', '提示', {
    type: 'warning',
  }).then(() => {
    row.status = 'cancelled'
    ElMessage.success('撤单成功')
  }).catch(() => {})
}

const submitOrder = (direction) => {
  if (!orderForm.code || !orderForm.price || !orderForm.quantity) {
    ElMessage.warning('请填写完整委托信息')
    return
  }
  
  ElMessageBox.confirm(
    `确认${direction === 'buy' ? '买入' : '卖出'} ${orderForm.code} ${orderForm.quantity} 股，价格 ${orderForm.price} 元？`,
    '确认下单',
    { type: 'warning' }
  ).then(() => {
    ElMessage.success('委托已提交')
  }).catch(() => {})
}
</script>

<style lang="scss" scoped>
.trading {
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
  
  .hint {
    color: #909399;
    font-size: 12px;
    margin-left: 10px;
  }
  
  .amount {
    font-size: 18px;
    font-weight: bold;
    color: var(--am-accent, #0e8f6f);
  }
  
  .order-info {
    background: #faf9f6;
    padding: 20px;
    border-radius: 10px;
    
    h4 {
      margin-bottom: 15px;
    }
    
    ul {
      padding-left: 20px;
      
      li {
        margin-bottom: 10px;
        color: #606266;
      }
    }
  }
}
</style>
