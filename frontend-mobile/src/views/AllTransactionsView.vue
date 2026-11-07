<!-- AI生成 — 全部交易明细页 + 搜索框（LA-UI-03 状态/键盘收口） -->
<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useAppStore } from '@/stores/app'
import { api } from '@/api'
import { fmtBase, fmtMD } from '@/utils/format'
import StatePanel from '@/components/StatePanel.vue'

const router = useRouter()
const app = useAppStore()

const loading = ref(false)
const error = ref('')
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

const emptyTitle = computed(() => (searchText.value.trim() ? '没有匹配的流水' : '还没有流水'))
const emptyDesc = computed(() => (searchText.value.trim()
  ? '当前关键词没有结果，可以清除搜索或换个词再试。'
  : '记下第一笔交易后，这里会显示全部流水与金额。'))

async function load() {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const resp = await api.transactions({ page: 0, pageSize: 100 })
    const items = resp?.items || resp || []
    // 补上账户名
    txs.value = items.map(tx => ({
      ...tx,
      accountName: app.accById(tx.accountId)?.name || '',
    }))
  } catch (err) {
    // 保留上一次成功加载的列表（如有），由模板区分「完整错误」与「部分数据」。
    error.value = err?.message || '加载失败'
  } finally {
    loading.value = false
  }
}

function clearSearch() {
  searchText.value = ''
}

function goNew() {
  router.push({ name: 'txForm', params: { id: 'new' } })
}

function txTypeLabel(type) {
  return { expense: '支出', income: '收入', transfer: '转账', buy: '买入', sell: '卖出', fx: '兑币' }[type] || type
}

function txOutflow(type) {
  return type === 'expense' || type === 'transfer' || type === 'buy'
}

onMounted(load)
</script>

<template>
  <div class="page" :aria-busy="loading">
    <header class="topbar">
      <button class="tb-back" aria-label="返回账户" title="返回账户"
        @click="router.push({ name: 'accounts' })">
        <van-icon name="arrow-left" :size="20" aria-hidden="true" />
      </button>
      <h1 class="tb-title">全部交易</h1>
    </header>

    <div class="search-bar" role="search">
      <van-icon name="search" :size="16" color="var(--c-text-muted)" aria-hidden="true" />
      <label class="sr-only" for="tx-search">搜索流水</label>
      <input id="tx-search" v-model="searchText" type="search" class="search-input"
             placeholder="搜索备注、账户或金额" autocomplete="off" />
      <button v-if="searchText" type="button" class="search-clear" aria-label="清除搜索" title="清除搜索"
        @click="clearSearch">×</button>
    </div>

    <!-- 首次加载：骨架；已有数据时只在顶部提示刷新中，不抹掉列表 -->
    <StatePanel v-if="loading && !txs.length" kind="loading" title="正在加载交易…"
      description="正在获取最近的流水记录。" />
    <!-- 与空态严格分开：错误说明原因并提供重试 -->
    <StatePanel v-else-if="error && !txs.length" kind="error" title="交易加载失败"
      :description="error" action-label="重试" secondary-label="返回账户"
      @action="load" @secondary="router.push({ name: 'accounts' })" />

    <template v-else>
      <!-- 刷新时保留旧列表，只做轻量提示 -->
      <StatePanel v-if="loading" kind="loading" compact title="正在刷新交易…" />
      <StatePanel v-else-if="error" kind="partial" title="部分数据未更新"
        description="这次刷新失败，下面是上次成功加载的流水。可以重试。" compact
        action-label="重试" @action="load" />

      <p class="tx-result-meta" role="status" aria-live="polite">
        共 {{ filteredTxs.length }} 笔<span v-if="searchText.trim()">（已按关键词筛选）</span>
      </p>

      <van-cell-group v-if="filteredTxs.length" inset>
        <van-cell v-for="tx in filteredTxs" :key="tx.id">
          <template #title>
            <span class="tx-name">{{ tx.note || txTypeLabel(tx.type) }}</span>
            <div class="tx-meta">
              {{ fmtMD(tx.date) }} · {{ tx.accountName }}
            </div>
          </template>
          <template #value>
            <span class="tx-amount" :class="txOutflow(tx.type) ? 'is-out' : 'is-in'">
              {{ txOutflow(tx.type) ? '-' : '+' }}
              {{ fmtBase(tx.amount, app.baseCurrency, app.currencies) }}
            </span>
          </template>
        </van-cell>
      </van-cell-group>

      <StatePanel v-else kind="empty" :title="emptyTitle" :description="emptyDesc"
        :action-label="searchText.trim() ? '清除搜索' : '记一笔'"
        secondary-label="返回账户"
        @action="searchText.trim() ? clearSearch() : goNew()"
        @secondary="router.push({ name: 'accounts' })" />
    </template>
  </div>
</template>

<style scoped>
.search-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 16px;
  padding: 4px 8px 4px 12px;
  background: var(--c-surface);
  border-radius: var(--r-pill);
  border: 1px solid var(--c-border);
}
.search-input {
  flex: 1;
  min-width: 0;
  height: 40px;
  border: none;
  background: transparent;
  font-size: 16px; /* ≥16px：iOS 聚焦不自动缩放 */
  color: var(--c-text);
  outline: none;
}
.search-bar:focus-within {
  border-color: var(--c-accent);
  box-shadow: var(--ring);
}
.search-clear {
  flex: none;
  width: 40px;
  height: 40px;
  display: grid;
  place-items: center;
  font-size: 22px;
  line-height: 1;
  color: var(--c-text-muted);
  background: transparent;
  border: 0;
  border-radius: var(--r-pill);
  cursor: pointer;
}
.search-clear:active { background: var(--c-surface-2); }
.search-clear:focus-visible { outline: 2px solid var(--c-accent); outline-offset: 2px; }
.tx-result-meta {
  margin: 0 16px 8px;
  font-size: var(--fs-sm);
  color: var(--c-text-muted);
}
.tx-name { font-weight: 600; color: var(--c-text); }
.tx-meta { margin-top: 2px; font-size: var(--fs-sm); color: var(--c-text-muted); }
.tx-amount { font-weight: 700; font-variant-numeric: tabular-nums; }
.tx-amount.is-out { color: var(--c-error); }
.tx-amount.is-in { color: var(--c-success); }
</style>
