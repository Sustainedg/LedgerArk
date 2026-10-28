<!-- AI生成 — 账本切换器：底部弹出 sheet，只显示个人账本，3 秒切换动画 -->
<script setup>
import { ref, watch } from 'vue'
import { showSuccessToast, showFailToast } from 'vant'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'

const props = defineProps({ show: Boolean })
const emit = defineEmits(['update:show'])

const app = useAppStore()
const auth = useAuthStore()

const switching = ref(false)
const switchText = ref('')

function onSelect(id) {
  if (id === auth.defaultLedgerId) {
    emit('update:show', false)
    return
  }
  emit('update:show', false)

  const target = app.ledgers.find(l => l.id === id)
  switching.value = true
  switchText.value = `正在切换到《${target?.name || '账本'}》`

  ;(async () => {
    try {
      await app.switchLedger(id)
      await new Promise(r => setTimeout(r, 3000))
      switching.value = false
      showSuccessToast(`已切换到《${target?.name || '账本'}》`)
    } catch (err) {
      switching.value = false
      showFailToast(err?.message || '切换失败')
    }
  })()
}
</script>

<template>
  <!-- 切换过渡动画 -->
  <div v-if="switching" class="ledger-transition-overlay">
    <div class="lt-spinner"></div>
    <div class="lt-text">{{ switchText }}</div>
  </div>

  <!-- 账本选择 sheet -->
  <van-action-sheet
    :show="show"
    title="选择账本"
    @close="emit('update:show', false)"
  >
    <div style="padding: 8px 0 calc(8px + var(--safe-bottom));">
      <van-cell
        v-for="l in app.personalLedgers"
        :key="l.id"
        @click="onSelect(l.id)"
        clickable
      >
        <template #title>
          <span :style="{ fontWeight: l.id === auth.defaultLedgerId ? 600 : 400 }">
            {{ l.name }}
          </span>
        </template>
        <template #value>
          <van-icon v-if="l.id === auth.defaultLedgerId" name="success" color="var(--accent)" />
        </template>
      </van-cell>
    </div>
  </van-action-sheet>
</template>