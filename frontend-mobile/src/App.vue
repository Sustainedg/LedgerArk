<!-- AI生成 — 根组件：路由视图 + 底部 Tabbar -->
<script setup>
import { onMounted, ref, computed } from 'vue'
import { useRoute } from 'vue-router'
import { showFailToast, showSuccessToast } from 'vant'
import { useAuthStore } from '@/stores/auth'
import { useAppStore } from '@/stores/app'

const route = useRoute()
const auth = useAuthStore()
const app = useAppStore()

const ready = ref(false)

const tabs = [
  { name: 'accounts', label: '账户', icon: 'balance-o' },
  { name: 'reports', label: '报表', icon: 'chart-trending-o' },
  { name: 'settings', label: '设置', icon: 'setting-o' },
]

const showTabbar = computed(() =>
  ['accounts', 'reports', 'settings'].includes(route.name)
)

/**
 * 移动端暂不支持企业账本。如果用户当前默认账本是 enterprise / team，
 * 自动切换到第一本个人账本，避免用户被困在「不支持」提示页无法操作。
 * 没有个人账本时才退回提示。
 */
async function ensurePersonalLedger() {
  const kind = app.meta?.ledgerKind
  if (kind !== 'enterprise' && kind !== 'team') return

  const personal = app.ledgers.find(l => l.kind === 'personal' && !l.isArchived)
    || app.ledgers.find(l => l.kind === 'personal')
  if (personal && personal.id !== auth.defaultLedgerId) {
    await app.switchLedger(personal.id)
    showSuccessToast(`已切换到个人账本《${personal.name}》`)
  }
}

async function init() {
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/m/sw.js').catch(() => {})
  }

  if (!auth.isLoggedIn) {
    ready.value = true
    return
  }

  try {
    await app.loadMeta()
    await app.loadState()
    await ensurePersonalLedger()
    ready.value = true
  } catch (err) {
    if (err?.status === 401) {
      auth.clearAuth()
      ready.value = true
    } else {
      showFailToast(err?.message || '加载失败')
      ready.value = true
    }
  }
}

onMounted(init)
</script>

<template>
  <div v-if="!ready" class="ledger-transition-overlay">
    <div class="lt-spinner"></div>
  </div>

  <template v-else>
    <router-view />

    <van-tabbar v-if="showTabbar" fixed placeholder>
      <van-tabbar-item v-for="tab in tabs" :key="tab.name"
        :icon="tab.icon" @click="$router.push({ name: tab.name })">
        {{ tab.label }}
      </van-tabbar-item>
    </van-tabbar>
  </template>
</template>