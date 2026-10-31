<!-- AI生成 — 添加账户弹窗 -->
<script setup>
import { ref, watch, computed } from 'vue'
import { useAppStore } from '@/stores/app'

const props = defineProps({ show: Boolean })
const emit = defineEmits(['update:show', 'save'])

const app = useAppStore()

const name = ref('')
const code = ref('')
const currency = ref('CNY')
const groupId = ref('')
const accType = ref('wallet')

const ACC_TYPES = [
  { value: 'wallet', label: '钱包' },
  { value: 'cash', label: '现金' },
  { value: 'debit', label: '储蓄卡' },
  { value: 'credit', label: '信用卡' },
  { value: 'invest', label: '投资' },
  { value: 'loan', label: '贷款' },
]

const currencies = computed(() => app.currencies)

watch(() => props.show, (v) => {
  if (v) {
    name.value = ''
    code.value = ''
    currency.value = app.baseCurrency || 'CNY'
    groupId.value = app.groups[0]?.id || ''
    accType.value = 'wallet'
  }
})

function onSave() {
  if (!name.value.trim()) return
  emit('save', {
    name: name.value.trim(),
    code: code.value.trim(),
    currency: currency.value,
    groupId: groupId.value || null,
    type: accType.value,
    nature: ['credit', 'loan'].includes(accType.value) ? 'liability' : 'asset',
  })
  emit('update:show', false)
}
</script>

<template>
  <van-dialog
    :show="show"
    title="添加账户"
    show-cancel-button
    @cancel="emit('update:show', false)"
    @confirm="onSave"
  >
    <div style="padding: 16px;">
      <van-field v-model="name" label="名称" placeholder="账户名称" />
      <van-field v-model="code" label="编码" placeholder="科目编码（如 1001）" />
      <van-field label="类型">
        <template #input>
          <select v-model="accType" class="van-select">
            <option v-for="t in ACC_TYPES" :key="t.value" :value="t.value">{{ t.label }}</option>
          </select>
        </template>
      </van-field>
      <van-field label="币种">
        <template #input>
          <select v-model="currency" class="van-select">
            <option v-for="c in currencies" :key="c.code" :value="c.code">{{ c.code }} · {{ c.name }}</option>
          </select>
        </template>
      </van-field>
      <van-field label="分组">
        <template #input>
          <select v-model="groupId" class="van-select">
            <option value="">未分组</option>
            <option v-for="g in app.groups" :key="g.id" :value="g.id">{{ g.name }}</option>
          </select>
        </template>
      </van-field>
    </div>
  </van-dialog>
</template>

<style scoped>
.van-select { border: none; background: transparent; width: 100%; color: var(--text); }
</style>