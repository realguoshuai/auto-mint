<template>
  <Login v-if="$route.path === '/login'" />
  <el-container v-else class="app-container">
    <el-aside :width="isCollapse ? '64px' : '220px'" class="aside">
      <div class="logo">
        <div class="logo-mark">
          <img src="./assets/logo.svg" alt="logo" />
        </div>
        <span v-show="!isCollapse" class="logo-text">Auto<em>·</em>Mint</span>
      </div>
      <el-menu
        :default-active="activeMenu"
        :collapse="isCollapse"
        router
        class="side-menu"
      >
        <el-menu-item index="/">
          <el-icon><HomeFilled /></el-icon>
          <template #title>交易台</template>
        </el-menu-item>
        <el-menu-item index="/strategy">
          <el-icon><Setting /></el-icon>
          <template #title>策略管理</template>
        </el-menu-item>
        <el-menu-item index="/backtest">
          <el-icon><DataLine /></el-icon>
          <template #title>回测中心</template>
        </el-menu-item>
        <el-menu-item index="/account">
          <el-icon><User /></el-icon>
          <template #title>账户中心</template>
        </el-menu-item>
      </el-menu>
      <div class="aside-footer" v-show="!isCollapse">
        <span class="dot"></span> 量化交易 · A 股
      </div>
    </el-aside>
    <el-container>
      <el-header class="header">
        <div class="header-left">
          <el-icon class="collapse-btn" @click="toggleCollapse">
            <Fold v-if="!isCollapse" />
            <Expand v-else />
          </el-icon>
          <el-breadcrumb separator="/">
            <el-breadcrumb-item :to="{ path: '/' }">首页</el-breadcrumb-item>
            <el-breadcrumb-item v-if="currentRoute">{{ currentRoute }}</el-breadcrumb-item>
          </el-breadcrumb>
        </div>
        <div class="header-right">
          <el-dropdown>
            <span class="user-info">
              <el-avatar :size="30" class="user-avatar">
                {{ (userStore.userInfo?.username || 'A')[0].toUpperCase() }}
              </el-avatar>
              <span class="username">{{ userStore.userInfo?.username || 'Admin' }}</span>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item @click="router.push('/account')">个人设置</el-dropdown-item>
                <el-dropdown-item divided @click="handleLogout">退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>
      <el-main class="main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<script setup>
import { ref, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessageBox, ElMessage } from 'element-plus'
import Login from '@/views/Login.vue'
import { useUserStore } from '@/stores/user'

const route = useRoute()
const router = useRouter()
const userStore = useUserStore()
const isCollapse = ref(false)

const activeMenu = computed(() => route.path)

const currentRoute = computed(() => {
  const routeMap = {
    '/': '交易台',
    '/strategy': '策略管理',
    '/backtest': '回测中心',
    '/account': '账户中心',
  }
  return routeMap[route.path] || ''
})

const toggleCollapse = () => {
  isCollapse.value = !isCollapse.value
}

const handleLogout = () => {
  ElMessageBox.confirm('确定要退出登录吗？', '提示', {
    type: 'warning',
  }).then(() => {
    userStore.logout()
    ElMessage.success('已退出登录')
    router.push('/login')
  }).catch(() => {})
}
</script>

<style lang="scss">
* {
  margin: 0;
  padding: 0;
  box-sizing: border-box;
}

html, body, #app {
  width: 100%;
  height: 100%;
}

.app-container {
  height: 100vh;
}

/* ---------- 侧边栏 ---------- */
.aside {
  background-color: var(--am-sidebar);
  border-right: 1px solid var(--am-line);
  transition: width 0.3s;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.logo {
  height: 64px;
  display: flex;
  align-items: center;
  padding: 0 16px;
  flex-shrink: 0;

  .logo-mark {
    width: 34px;
    height: 34px;
    border-radius: 10px;
    background: var(--am-accent-soft);
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;

    img {
      width: 22px;
      height: 22px;
    }
  }

  .logo-text {
    margin-left: 10px;
    font-size: 17px;
    font-weight: 700;
    letter-spacing: -0.01em;
    color: var(--am-ink);
    white-space: nowrap;

    em {
      font-style: normal;
      color: var(--am-accent);
    }
  }
}

.side-menu {
  border-right: none;
  background: transparent;
  padding: 8px 10px;
  flex: 1;

  .el-menu-item {
    height: 44px;
    line-height: 44px;
    border-radius: 10px;
    margin-bottom: 4px;
    color: var(--am-ink-2);
    font-weight: 500;

    .el-icon {
      color: inherit;
    }

    &:hover {
      background-color: #f1efe9;
      color: var(--am-ink);
    }

    &.is-active {
      background-color: var(--am-accent-soft);
      color: var(--am-accent);
      font-weight: 600;
    }
  }
}

.aside-footer {
  padding: 14px 20px;
  font-size: 12px;
  color: var(--am-ink-2);
  white-space: nowrap;
  border-top: 1px solid var(--am-line);

  .dot {
    display: inline-block;
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--am-accent);
    margin-right: 6px;
    vertical-align: middle;
  }
}

/* ---------- 顶栏 ---------- */
.header {
  height: 64px;
  background-color: rgba(255, 255, 255, 0.85);
  backdrop-filter: blur(8px);
  border-bottom: 1px solid var(--am-line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
}

.header-left {
  display: flex;
  align-items: center;

  .collapse-btn {
    font-size: 18px;
    cursor: pointer;
    margin-right: 16px;
    color: var(--am-ink-2);
    transition: color 0.2s;

    &:hover {
      color: var(--am-accent);
    }
  }
}

.header-right {
  display: flex;
  align-items: center;

  .user-info {
    display: flex;
    align-items: center;
    cursor: pointer;
    padding: 6px 10px;
    border-radius: 10px;
    transition: background 0.2s;

    &:hover {
      background: #f4f2ec;
    }

    .user-avatar {
      background: var(--am-accent);
      color: #fff;
      font-size: 13px;
      font-weight: 600;
    }

    .username {
      margin-left: 8px;
      font-size: 13.5px;
      font-weight: 500;
      color: var(--am-ink);
    }
  }
}

/* ---------- 内容区 ---------- */
.main {
  background-color: var(--am-bg);
  padding: 24px;
}
</style>
