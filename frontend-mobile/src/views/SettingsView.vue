<!-- AI生成 — 设置：主题/本位币/账本/退出 -->
<script setup>
import { ref, onMounted, computed } from 'vue'
import { showSuccessToast, showFailToast, showConfirmDialog } from 'vant'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { api } from '@/api'
import LedgerSwitcher from '@/components/LedgerSwitcher.vue'

const app = useAppStore()
const auth = useAuthStore()

const showSwitcher = ref(false)
const theme = ref('auto')
const baseCurrency = ref('CNY')

const settings = computed(() => app.db?.settings || {})
const currencies = computed(() => app.currencies)
const user = computed(() => auth.user)
const currentLedger = computed(() => app.ledgers.find(l => l.id === auth.defaultLedgerId))
/** 移动端独立版本号（与桌面端分开演进，不读后端 STATE_VERSION）。 */
const MOBILE_VERSION = 'V0.01'
const version = computed(() => MOBILE_VERSION)

onMounted(() => {
  theme.value = settings.value.theme || 'auto'
  baseCurrency.value = settings.value.baseCurrency || 'CNY'
})

function applyTheme(t) {
  const html = document.documentElement
  if (t === 'auto') {
    const dark = window.matchMedia('(prefers-color-scheme: dark)').matches
    html.setAttribute('data-theme', dark ? 'dark' : 'light')
  } else {
    html.setAttribute('data-theme', t)
  }
}

async function onThemeChange() {
  try {
    await api.updateSettings({ theme: theme.value })
    applyTheme(theme.value)
    showSuccessToast('已切换主题')
  } catch (err) {
    showFailToast(err?.message || '切换失败')
  }
}

async function onCurrencyChange() {
  try {
    await api.updateSettings({ baseCurrency: baseCurrency.value })
    showSuccessToast('已切换本位币')
    await app.loadState()
  } catch (err) {
    showFailToast(err?.message || '切换失败')
  }
}

function logout() {
  showConfirmDialog({ title: '退出登录', message: '确认退出登录？' })
    .then(() => {
      auth.clearAuth()
      location.reload()
    })
    .catch(() => {})
}
</script>

<template>
  <div class="page">
    <header class="topbar">
      <h1 class="tb-title">设置</h1>
    </header>

    <van-cell-group inset title="账户" style="margin-top: 16px;">
      <van-cell title="当前用户" :value="user?.displayName || user?.username || '—'" />
      <van-cell title="当前账本" :value="currentLedger?.name || '—'" />
    </van-cell-group>

    <van-cell-group inset title="外观">
      <van-cell title="主题">
        <template #value>
          <select v-model="theme" @change="onThemeChange" class="van-select">
            <option value="auto">跟随系统</option>
            <option value="light">浅色</option>
            <option value="dark">深色</option>
          </select>
        </template>
      </van-cell>
    </van-cell-group>

    <van-cell-group inset title="账务">
      <van-cell title="本位币">
        <template #value>
          <select v-model="baseCurrency" @change="onCurrencyChange" class="van-select">
            <option v-for="c in currencies" :key="c.code" :value="c.code">
              {{ c.code }} · {{ c.name }}
            </option>
          </select>
        </template>
      </van-cell>
    </van-cell-group>

    <van-cell-group inset title="账本">
      <van-cell v-for="l in app.personalLedgers" :key="l.id"
        :title="l.name" :value="l.id === auth.defaultLedgerId ? '✓ 当前' : '个人'"
        @click="l.id !== auth.defaultLedgerId && (showSwitcher = true)" clickable />
    </van-cell-group>

    <van-cell-group inset title="关于">
      <van-cell title="系统架构" is-link @click="$router.push({ name: 'architecture' })" />
      <van-cell title="版本" :value="String(version)" />
      <van-cell title="切换到桌面版" is-link @click="location.href = '/'" />
    </van-cell-group>

    <div style="padding: 16px;">
      <van-button type="danger" block @click="logout">退出登录</van-button>
    </div>

    <LedgerSwitcher v-model:show="showSwitcher" />
  </div>
</template>

<style scoped>
.van-select { border: none; background: transparent; color: var(--text); }
</style>