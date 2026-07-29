<template>
  <div class="account">
    <el-row :gutter="20">
      <el-col :span="8">
        <el-card class="profile-card">
          <div class="avatar-section">
            <el-avatar :size="80" icon="UserFilled" />
            <h3>Admin</h3>
            <p>管理员</p>
          </div>
          <el-divider />
          <div class="profile-info">
            <div class="info-item">
              <span class="label">邮箱：</span>
              <span>admin@auto-mint.com</span>
            </div>
            <div class="info-item">
              <span class="label">注册时间：</span>
              <span>2026-03-01</span>
            </div>
            <div class="info-item">
              <span class="label">最后登录：</span>
              <span>2026-04-01 08:30:00</span>
            </div>
          </div>
          <el-button type="primary" style="width: 100%; margin-top: 20px;">
            编辑资料
          </el-button>
        </el-card>
      </el-col>
      <el-col :span="16">
        <el-card>
          <template #header>
            <span>账户设置</span>
          </template>
          <el-tabs v-model="activeTab">
            <el-tab-pane label="基本设置" name="basic">
              <el-form :model="basicForm" label-width="100px">
                <el-form-item label="用户名">
                  <el-input v-model="basicForm.username" />
                </el-form-item>
                <el-form-item label="邮箱">
                  <el-input v-model="basicForm.email" />
                </el-form-item>
                <el-form-item label="手机号">
                  <el-input v-model="basicForm.phone" />
                </el-form-item>
                <el-form-item>
                  <el-button type="primary">保存修改</el-button>
                </el-form-item>
              </el-form>
            </el-tab-pane>
            <el-tab-pane label="安全设置" name="security">
              <div class="security-item">
                <div class="security-info">
                  <h4>账户密码</h4>
                  <p>定期更改密码可以保护账户安全</p>
                </div>
                <el-button>修改密码</el-button>
              </div>
              <el-divider />
              <div class="security-item">
                <div class="security-info">
                  <h4>双重认证</h4>
                  <p>开启双重认证可以增强账户安全</p>
                </div>
                <el-switch v-model="securitySettings.twoFactor" />
              </div>
              <el-divider />
              <div class="security-item">
                <div class="security-info">
                  <h4>登录通知</h4>
                  <p>有新设备登录时发送通知</p>
                </div>
                <el-switch v-model="securitySettings.loginNotify" />
              </div>
            </el-tab-pane>

            <!-- ===== 券商账户（真实接入入口） ===== -->
            <el-tab-pane label="券商账户" name="brokers">
              <div class="broker-head">
                <div>
                  <h3 class="broker-title">我的券商账户</h3>
                  <p class="broker-sub">接入实盘资金账户（平安 / 招商 / 金元 / 东方财富 / 迅投QMT 等），接入后策略可自动下单</p>
                </div>
                <el-button type="primary" @click="openDialog">
                  <el-icon><Plus /></el-icon> 接入券商账户
                </el-button>
              </div>

              <el-table :data="accounts" v-loading="loading" class="broker-table" empty-text="还没有接入任何券商账户">
                <el-table-column prop="name" label="账户名称" min-width="120" />
                <el-table-column label="券商" min-width="110">
                  <template #default="{ row }">
                    <el-tag size="small" effect="plain" round>{{ row.broker_display }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="account_id" label="资金账号" min-width="130" />
                <el-table-column label="总资产" min-width="120" align="right">
                  <template #default="{ row }">
                    <span class="asset">¥{{ formatNum(row.assets ?? row.total_assets) }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="连接状态" min-width="160">
                  <template #default="{ row }">
                    <el-tag v-if="row.connState === 'ok'" type="success" effect="light" round>已连接</el-tag>
                    <el-tag v-else-if="row.connState === 'mock'" type="info" effect="light" round>模拟账户</el-tag>
                    <el-tag v-else-if="row.connState === 'warn'" type="warning" effect="light" round>未检测到客户端</el-tag>
                    <el-tag v-else-if="row.connState === 'error'" type="danger" effect="light" round>连接失败</el-tag>
                    <el-tag v-else type="info" effect="plain" round>未检测</el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="操作" min-width="200">
                  <template #default="{ row }">
                    <el-button link type="primary" size="small" @click="testConnection(row)">连接测试</el-button>
                    <el-button v-if="row.broker === 'mock'" link type="warning" size="small" @click="resetAccount(row)">重置</el-button>
                    <el-popconfirm title="确定删除该账户？" @confirm="removeAccount(row)">
                      <template #reference>
                        <el-button link type="danger" size="small">删除</el-button>
                      </template>
                    </el-popconfirm>
                  </template>
                </el-table-column>
              </el-table>
            </el-tab-pane>

            <el-tab-pane label="交易设置" name="trading">
              <el-form :model="tradingForm" label-width="120px">
                <el-form-item label="默认券商">
                  <el-select v-model="tradingForm.broker" style="width: 100%;">
                    <el-option v-for="b in brokerOptions" :key="b.value" :label="b.label" :value="b.value" />
                  </el-select>
                </el-form-item>
                <el-form-item label="默认手续费率">
                  <el-input-number v-model="tradingForm.commission_rate" :min="0" :max="0.01" :step="0.0001" :precision="4" />
                </el-form-item>
                <el-form-item label="默认滑点">
                  <el-input-number v-model="tradingForm.slippage_rate" :min="0" :max="0.01" :step="0.001" :precision="3" />
                </el-form-item>
                <el-form-item label="单笔最大金额">
                  <el-input-number v-model="tradingForm.max_amount" :min="1000" :step="10000" />
                  <span class="hint">元</span>
                </el-form-item>
                <el-form-item label="自动止损">
                  <el-switch v-model="tradingForm.auto_stop_loss" />
                </el-form-item>
                <el-form-item v-if="tradingForm.auto_stop_loss" label="止损比例">
                  <el-input-number v-model="tradingForm.stop_loss_pct" :min="0.01" :max="0.2" :step="0.01" :precision="2" />
                  <span class="hint">%</span>
                </el-form-item>
                <el-form-item>
                  <el-button type="primary">保存设置</el-button>
                </el-form-item>
              </el-form>
            </el-tab-pane>
            <el-tab-pane label="通知设置" name="notification">
              <el-form label-width="120px">
                <el-form-item label="交易通知">
                  <el-switch v-model="notificationSettings.trade" />
                </el-form-item>
                <el-form-item label="策略警报">
                  <el-switch v-model="notificationSettings.strategy" />
                </el-form-item>
                <el-form-item label="系统消息">
                  <el-switch v-model="notificationSettings.system" />
                </el-form-item>
                <el-form-item label="每日报告">
                  <el-switch v-model="notificationSettings.daily_report" />
                </el-form-item>
                <el-form-item>
                  <el-button type="primary">保存设置</el-button>
                </el-form-item>
              </el-form>
            </el-tab-pane>
          </el-tabs>
        </el-card>
      </el-col>
    </el-row>

    <!-- 接入券商账户对话框 -->
    <el-dialog v-model="dialogVisible" title="接入券商账户" width="460px" @closed="resetForm">
      <el-alert
        v-if="form.broker === 'em'"
        type="warning"
        :closable="false"
        show-icon
        title="东方财富风险提示"
        description="个人无官方 API，走 easytrader 驱动 PC 客户端属灰色路径，存在封号 / 合规风险，请谨慎并小资金。"
      />
      <el-form :model="form" label-width="96px" class="broker-form">
        <el-form-item label="券商">
          <el-select v-model="form.broker" style="width: 100%;">
            <el-option v-for="b in brokerOptions" :key="b.value" :label="b.label" :value="b.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="账户名称">
          <el-input v-model="form.name" placeholder="如：平安实盘 / 招商融资" />
        </el-form-item>
        <el-form-item label="资金账号">
          <el-input v-model="form.account_id" :placeholder="form.broker === 'mock' ? 'mock_001' : '券商资金账号'" />
        </el-form-item>
        <el-form-item label="API Key" v-if="form.broker !== 'mock'">
          <el-input v-model="form.api_key" placeholder="可选（QMT 通常留空）" />
        </el-form-item>
        <el-form-item label="API Secret" v-if="form.broker !== 'mock'">
          <el-input v-model="form.api_secret" type="password" show-password placeholder="可选" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitAccount">确认接入</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import api from '@/api'

const activeTab = ref('brokers')

const basicForm = reactive({
  username: 'Admin',
  email: 'admin@auto-mint.com',
  phone: '13800138000',
})

const securitySettings = reactive({
  twoFactor: false,
  loginNotify: true,
})

const tradingForm = reactive({
  broker: 'pa',
  commission_rate: 0.0003,
  slippage_rate: 0.001,
  max_amount: 100000,
  auto_stop_loss: true,
  stop_loss_pct: 0.05,
})

const notificationSettings = reactive({
  trade: true,
  strategy: true,
  system: true,
  daily_report: false,
})

// 券商选项：与后端 Account.broker choices 保持一致
const brokerOptions = [
  { label: '平安证券', value: 'pa' },
  { label: '招商证券', value: 'cms' },
  { label: '金元证券', value: 'jy' },
  { label: '东方财富', value: 'em' },
  { label: '迅投 QMT', value: 'qmt' },
  { label: '华泰证券', value: 'ht' },
  { label: '银河证券', value: 'yh' },
  { label: '中泰证券', value: 'zt' },
  { label: '广发证券', value: 'gf' },
  { label: '模拟账户', value: 'mock' },
]

// ===== 券商账户列表 =====
const accounts = ref([])
const loading = ref(false)

const dialogVisible = ref(false)
const submitting = ref(false)
const form = reactive({
  name: '',
  account_id: '',
  broker: 'pa',
  api_key: '',
  api_secret: '',
})

function formatNum(v) {
  const n = Number(v || 0)
  return n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

async function loadAccounts() {
  loading.value = true
  try {
    const res = await api.get('/accounts/')
    const list = res.results || res
    accounts.value = (list || []).map((a) => ({ ...a, connState: '', assets: a.total_assets }))
  } catch (e) {
    ElMessage.error('加载账户失败')
  } finally {
    loading.value = false
  }
}

function openDialog() {
  dialogVisible.value = true
}

function resetForm() {
  form.name = ''
  form.account_id = ''
  form.broker = 'pa'
  form.api_key = ''
  form.api_secret = ''
}

async function submitAccount() {
  if (!form.name || !form.account_id) {
    ElMessage.warning('请填写账户名称和资金账号')
    return
  }
  submitting.value = true
  try {
    const payload = {
      name: form.name,
      account_id: form.account_id,
      broker: form.broker,
    }
    if (form.api_key) payload.api_key = form.api_key
    if (form.api_secret) payload.api_secret = form.api_secret
    await api.post('/accounts/', payload)
    ElMessage.success('接入成功')
    dialogVisible.value = false
    await loadAccounts()
  } catch (e) {
    const detail = e.response?.data ? JSON.stringify(e.response.data) : '请检查后端是否运行'
    ElMessage.error('接入失败：' + detail)
  } finally {
    submitting.value = false
  }
}

async function testConnection(row) {
  row.connState = ''
  try {
    const info = await api.get(`/accounts/${row.id}/summary/`)
    if (info.connected === false) {
      const reason = info.reason || info.message || '未检测到券商客户端，请确认客户端已启动并登录'
      row.connState = info.reason ? 'warn' : 'error'
      if (info.reason) {
        ElMessage.warning(reason)
      } else if (info.message) {
        ElMessage.error('连接失败：' + info.message)
      } else {
        ElMessage.warning(reason)
      }
      return
    }
    if (row.broker === 'mock') {
      row.connState = 'mock'
      row.assets = info.total_assets
      ElMessage.success(`模拟账户连接正常，总资产 ¥${formatNum(info.total_assets)}`)
    } else if (info.total_assets > 0) {
      row.connState = 'ok'
      row.assets = info.total_assets
      ElMessage.success(`已连接，总资产 ¥${formatNum(info.total_assets)}`)
    } else {
      row.connState = 'warn'
      ElMessage.warning(info.reason || '未检测到客户端，请确认 miniQMT / 券商客户端已启动并登录')
    }
  } catch (e) {
    row.connState = 'error'
    ElMessage.error('连接失败：' + (e.response?.data?.message || '请检查后端'))
  }
}

async function resetAccount(row) {
  try {
    await api.post(`/accounts/${row.id}/reset/`)
    ElMessage.success('模拟账户已重置')
    await loadAccounts()
  } catch (e) {
    ElMessage.error('重置失败')
  }
}

async function removeAccount(row) {
  try {
    await api.delete(`/accounts/${row.id}/`)
    ElMessage.success('已删除')
    await loadAccounts()
  } catch (e) {
    ElMessage.error('删除失败')
  }
}

onMounted(loadAccounts)
</script>

<style lang="scss" scoped>
.account {
  .profile-card {
    .avatar-section {
      text-align: center;

      h3 {
        margin-top: 15px;
        margin-bottom: 5px;
      }

      p {
        color: #909399;
      }
    }

    .profile-info {
      .info-item {
        margin-bottom: 10px;

        .label {
          color: #909399;
          margin-right: 10px;
        }
      }
    }
  }

  .security-item {
    display: flex;
    justify-content: space-between;
    align-items: center;

    .security-info {
      h4 {
        margin-bottom: 5px;
      }

      p {
        color: #909399;
        font-size: 12px;
      }
    }
  }

  .hint {
    color: #909399;
    margin-left: 10px;
  }

  // 券商账户区
  .broker-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    margin-bottom: 16px;

    .broker-title {
      font-size: 16px;
      font-weight: 600;
      color: var(--am-ink);
      margin-bottom: 4px;
    }

    .broker-sub {
      font-size: 12.5px;
      color: var(--am-ink-2);
      margin: 0;
      line-height: 1.5;
    }
  }

  .broker-table {
    .asset {
      font-variant-numeric: tabular-nums;
      font-weight: 600;
      color: var(--am-ink);
    }
  }

  .broker-form {
    margin-top: 8px;
  }
}
</style>
