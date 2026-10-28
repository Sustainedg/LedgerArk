<!-- AI生成 — 全部交易明细页 + 搜索框 -->
<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { showFailToast } from 'vant'
import { useAppStore } from '@/stores/app'
import { api } from '@/api'
import { fmtBase, fmtMD } from '@/utils/format'

const router = useRouter()
const app = useAppStore()

const loading = ref(false)
const txs = ref([])
const searchText = ref('')

const filteredTxs = computed(() => {
  if (!searchText.value.trim()) return txs.value
  const q = searchText.value.trim().toLowerCase()
  return txs.value.filter(tx => {
    const note = (tx.note || '').toLowerCase()
    const acc = (tx.accountName || '').toLowerCase()
    const type = (tx.type || '').toLowerCase()
    const amt = String(tx.amount || '')
    return note.includes(q) || acc.includes(q) || type.includes(q) || amt.includes(q)
  })
})

async function load() {
  loading.value = true
  try {
    const resp = await api.transactions({ page: 0, pageSize: 100 })
    const items = resp?.items || resp || []
    // 补上账户名
    txs.value = items.map(tx => ({
      ...tx,
      accountName: app.accById(tx.accountId)?.name || '',
    }))
  } catch (err) {
    showFailToast(err?.message || '加载失败')
  }
  loading.value = false
}

function txTypeLabel(type) {
  return { expense: '支出', income: '收入', transfer: '转账', buy: '买入', sell: '卖出', fx: '兑币' }[type] || type
}

function txColor(type) {
  return (type === 'expense' || type === 'transfer' || type === 'buy') ? 'var(--exp)' : 'var(--inc)'
}

onMounted(load)
</script>

<template>
  <div class="page">
    <header class="topbar">
      <button class="tb-back" @click="router.push({ name: 'accounts' })">
        <van-icon name="arrow-left" :size="20" />
      </button>
      <h1 class="tb-title">全部交易</h1>
    </header>

    <!-- 搜索框（无 placeholder） -->
    <div class="search-bar">
      <van-icon name="search" :size="16" color="var(--muted)" />
      <input v-model="searchText" type="text" class="search-input" />
    </div>

    <van-cell-group inset>
      <van-cell v-for="tx in filteredTxs" :key="tx.id">
        <template #title>
          <span>{{ tx.note || txTypeLabel(tx.type) }}</span>
          <div style="font-size: 12px; color: var(--muted);">
            {{ fmtMD(tx.date) }} · {{ tx.accountName }}
          </div>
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
  </div>
</template>

<style scoped>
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