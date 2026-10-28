// AI生成
/* 应用 store — 后端快照 DB / META / LEDGERS / SETTINGS */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { api } from '@/api'
import { useAuthStore } from './auth'

export const useAppStore = defineStore('app', () => {
  const db = ref(null)
  const meta = ref(null)
  const ledgers = ref([])
  const settings = ref(null)
  const loading = ref(false)

  const personalLedgers = computed(() => ledgers.value.filter(l => l.kind === 'personal'))
  const ledgerKind = computed(() => meta.value?.ledgerKind || 'personal')
  const baseCurrency = computed(() => db.value?.settings?.baseCurrency || 'CNY')
  const currencies = computed(() => db.value?.currencies || [])
  const groups = computed(() => db.value?.groups || [])
  const netWorth = computed(() => db.value?.netWorth?.net ?? 0)
  const totalAssets = computed(() => db.value?.netWorth?.assets ?? 0)
  const totalLiabilities = computed(() => db.value?.netWorth?.liab ?? 0)

  function moduleEnabled(name) {
    return !!(meta.value?.modules ? meta.value.modules[name] : true)
  }

  function accById(id) {
    return (db.value?.accounts || []).find(a => a.id === id)
  }

  async function loadState() {
    const [snapshot, ledgersResp, settingsResp] = await Promise.all([
      api.state(),
      api.ledgers().catch(() => null),
      api.settings().catch(() => null),
    ])
    db.value = snapshot
    ledgers.value = ledgersResp?.ledgers || []
    settings.value = settingsResp
  }

  async function loadMeta() {
    try { meta.value = await api.meta() } catch { /* 保持旧目录 */ }
  }

  async function switchLedger(id) {
    await api.setDefaultLedger(id)
    const user = await api.me()
    const auth = useAuthStore()
    auth.setAuth(auth.token, user)
    await loadMeta()
    await loadState()
  }

  return {
    db, meta, ledgers, settings, loading,
    personalLedgers, ledgerKind, baseCurrency, currencies, groups, netWorth, totalAssets, totalLiabilities,
    moduleEnabled, accById,
    loadState, loadMeta, switchLedger,
  }
})