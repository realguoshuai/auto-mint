<template>
  <div class="market">
    <el-card>
      <template #header>
        <div class="card-header">
          <span>行情中心</span>
          <el-input v-model="searchText" placeholder="搜索股票代码或名称" style="width: 200px;" clearable>
            <template #prefix>
              <el-icon><Search /></el-icon>
            </template>
          </el-input>
        </div>
      </template>
      
      <el-table :data="stocks" style="width: 100%" v-loading="loading">
        <el-table-column prop="code" label="股票代码" width="120" />
        <el-table-column prop="name" label="股票名称" width="120" />
        <el-table-column prop="price" label="最新价" width="100">
          <template #default="{ row }">
            <span :class="row.change >= 0 ? 'positive' : 'negative'">
              {{ row.price.toFixed(2) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="change" label="涨跌幅" width="100">
          <template #default="{ row }">
            <span :class="row.change >= 0 ? 'positive' : 'negative'">
              {{ row.change >= 0 ? '+' : '' }}{{ row.change.toFixed(2) }}%
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="open" label="开盘" width="100" />
        <el-table-column prop="high" label="最高" width="100" />
        <el-table-column prop="low" label="最低" width="100" />
        <el-table-column prop="volume" label="成交量(手)" width="120">
          <template #default="{ row }">
            {{ (row.volume / 100).toFixed(0) }}
          </template>
        </el-table-column>
        <el-table-column prop="amount" label="成交额(万)" width="120">
          <template #default="{ row }">
            {{ (row.amount / 10000).toFixed(2) }}
          </template>
        </el-table-column>
        <el-table-column label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" size="small" @click="showDetail(row)">详情</el-button>
          </template>
        </el-table-column>
      </el-table>
      
      <div class="pagination">
        <el-pagination
          v-model:current-page="currentPage"
          v-model:page-size="pageSize"
          :page-sizes="[10, 20, 50, 100]"
          layout="total, sizes, prev, pager, next, jumper"
          :total="total"
          @size-change="handleSizeChange"
          @current-change="handleCurrentChange"
        />
      </div>
    </el-card>

    <!-- 股票详情对话框 -->
    <el-dialog v-model="detailVisible" :title="detailStock ? `${detailStock.code} - ${detailStock.name}` : ''" width="800px" top="5vh">
      <template v-if="detailStock">
        <el-row :gutter="20">
          <el-col :span="8">
            <div class="detail-price">
              <div class="price" :class="detailStock.change >= 0 ? 'positive' : 'negative'">
                {{ detailStock.price.toFixed(2) }}
              </div>
              <div class="change" :class="detailStock.change >= 0 ? 'positive' : 'negative'">
                {{ detailStock.change >= 0 ? '+' : '' }}{{ detailStock.change.toFixed(2) }}%
              </div>
            </div>
          </el-col>
          <el-col :span="16">
            <el-descriptions :column="3" border size="small">
              <el-descriptions-item label="开盘">{{ detailStock.open.toFixed(2) }}</el-descriptions-item>
              <el-descriptions-item label="最高">{{ detailStock.high.toFixed(2) }}</el-descriptions-item>
              <el-descriptions-item label="最低">{{ detailStock.low.toFixed(2) }}</el-descriptions-item>
              <el-descriptions-item label="昨收">{{ (detailStock.price / (1 + detailStock.change / 100)).toFixed(2) }}</el-descriptions-item>
              <el-descriptions-item label="成交量(手)">{{ (detailStock.volume / 100).toFixed(0) }}</el-descriptions-item>
              <el-descriptions-item label="成交额(万)">{{ (detailStock.amount / 10000).toFixed(2) }}</el-descriptions-item>
            </el-descriptions>
          </el-col>
        </el-row>
        <el-tabs style="margin-top: 20px;">
          <el-tab-pane label="分时图">
            <div class="chart-box">分时图（ECharts）</div>
          </el-tab-pane>
          <el-tab-pane label="K线图">
            <div class="chart-box">K线图（ECharts）</div>
          </el-tab-pane>
          <el-tab-pane label="技术指标">
            <div class="indicator-grid">
              <div class="indicator-item">
                <div class="indicator-label">MA5</div>
                <div class="indicator-value">{{ (detailStock.price * 0.98).toFixed(2) }}</div>
              </div>
              <div class="indicator-item">
                <div class="indicator-label">MA10</div>
                <div class="indicator-value">{{ (detailStock.price * 0.97).toFixed(2) }}</div>
              </div>
              <div class="indicator-item">
                <div class="indicator-label">MA20</div>
                <div class="indicator-value">{{ (detailStock.price * 0.95).toFixed(2) }}</div>
              </div>
              <div class="indicator-item">
                <div class="indicator-label">RSI(14)</div>
                <div class="indicator-value">{{ (45 + Math.random() * 30).toFixed(1) }}</div>
              </div>
              <div class="indicator-item">
                <div class="indicator-label">MACD</div>
                <div class="indicator-value green">{{ (Math.random() * 2 - 1).toFixed(3) }}</div>
              </div>
              <div class="indicator-item">
                <div class="indicator-label">换手率</div>
                <div class="indicator-value">{{ (Math.random() * 5).toFixed(2) }}%</div>
              </div>
            </div>
          </el-tab-pane>
        </el-tabs>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import api from '@/api'

const loading = ref(false)
const searchText = ref('')
const currentPage = ref(1)
const pageSize = ref(20)
const total = ref(0)
const stocks = ref([])

const mockStocks = [
  { code: '000001', name: '平安银行', price: 12.35, change: 2.15, open: 12.10, high: 12.50, low: 12.05, volume: 1234567, amount: 152345678 },
  { code: '000002', name: '万科A', price: 15.80, change: -1.25, open: 16.00, high: 16.20, low: 15.70, volume: 987654, amount: 156789012 },
  { code: '600519', name: '贵州茅台', price: 1680.00, change: 0.85, open: 1670.00, high: 1695.00, low: 1665.00, volume: 123456, amount: 2078901234 },
  { code: '601318', name: '中国平安', price: 45.60, change: -0.52, open: 45.80, high: 46.00, low: 45.40, volume: 2345678, amount: 1067890123 },
  { code: '000858', name: '五粮液', price: 156.80, change: 1.85, open: 155.00, high: 158.50, low: 154.50, volume: 456789, amount: 715678901 },
]

onMounted(() => {
  stocks.value = mockStocks
  total.value = mockStocks.length
})

const handleSizeChange = (val) => {
  pageSize.value = val
}

const handleCurrentChange = (val) => {
  currentPage.value = val
}

const detailVisible = ref(false)
const detailStock = ref(null)

const showDetail = (row) => {
  detailStock.value = row
  detailVisible.value = true
}
</script>

<style lang="scss" scoped>
.market {
  .card-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
  }
  
  .positive {
    color: #f56c6c;
  }
  
  .negative {
    color: #67c23a;
  }
  
  .pagination {
    margin-top: 20px;
    display: flex;
    justify-content: flex-end;
  }
  
  .detail-price {
    text-align: center;
    padding: 20px 0;
    
    .price {
      font-size: 36px;
      font-weight: bold;
    }
    
    .change {
      font-size: 18px;
      margin-top: 8px;
    }
  }
  
  .chart-box {
    height: 250px;
    background: #f5f7fa;
    display: flex;
    align-items: center;
    justify-content: center;
    color: #909399;
    border-radius: 4px;
  }
  
  .indicator-grid {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 12px;
    
    .indicator-item {
      background: #f5f7fa;
      padding: 12px;
      border-radius: 4px;
      text-align: center;
      
      .indicator-label {
        font-size: 12px;
        color: #909399;
        margin-bottom: 4px;
      }
      
      .indicator-value {
        font-size: 18px;
        font-weight: bold;
        color: #303133;
        
        &.green {
          color: #67c23a;
        }
      }
    }
  }
}
</style>
