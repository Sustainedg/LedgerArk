<!-- AI生成 — 系统架构只读页（设置 → 关于 → 系统架构） -->
<script setup>
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { showFailToast } from 'vant'
import { api } from '@/api'

const router = useRouter()

const docs = ref([])
const active = ref('overview')
const detail = ref(null)
const loading = ref(false)
const listLoading = ref(false)
const listError = ref('')
let gen = 0

const STATUS_LABEL = {
  available: '可用',
  missing: '暂缺',
  unavailable: '不可用',
  too_large: '过大',
}

function goBack() {
  // 优先真实后退，避免「返回」再 push 一条设置页历史：
  // 否则浏览器后退又会回到架构页（docs/架构/system-architecture.md §14）。
  if (window.history.state && window.history.state.back) {
    router.back()
  } else {
    router.push({ name: 'settings' })
  }
}

async function loadList() {
  listLoading.value = true
  listError.value = ''
  try {
    const resp = await api.architectureDocs()
    docs.value = resp?.documents || []
    if (!docs.value.some(d => d.id === active.value)) {
      active.value = docs.value[0]?.id || 'overview'
    }
  } catch (err) {
    listError.value = err?.message || '架构文档清单加载失败'
    showFailToast(listError.value)
  } finally {
    listLoading.value = false
  }
}

async function loadDoc(id) {
  const my = ++gen
  loading.value = true
  detail.value = null
  try {
    const resp = await api.architectureDoc(id)
    if (my === gen) detail.value = resp
  } catch (err) {
    if (my === gen) {
      detail.value = {
        id, title: '系统架构', kind: 'markdown', status: 'unavailable',
        html: null, outline: [], message: err?.message || '该文档暂不可用',
      }
    }
  } finally {
    if (my === gen) loading.value = false
  }
}

async function selectDoc(id) {
  if (id === active.value) return
  active.value = id
  await loadDoc(id)
}

