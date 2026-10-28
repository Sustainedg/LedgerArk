// AI生成
/* 认证 store — token / user 持久化在 localStorage，与桌面端共享 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'

export const useAuthStore = defineStore('auth', () => {
  const token = ref(localStorage.getItem('ledger_token') || '')
  const user = ref(null)
  try { user.value = JSON.parse(localStorage.getItem('ledger_user') || 'null') } catch { user.value = null }

  const isLoggedIn = computed(() => !!token.value)
  const defaultLedgerId = computed(() => user.value?.defaultLedgerId || '')

  function setAuth(t, u) {
    token.value = t
    user.value = u
    localStorage.setItem('ledger_token', t)
    localStorage.setItem('ledger_user', JSON.stringify(u))
  }

  function clearAuth() {
    token.value = ''
    user.value = null
    localStorage.removeItem('ledger_token')
    localStorage.removeItem('ledger_user')
  }

  return { token, user, isLoggedIn, defaultLedgerId, setAuth, clearAuth }
})