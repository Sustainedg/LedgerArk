<!-- AI生成 — 分组流水页：展示某分组下所有账户的流水 -->
<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { showFailToast } from 'vant'
import { useAppStore } from '@/stores/app'
import { api } from '@/api'
import { fmtBase, fmtMD, isDisplayableAccount } from '@/utils/format'

const route = useRoute()
const router = useRouter()
const app = useAppStore()

const groupId = computed(() => route.params.id)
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

const groupName = computed(() => {
  if (groupId.value === '_ungrouped') return '未分组'
  return app.groups.find(g => g.id === groupId.value)?.name || '分组'
})

// 该分组下的所有资金账户
const groupAccounts = computed(() => {
  const all = (app.db?.accounts || []).filter(isDisplayableAccount)
  if (groupId.value === '_ungrouped') {
    return all.filter(a => !a.groupId)
  }
  return all.filter(a => a.groupId === groupId.value)
})

const groupTotal = computed(() =>
  groupAccounts.value.reduce((sum, a) => sum + (Number(a.balance) || 0), 0)
)

async function loadTransactions() {
  loading.value = true
  txs.value = []
  try {
    // 逐个账户取流水，合并后按日期排序
    const promises = groupAccounts.value.map(a =>
      api.transactions({ accountId: a.id, page: 0, pageSize: 50 })
        .then(resp => ({ accountId: a.id, accountName: a.name, items: resp?.items || resp || [] }))
        .catch(() => ({ accountId: a.id, accountName: a.name, items: [] }))
    )
    const results = await Promise.all(promises)
    const all = []
    for (const r of results) {
      for (const tx of r.items) {
        all.push({ ...tx, accountName: r.accountName })
      }
    }
    // 按日期降序
    all.sort((a, b) => (b.date || '').localeCompare(a.date || ''))
    txs.value = all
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

onMounted(loadTransactions)
</script>

<template>
  <div class="page">
    <header class="topbar">
      <button class="tb-back" @click="router.push({ name: 'accounts' })">
        <van-icon name="arrow-left" :size="20" />
      </button>
      <h1 class="tb-title">{{ groupName }} · 流水</h1>
    </header>

    <!-- 分组汇总 -->
    <div class="grp-summary">
      <span class="gs-label">{{ groupName }} 合计</span>
      <span class="gs-value" :style="{ color: groupTotal < 0 ? 'var(--exp)' : '' }">
        {{ fmtBase(groupTotal, app.baseCurrency, app.currencies) }}
      </span>
      <span class="gs-count">{{ groupAccounts.length }} 个账户 · {{ txs.length }} 笔流水</span>
    </div>

    <!-- 搜索框（无 placeholder） -->
    <div class="search-bar">
      <van-icon name="search" :size="16" color="var(--muted)" />
      <input v-model="searchText" type="text" class="search-input" />
    </div>

    <!-- 流水列表 -->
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
.grp-summary {
  margin: 16px;
  padding: 16px 18px;
  background: var(--panel);
  border-radius: var(--radius);
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.gs-label { font-size: 13px; color: var(--muted); }
.gs-value { font-size: 24px; font-weight: 700; font-variant-numeric: tabular-nums; }
.gs-count { font-size: 12px; color: var(--muted); }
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