function jump(anchor) {
  const el = document.getElementById(anchor)
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

async function retry() {
  await loadList()
  if (!listError.value) await loadDoc(active.value)
}

onMounted(async () => {
  await loadList()
  if (!listError.value) await loadDoc(active.value)
})
</script>

<template>
  <div class="page arch-page">
    <header class="topbar">
      <button class="tb-back" aria-label="返回设置" @click="goBack">
        <van-icon name="arrow-left" :size="20" />
      </button>
      <h1 class="tb-title">系统架构</h1>
    </header>

    <div class="arch-intro">
      内容直接来自 <code>docs/架构/</code>，文档更新后刷新即最新。只读展示。
    </div>

    <div v-if="listError" class="arch-error">
      <p>{{ listError }}</p>
      <van-button size="small" type="primary" @click="retry">重试</van-button>
    </div>

    <template v-else>
      <div class="arch-tabs" role="tablist">
        <button v-for="d in docs" :key="d.id" type="button"
          :class="{ active: d.id === active }" @click="selectDoc(d.id)">
          {{ d.title }}
          <span v-if="d.status !== 'available'" class="arch-badge">{{
            STATUS_LABEL[d.status] || d.status }}</span>
        </button>
      </div>

      <div v-if="listLoading" class="arch-empty">加载中…</div>
      <div v-else-if="loading" class="arch-empty">加载中…</div>
      <div v-else-if="detail && detail.status !== 'available'" class="arch-error">
        <span class="arch-badge">{{ STATUS_LABEL[detail.status] || detail.status }}</span>
        <p>{{ detail.message || '该文档暂不可用' }}</p>
      </div>
      <div v-else-if="detail" class="arch-body">
        <div class="arch-head">
          <h2>{{ detail.title }}</h2>
          <span class="arch-badge ok">可用</span>
        </div>

        <template v-if="detail.kind === 'markdown'">
          <nav v-if="(detail.outline || []).length" class="arch-outline" aria-label="文档目录">
            <div class="arch-outline-title">目录</div>
            <button v-for="item in detail.outline.filter(i => i.level <= 3)"
              :key="item.anchor" type="button" class="arch-outline-item"
              :style="{ paddingLeft: Math.max(0, (item.level - 2) * 10) + 'px' }"
              @click="jump(item.anchor)">{{ item.text || '（无标题）' }}</button>
          </nav>
          <div class="arch-md" v-html="detail.html || ''"></div>
        </template>

        <template v-else>
          <div class="arch-frame-wrap">
            <iframe class="arch-frame" title="可视化架构图" sandbox=""
              referrerpolicy="no-referrer" loading="lazy"
              :srcdoc="detail.html || ''"></iframe>
          </div>
        </template>
      </div>
    </template>
  </div>
</template>

<style scoped>
.arch-page { padding-bottom: calc(24px + var(--safe-bottom)); }
.arch-intro { padding: 12px 16px 0; font-size: 12.5px; color: var(--muted); line-height: 1.7; }
.arch-intro code { background: var(--panel-2); padding: 1px 4px; border-radius: 4px; }
.arch-tabs { display: flex; gap: 6px; overflow-x: auto; padding: 12px 16px; -webkit-overflow-scrolling: touch; }
.arch-tabs button { flex: 0 0 auto; border: 1px solid var(--border); background: var(--panel);
  color: var(--text); border-radius: 999px; padding: 7px 12px; font-size: 13px; font-weight: 600; }
.arch-tabs button.active { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); }
.arch-badge { display: inline-block; margin-left: 4px; padding: 1px 6px; border-radius: 8px;
  background: #fef3c7; color: #b45309; font-size: 10.5px; font-weight: 600; }
.arch-badge.ok { background: var(--accent-soft); color: var(--accent); }
.arch-body { margin: 0 12px; background: var(--panel); border: 1px solid var(--border);
  border-radius: var(--radius); padding: 14px; overflow: hidden; }
.arch-head { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }
.arch-head h2 { font-size: 16px; font-weight: 700; }
.arch-empty, .arch-error { padding: 40px 20px; text-align: center; color: var(--muted); font-size: 14px; }
.arch-outline { border-bottom: 1px solid var(--border); padding-bottom: 10px; margin-bottom: 12px; }
.arch-outline-title { font-size: 11.5px; font-weight: 700; color: var(--muted); margin-bottom: 4px; }
.arch-outline-item { display: block; width: 100%; text-align: left; background: none; border: 0;
  color: var(--text); opacity: .8; font-size: 12.5px; line-height: 1.7; padding: 4px 2px; }
.arch-frame-wrap { width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch;
  border: 1px solid var(--border); border-radius: 8px; }
.arch-frame { display: block; width: 100%; min-width: 720px; height: 70vh; min-height: 360px;
  border: 0; background: #fff; }
.arch-md { font-size: 13.5px; line-height: 1.7; overflow-wrap: anywhere; }
.arch-md :deep(h1), .arch-md :deep(h2), .arch-md :deep(h3),
.arch-md :deep(h4), .arch-md :deep(h5), .arch-md :deep(h6) {
  font-weight: 700; margin: 16px 0 8px; line-height: 1.4; scroll-margin-top: 64px;
}
.arch-md :deep(h1) { font-size: 20px; }
.arch-md :deep(h2) { font-size: 17px; }
.arch-md :deep(h3) { font-size: 15.5px; }
.arch-md :deep(h4), .arch-md :deep(h5), .arch-md :deep(h6) { font-size: 14px; }
.arch-md :deep(p) { margin: 8px 0; }
.arch-md :deep(ul), .arch-md :deep(ol) { padding-left: 20px; margin: 8px 0; }
.arch-md :deep(li) { margin: 3px 0; }
.arch-md :deep(blockquote) { margin: 10px 0; padding: 6px 10px; border-left: 3px solid var(--border);
  color: var(--muted); background: var(--panel-2); }
.arch-md :deep(pre) { margin: 10px 0; padding: 10px; background: var(--panel-2);
  border: 1px solid var(--border); border-radius: 8px; overflow-x: auto; font-size: 12px; }
.arch-md :deep(code) { padding: 1px 4px; background: var(--panel-2); border-radius: 4px; font-size: 12px; }
.arch-md :deep(pre code) { padding: 0; background: none; }
.arch-md :deep(table) { width: 100%; border-collapse: collapse; margin: 10px 0; font-size: 12px;
  display: block; overflow-x: auto; }
.arch-md :deep(th), .arch-md :deep(td) { border: 1px solid var(--border); padding: 5px 7px;
  text-align: left; vertical-align: top; }
.arch-md :deep(th) { background: var(--panel-2); font-weight: 600; }
.arch-md :deep(a) { color: var(--accent); text-decoration: underline; }
.arch-md :deep(.md-link-disabled), .arch-md :deep(.md-image-disabled) {
  color: var(--muted); text-decoration: underline dotted;
}
</style>
