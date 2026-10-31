<!-- AI生成 — 记一笔表单：支出/收入/转账 -->
<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { showFailToast, showSuccessToast, showConfirmDialog } from 'vant'
import { useAppStore } from '@/stores/app'
import { api } from '@/api'
import { todayStr } from '@/utils/format'

const route = useRoute()
const router = useRouter()
const app = useAppStore()

const isEdit = computed(() => route.params.id && route.params.id !== 'new')
const presetAccountId = computed(() => route.query.accountId || '')

const txType = ref('expense')
const amount = ref('')
const accountId = ref('')
const toAccountId = ref('')
const category = ref('')
const date = ref(todayStr())
const note = ref('')
const saving = ref(false)

const fundingAccounts = computed(() =>
  (app.db?.accounts || []).filter(a => !a.isSystem && !a.archived)
)

const categoryOptions = computed(() => {
  const nature = txType.value === 'expense' ? 'expense' : 'income'
  return (app.db?.accounts || []).filter(a =>
    !a.isSystem && !a.archived && (a.type === nature || a.nature === nature)
  )
})

const currentAcc = computed(() => app.accById(accountId.value))
const currencyLabel = computed(() => currentAcc.value?.currency || 'CNY')

const typeTabs = [
  { key: 'expense', label: '支出' },
  { key: 'income', label: '收入' },
  { key: 'transfer', label: '转账' },
]

function goBack() {
  router.push(presetAccountId.value
    ? { name: 'accountDetail', params: { id: presetAccountId.value } }
    : { name: 'accounts' })
}

async function save() {
  const amt = Number(amount.value) || 0
  if (!amt || amt <= 0) { showFailToast('请输入金额'); return }
  if (!accountId.value) { showFailToast('请选择账户'); return }

  const body = {
    type: txType.value,
    accountId: accountId.value,
    amount: amt,
    currency: currentAcc.value?.currency || 'CNY',
    date: date.value,
    note: note.value,
  }
  if (txType.value === 'transfer') {
    if (!toAccountId.value) { showFailToast('请选择转入账户'); return }
    if (toAccountId.value === accountId.value) { showFailToast('转入账户不能相同'); return }
    body.toAccountId = toAccountId.value
  } else {
    if (category.value) body.category = category.value
  }

  saving.value = true
  try {
    if (isEdit.value) {
      await api.updateTransaction(route.params.id, body)
      showSuccessToast('已保存')
    } else {
      await api.createTransaction(body)
      showSuccessToast('已记账')
    }
    goBack()
  } catch (err) {
    showFailToast(err?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function del() {
  showConfirmDialog({ title: '确认删除', message: '确认删除这笔流水？' })
    .then(async () => {
      try {
        await api.deleteTransaction(route.params.id)
        showSuccessToast('已删除')
        goBack()
      } catch (err) {
        showFailToast(err?.message || '删除失败')
      }
    })
    .catch(() => {})
}

onMounted(() => {
  accountId.value = presetAccountId.value || fundingAccounts.value[0]?.id || ''
})
</script>

<template>
  <div class="page">
    <header class="topbar">
      <button class="tb-back" @click="goBack">
        <van-icon name="arrow-left" :size="20" />
      </button>
      <h1 class="tb-title">{{ isEdit ? '编辑流水' : '记一笔' }}</h1>
    </header>

    <div style="padding: 16px;">
      <!-- 类型选择 -->
      <van-tabs v-model:active="txType" shrink>
        <van-tab v-for="t in typeTabs" :key="t.key" :name="t.key" :title="t.label" />
      </van-tabs>

      <!-- 金额 -->
      <div class="amount-row">
        <input v-model="amount" type="number" placeholder="0.00" step="0.01" inputmode="decimal"
          class="amount-input" />
        <span class="amount-currency">{{ currencyLabel }}</span>
      </div>

      <!-- 表单 -->
      <van-cell-group inset>
        <van-field label="账户">
          <template #input>
            <select v-model="accountId" class="van-select">
              <option v-for="a in fundingAccounts" :key="a.id" :value="a.id">
                {{ a.code ? a.code + ' ' : '' }}{{ a.name }} · {{ a.currency }}
              </option>
            </select>
          </template>
        </van-field>

        <van-field v-if="txType === 'transfer'" label="转入账户">
          <template #input>
            <select v-model="toAccountId" class="van-select">
              <option v-for="a in fundingAccounts" :key="a.id" :value="a.id">
                {{ a.code ? a.code + ' ' : '' }}{{ a.name }} · {{ a.currency }}
              </option>
            </select>
          </template>
        </van-field>

        <van-field v-if="txType !== 'transfer'" label="分类">
          <template #input>
            <select v-model="category" class="van-select">
              <option v-for="c in categoryOptions" :key="c.id" :value="c.id">{{ c.name }}</option>
            </select>
          </template>
        </van-field>

        <van-field v-model="date" label="日期" type="date" />
        <van-field v-model="note" label="备注" placeholder="写点什么…" />
      </van-cell-group>

      <!-- 操作栏 -->
      <div style="margin-top: 16px; display: flex; gap: 8px;">
        <van-button v-if="isEdit" type="danger" @click="del">删除</van-button>
        <van-button @click="goBack">取消</van-button>
        <van-button type="primary" :loading="saving" @click="save" style="flex: 1;">保存</van-button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.amount-row {
  display: flex;
  align-items: baseline;
  gap: 8px;
  background: var(--panel);
  border-radius: var(--radius);
  padding: 16px 18px;
  margin: 12px 0;
}
.amount-input {
  flex: 1;
  font-size: 28px;
  font-weight: 700;
  border: none;
  background: transparent;
  font-variant-numeric: tabular-nums;
  color: var(--text);
}
.amount-currency { font-size: 16px; color: var(--muted); }
.van-select { border: none; background: transparent; width: 100%; color: var(--text); }
</style>