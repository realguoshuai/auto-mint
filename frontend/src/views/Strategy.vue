<template>
  <div class="strategy">
    <el-card>
      <template #header>
        <div class="card-header">
          <span>策略管理</span>
          <el-button type="primary" @click="showDialog = true">
            <el-icon><Plus /></el-icon>
            新建策略
          </el-button>
        </div>
      </template>
      
      <el-table :data="strategies" style="width: 100%">
        <el-table-column prop="name" label="策略名称" width="180" />
        <el-table-column prop="type" label="策略类型" width="150">
          <template #default="{ row }">
            {{ strategyTypes[row.type] }}
          </template>
        </el-table-column>
        <el-table-column prop="description" label="描述" show-overflow-tooltip />
        <el-table-column prop="status" label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="statusTypes[row.status].type">
              {{ statusTypes[row.status].label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" label="创建时间" width="180" />
        <el-table-column label="操作" width="200" fixed="right">
          <template #default="{ row }">
            <el-button 
              v-if="row.status === 'stopped'" 
              type="success" 
              size="small" 
              @click="startStrategy(row)"
            >
              启动
            </el-button>
            <el-button 
              v-if="row.status === 'running'" 
              type="warning" 
              size="small" 
              @click="stopStrategy(row)"
            >
              停止
            </el-button>
            <el-button type="primary" size="small" @click="editStrategy(row)">
              编辑
            </el-button>
            <el-button type="danger" size="small" @click="deleteStrategy(row)">
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <!-- 新建/编辑策略对话框 -->
    <el-dialog 
      v-model="showDialog" 
      :title="editingStrategy ? '编辑策略' : '新建策略'" 
      width="600px"
    >
      <el-form :model="form" label-width="100px">
        <el-form-item label="策略名称">
          <el-input v-model="form.name" placeholder="请输入策略名称" />
        </el-form-item>
        <el-form-item label="策略类型">
          <el-select v-model="form.type" placeholder="请选择策略类型" style="width: 100%;">
            <el-option 
              v-for="(label, value) in strategyTypes" 
              :key="value" 
              :label="label" 
              :value="value" 
            />
          </el-select>
        </el-form-item>
        <el-form-item label="策略描述">
          <el-input 
            v-model="form.description" 
            type="textarea" 
            rows="3" 
            placeholder="请输入策略描述" 
          />
        </el-form-item>
        <el-form-item label="参数配置">
          <div class="params-config">
            <el-collapse>
              <el-collapse-item title="通用参数" name="1">
                <el-form-item label="初始资金">
                  <el-input-number v-model="form.parameters.initial_capital" :min="10000" :step="10000" />
                </el-form-item>
                <el-form-item label="单笔最大仓位">
                  <el-input-number v-model="form.parameters.max_position_pct" :min="0.1" :max="1" :step="0.1" />
                </el-form-item>
              </el-collapse-item>
              <el-collapse-item v-if="form.type === 'sma_cross'" title="均线参数" name="2">
                <el-form-item label="短期均线">
                  <el-input-number v-model="form.parameters.short_period" :min="5" :max="50" />
                </el-form-item>
                <el-form-item label="长期均线">
                  <el-input-number v-model="form.parameters.long_period" :min="20" :max="200" />
                </el-form-item>
              </el-collapse-item>
              <el-collapse-item v-if="form.type === 'rsi'" title="RSI参数" name="3">
                <el-form-item label="RSI周期">
                  <el-input-number v-model="form.parameters.rsi_period" :min="7" :max="30" />
                </el-form-item>
                <el-form-item label="超买阈值">
                  <el-input-number v-model="form.parameters.overbought" :min="60" :max="90" />
                </el-form-item>
                <el-form-item label="超卖阈值">
                  <el-input-number v-model="form.parameters.oversold" :min="10" :max="40" />
                </el-form-item>
              </el-collapse-item>
            </el-collapse>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showDialog = false">取消</el-button>
        <el-button type="primary" @click="saveStrategy">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

const strategyTypes = {
  sma_cross: '均线交叉',
  macd: 'MACD',
  rsi: 'RSI',
  bollinger: '布林带',
  momentum: '动量',
  mean_reversion: '均值回归',
}

const statusTypes = {
  stopped: { label: '已停止', type: 'info' },
  running: { label: '运行中', type: 'success' },
  paused: { label: '已暂停', type: 'warning' },
  error: { label: '异常', type: 'danger' },
}

const showDialog = ref(false)
const editingStrategy = ref(null)

const form = reactive({
  name: '',
  type: '',
  description: '',
  parameters: {
    initial_capital: 100000,
    max_position_pct: 0.3,
    short_period: 10,
    long_period: 30,
    rsi_period: 14,
    overbought: 70,
    oversold: 30,
  },
})

const strategies = ref([
  { id: 1, name: '均线策略', type: 'sma_cross', description: '基于短期和长期均线交叉的趋势策略', status: 'running', created_at: '2026-03-28 10:00:00' },
  { id: 2, name: 'RSI均值回归', type: 'rsi', description: 'RSI超买超卖均值回归策略', status: 'running', created_at: '2026-03-29 14:30:00' },
  { id: 3, name: '动量突破', type: 'momentum', description: '价格突破动量策略', status: 'stopped', created_at: '2026-03-30 09:15:00' },
])

const startStrategy = (row) => {
  row.status = 'running'
  ElMessage.success(`${row.name} 已启动`)
}

const stopStrategy = (row) => {
  row.status = 'stopped'
  ElMessage.warning(`${row.name} 已停止`)
}

const editStrategy = (row) => {
  editingStrategy.value = row
  Object.assign(form, {
    name: row.name,
    type: row.type,
    description: row.description,
    parameters: { ...form.parameters },
  })
  showDialog.value = true
}

const deleteStrategy = (row) => {
  ElMessageBox.confirm(`确定删除策略 "${row.name}" 吗？`, '提示', {
    type: 'warning',
  }).then(() => {
    const index = strategies.value.findIndex(s => s.id === row.id)
    if (index > -1) {
      strategies.value.splice(index, 1)
      ElMessage.success('删除成功')
    }
  }).catch(() => {})
}

const saveStrategy = () => {
  if (!form.name || !form.type) {
    ElMessage.warning('请填写必填项')
    return
  }
  
  if (editingStrategy.value) {
    Object.assign(editingStrategy.value, {
      name: form.name,
      type: form.type,
      description: form.description,
    })
    ElMessage.success('更新成功')
  } else {
    strategies.value.push({
      id: Date.now(),
      name: form.name,
      type: form.type,
      description: form.description,
      status: 'stopped',
      created_at: new Date().toLocaleString(),
    })
    ElMessage.success('创建成功')
  }
  
  showDialog.value = false
  editingStrategy.value = null
}
</script>

<style lang="scss" scoped>
.strategy {
  .card-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
  }
  
  .params-config {
    width: 100%;
    
    .el-form-item {
      margin-bottom: 15px;
    }
  }
}
</style>
