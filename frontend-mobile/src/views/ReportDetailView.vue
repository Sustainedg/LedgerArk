<!-- AI生成 — 报表详情：展示面板内的组件 -->
<script setup>
import { ref, onMounted, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { showFailToast } from 'vant'
import { useAppStore } from '@/stores/app'
import { api } from '@/api'
import { fmtBase } from '@/utils/format'

const route = useRoute()
const router = useRouter()
const app = useAppStore()

const panel = ref(null)
const widgetData = ref({})
const loading = ref(false)

const TIME_LABELS = { '30d': '近30天', '90d': '近90天', '6m': '近6月', '1y': '近1年', all: '全部' }
const WIDGET_LABELS = { stat: '统计卡片', chart: '图表', table: '表格', calendar: '日历', heatmap: '热力图' }

const widgets = computed(() => panel.value?.widgets || [])
const timeRange = computed(() => panel.value?.globalTimeRange || '6m')

async function load() {
  loading.value = true
  try {
    const resp = await api.reports()
    panel.value = (resp?.panels || []).find(p => p.id === route.params.id)
    if (!panel.value) {
      showFailToast('面板不存在')
      router.push({ name: 'reports' })
      return
    }
    // 加载各组件数据
    for (const w of widgets.value) {
      try {
        const r = await api.reportsWidgetData({
          widget: { ...w, time_range: w.time_range || timeRange.value },
        })
        if (r?.ok) widgetData.value[w.id] = r.widget || w
      } catch { widgetData.value[w.id] = null }
    }
  } catch (err) {
    showFailToast(err?.message || '加载失败')
  }
  loading.value = false
}

function widgetValue(w) {
  const data = (widgetData.value[w.id] || {}).data || {}
  return fmtBase(data.value ?? data.total ?? 0, app.baseCurrency, app.currencies)
}

onMounted(load)
</script>

<template>
  <div class="page">
    <header class="topbar">
      <button class="tb-back" @click="router.push({ name: 'reports' })">
        <van-icon name="arrow-left" :size="20" />
      </button>
      <h1 class="tb-title">{{ panel?.name || '报表' }}</h1>
    </header>

    <div style="padding: 8px 16px;">
      <van-tag type="primary" plain>{{ TIME_LABELS[timeRange] || timeRange }}</van-tag>
    </div>

    <div v-if="!widgets.length && !loading" style="padding: 48px; text-align: center; color: var(--muted);">
      <p>这个面板还没有组件</p>
      <p style="font-size: 13px;">请在桌面端添加组件</p>
    </div>

    <van-cell-group v-for="w in widgets" :key="w.id" inset style="margin-bottom: 12px;">
      <van-cell>
        <template #title>
          <span style="font-weight: 600;">{{ w.title || w.name || WIDGET_LABELS[w.widgetType] || '组件' }}</span>
        </template>
        <template #value>
          <span style="font-size: 12px; color: var(--muted);">{{ WIDGET_LABELS[w.widgetType] || w.widgetType }}</span>
        </template>
      </van-cell>
      <van-cell>
        <template #title>
          <span style="font-size: 24px; font-weight: 700; font-variant-numeric: tabular-nums;">
            {{ widgetValue(w) }}
          </span>
        </template>
      </van-cell>
    </van-cell-group>
  </div>
</template>