<!-- AI生成 — 账户详情：余额 + 最近流水 + 记一笔按钮 -->
<script setup>
import { ref, onMounted, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { showFailToast, showSuccessToast, showConfirmDialog } from 'vant'
import { useAppStore } from '@/stores/app'
import { api } from '@/api'
import { fmtBase, fmtMD } from '@/utils/format'

const route = useRoute()
const router = useRouter()
const app = useAppStore()

const accountId = computed(() => route.params.id)
const acc = computed(() => app.accById(accountId.value))
const txs = ref([])
const loading = ref(false)
const searchText = ref('')

const filteredTxs = computed(() => {
  if (!searchText.value.trim()) return txs.value
  const q = searchText.value.trim().toLowerCase()
  return txs.value.filter(tx => {
    const note = (tx.note || '').toLowerCase()
    const type = (tx.type || '').toLowerCase()
    const amt = String(tx.amount || '')
    const date = (tx.date || '').toLowerCase()
    return note.includes(q) || type.includes(q) || amt.includes(q) || date.includes(q)
  })
})

const balanceText = computed(() =>
  acc.value ? fmtBase(acc.value.balance, app.baseCurrency, app.currencies) : '—'
)

function txTypeLabel(type) {
  return { expense: '支出', income: '收入', transfer: '转账', buy: '买入', sell: '卖出', fx: '兑币' }[type] || type
}

function txColor(type) {
  return (type === 'expense' || type === 'transfer' || type === 'buy') ? 'var(--exp)' : 'var(--inc)'
}

function goTx() {
  router.push({ name: 'txForm', params: { id: 'new' }, query: { accountId: accountId.value } })
}

async function loadData() {
  if (!acc.value) {
    showFailToast('账户不存在')
    router.push({ name: 'accounts' })
    return
  }
  loading.value = true
  try {
    const resp = await api.transactions({ accountId: accountId.value, page: 0, pageSize: 30 })
    txs.value = resp?.items || resp || []
  } catch { /* 空列表兜底 */ }
  loading.value = false
}

onMounted(loadData)
</script>

<template>
  <div class="page">
    <header class="topbar">
      <button class="tb-back" @click="router.push({ name: 'accounts' })">
        <van-icon name="arrow-left" :size="20" />
      </button>
      <h1 class="tb-title">{{ acc?.name || '账户' }}</h1>
    </header>

    <!-- 余额卡片 -->
    <div class="acc-detail-card">
      <span class="ad-currency">{{ acc?.currency }}</span>
      <span class="ad-balance">{{ balanceText }}</span>
    </div>

    <!-- 搜索框（无 placeholder） -->
    <div class="search-bar">
      <van-icon name="search" :size="16" color="var(--muted)" />
      <input v-model="searchText" type="text" class="search-input" />
    </div>

    <!-- 最近流水 -->
    <div style="padding: 0 16px; font-size: 14px; font-weight: 600; color: var(--muted); margin-bottom: 8px;">
      最近流水
    </div>
    <van-cell-group inset>
      <van-cell v-for="tx in filteredTxs" :key="tx.id"
        @click="router.push({ name: 'txForm', params: { id: tx.id }, query: { accountId } })">
        <template #title>
          <span>{{ tx.note || txTypeLabel(tx.type) }}</span>
          <div style="font-size: 12px; color: var(--muted);">{{ fmtMD(tx.date) }}</div>
        </template>
        <template #value>
          <span :style="{ color: txColor(tx.type), fontWeight: 600 }">
            {{ tx.type === 'expense' || tx.type === 'transfer' || tx.type === 'buy' ? '-' : '+' }}
            {{ fmtBase(tx.amount, app.baseCurrency, app.currencies) }}
          </span>
        </template>
      </van-cell>
      <van-cell v-if="!filteredTxs.length && !loading">
        <template #title>
          <span style="color: var(--muted);">{{ searchText ? '无匹配结果' : '暂无流水' }}</span>
        </template>
      </van-cell>
    </van-cell-group>

    <!-- 记一笔 FAB -->
    <div class="fab-bar">
      <van-button type="primary" round @click="goTx" class="fab-btn">
        <van-icon name="plus" /> 记一笔
      </van-button>
    </div>
  </div>
</template>

<style scoped>
.acc-detail-card {
  background: var(--panel);
  border-radius: var(--radius);
  padding: 20px 18px;
  margin: 16px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.ad-currency { font-size: 14px; color: var(--muted); }
.ad-balance { font-size: 28px; font-weight: 700; font-variant-numeric: tabular-nums; }
.fab-bar {
  position: fixed;
  bottom: calc(50px + var(--safe-bottom) + 16px);
  left: 0; right: 0;
  display: flex;
  justify-content: center;
  z-index: 50;
}
.fab-btn {
  box-shadow: 0 4px 16px rgba(79, 110, 247, .35);
}
.search-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 16px;
  padding: 8px 12px;
  background: var(--panel);
  border-radius: 20px;
  border: 1px solid var(--border);
}
.search-input {
  flex: 1;
  border: none;
  background: transparent;
  font-size: 15px;
  color: var(--text);
  outline: none;
}
</style>