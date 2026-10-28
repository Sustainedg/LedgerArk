<!-- AI生成 — 报表中心：面板列表 -->
<script setup>
import { ref, onMounted, computed } from 'vue'
import { useRouter } from 'vue-router'
import { showFailToast } from 'vant'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { api } from '@/api'
import LedgerSwitcher from '@/components/LedgerSwitcher.vue'

const router = useRouter()
const app = useAppStore()
const auth = useAuthStore()

const panels = ref([])
const loading = ref(false)
const showSwitcher = ref(false)

const PANEL_ICONS = { dashboard: 'chart-trending-o', layers: 'bars', chart: 'chart-trending-o', wallet: 'balance-o' }
const TIME_LABELS = { '30d': '近30天', '90d': '近90天', '6m': '近6月', '1y': '近1年', all: '全部' }

const ledgerName = computed(() => {
  const l = app.ledgers.find(x => x.id === auth.defaultLedgerId)
  return l?.name || '账本'
})

async function load() {
  if (!app.moduleEnabled('reports')) return
  loading.value = true
  try {
    const resp = await api.reports()
    panels.value = resp?.panels || []
  } catch (err) {
    showFailToast(err?.message || '加载失败')
  }
  loading.value = false
}

onMounted(load)
</script>

<template>
  <div class="page">
    <header class="topbar">
      <button class="tb-ledger" @click="showSwitcher = true">
        <van-icon name="bars" :size="18" />
        <span>{{ ledgerName }}</span>
      </button>
      <h1 class="tb-title">报表</h1>
    </header>

    <div v-if="!app.moduleEnabled('reports')" style="padding: 48px 24px; text-align: center; color: var(--muted);">
      <p>报表中心未启用</p>
      <p style="font-size: 13px;">请在设置中开启报表模块</p>
    </div>

    <template v-else>
      <van-cell-group inset style="margin-top: 16px;">
        <van-cell v-for="p in panels" :key="p.id"
          @click="router.push({ name: 'reportDetail', params: { id: p.id } })" clickable>
          <template #title>
            <van-icon :name="PANEL_ICONS[p.icon] || 'chart-trending-o'" :size="20" style="margin-right: 8px;" />
            <span style="font-weight: 600;">{{ p.name }}</span>
          </template>
          <template #label>
            <span>{{ (p.widgets || []).length }} 个组件 · {{ TIME_LABELS[p.globalTimeRange] || p.globalTimeRange || '近6月' }}</span>
          </template>
          <template #value>
            <van-icon name="arrow" />
          </template>
        </van-cell>
      </van-cell-group>

      <div v-if="!panels.length && !loading" style="padding: 48px 24px; text-align: center; color: var(--muted);">
        <p>还没有报表面板</p>
        <p style="font-size: 13px;">请在桌面端创建</p>
      </div>
    </template>

    <LedgerSwitcher v-model:show="showSwitcher" />
  </div>
</template>