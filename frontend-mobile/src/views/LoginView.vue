<!-- AI生成 — 登录 / 初始化页 -->
<script setup>
import { ref, onMounted, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { showFailToast, showSuccessToast } from 'vant'
import { useAuthStore } from '@/stores/auth'
import { useAppStore } from '@/stores/app'
import { api } from '@/api'

const router = useRouter()
const auth = useAuthStore()
const app = useAppStore()

const mode = ref('login') // 'login' | 'setup'
const username = ref('')
const password = ref('')
const displayName = ref('')
const showPassword = ref(false)
const loading = ref(false)
const formError = ref('')
const invalidFields = ref([])
const usernameInput = ref(null)
const passwordInput = ref(null)

onMounted(async () => {
  /* 登录页拿不到后端用户设置，主题按「上次选择 → 系统偏好」兜底，
     避免深色用户首屏闪一块纯白（与桌面端 auth-view.js 同策略）。
     SettingsView 登录后会读后端设置接管 data-theme，两者互不干扰。 */
  const html = document.documentElement
  if (!html.getAttribute('data-theme')) {
    let theme = ''
    try { theme = localStorage.getItem('ledger_auth_theme') || '' } catch { /* 隐私模式 */ }
    if (theme !== 'light' && theme !== 'dark') {
      theme = window.matchMedia?.('(prefers-color-scheme: dark)')?.matches ? 'dark' : 'light'
    }
    html.setAttribute('data-theme', theme)
  }

  try {
    const status = await api.setupStatus()
    if (status.needsSetup) mode.value = 'setup'
  } catch { /* 后端没起 */ }
})

function clearError() {
  formError.value = ''
  invalidFields.value = []
}

async function submit() {
  if (loading.value) return
  clearError()
  const missing = []
  if (!username.value.trim()) missing.push('username')
  if (!password.value) missing.push('password')
  if (missing.length) {
    invalidFields.value = missing
    formError.value = '请输入用户名和密码'
    await nextTick()
    ;(missing[0] === 'username' ? usernameInput.value : passwordInput.value)?.focus()
    return
  }

  loading.value = true
  try {
    if (mode.value === 'setup') {
      await api.register(username.value.trim(), password.value, displayName.value.trim() || username.value.trim())
    }
    const { token, user } = await api.login(username.value.trim(), password.value)
    auth.setAuth(token, user)
    await app.loadMeta()
    await app.loadState()
    showSuccessToast('登录成功')
    router.push({ name: 'accounts' })
  } catch (err) {
    /* 登录失败原因就近留在表单里：Vant toast 会消失，回看时只剩空表单。
       role=alert 由模板上的 #auth-error 承担，读屏会立即播报。 */
    formError.value = err?.message || '登录失败，请稍后重试'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="auth-page">
    <div class="auth-glow" aria-hidden="true"></div>

    <form class="auth-card" novalidate :aria-busy="loading" @submit.prevent="submit">
      <header class="auth-brand">
        <div class="auth-logo"></div>
        <h1 class="auth-title">{{ mode === 'setup' ? '初始化 LedgerArk' : 'LedgerArk' }}</h1>
        <p class="auth-sub">
          {{ mode === 'setup' ? '首次使用 · 创建管理员账户' : '多币种 · 分期 · 对账' }}
        </p>
      </header>

      <div class="auth-fields">
        <div class="auth-field">
          <label class="auth-label" for="auth-username">用户名</label>
          <input id="auth-username" ref="usernameInput" v-model="username" class="auth-input" type="text" name="username"
                 autocomplete="username" autocapitalize="off" autocorrect="off" spellcheck="false"
                 placeholder="请输入用户名" :disabled="loading" :aria-invalid="invalidFields.includes('username')"
                 aria-describedby="auth-error" @input="clearError">
        </div>

        <div v-if="mode === 'setup'" class="auth-field">
          <label class="auth-label" for="auth-display-name">
            显示名称<span class="auth-optional">可选</span>
          </label>
          <input id="auth-display-name" v-model="displayName" class="auth-input" type="text" name="displayName"
                 autocomplete="nickname" placeholder="留空则用用户名" :disabled="loading">
        </div>

        <div class="auth-field">
          <label class="auth-label" for="auth-password">密码</label>
          <div class="auth-pw">
            <input id="auth-password" ref="passwordInput" v-model="password" class="auth-input"
                   :type="showPassword ? 'text' : 'password'" name="password"
                   :autocomplete="mode === 'setup' ? 'new-password' : 'current-password'"
                   placeholder="请输入密码" :disabled="loading" :aria-invalid="invalidFields.includes('password')"
                   aria-describedby="auth-error" @input="clearError">
            <button type="button" class="auth-pw-toggle" :class="{ shown: showPassword }"
                    :aria-label="showPassword ? '隐藏密码' : '显示密码'"
                    :title="showPassword ? '隐藏密码' : '显示密码'" :disabled="loading"
                    @click="showPassword = !showPassword">
              <svg class="ico-eye" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
              <svg class="ico-eye-off" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>
            </button>
          </div>
        </div>
      </div>

      <div v-if="formError" id="auth-error" class="auth-alert" role="alert" aria-live="assertive">
        {{ formError }}
      </div>
      <div v-else id="auth-error" class="sr-only" aria-live="polite"></div>

      <button type="submit" class="auth-submit" :disabled="loading" :aria-busy="loading">
        <span v-if="loading" class="auth-spinner" aria-hidden="true"></span>
        {{ loading ? (mode === 'setup' ? '创建中…' : '登录中…') : (mode === 'setup' ? '创建管理员' : '登录') }}
      </button>
    </form>
  </div>
</template>

<style scoped>
/* 整页：卡片、输入框、按钮全部对齐到同一条内边距，避免「输入框缩进、按钮通栏」的割裂感 */
.auth-page {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  min-height: 100dvh;
  padding: calc(28px + var(--safe-top)) 20px calc(28px + var(--safe-bottom));
  background: var(--bg);
  overflow-y: auto;
}
/* 顶部品牌色柔光：让居中卡片不再「浮」在纯灰底上 */
.auth-glow {
  position: fixed;
  top: -160px;
  left: 50%;
  width: min(440px, 120vw);
  height: 440px;
  transform: translateX(-50%);
  background: radial-gradient(closest-side, var(--accent), transparent 72%);
  opacity: .16;
  pointer-events: none;
  z-index: 0;
}
.auth-card {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  width: 100%;
  max-width: 360px;
  margin: auto;
  padding: 28px 24px 26px;
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: 24px;
  box-shadow: 0 18px 40px -22px rgba(15, 23, 42, .5), 0 2px 10px -6px rgba(15, 23, 42, .16);
}

.auth-brand { text-align: center; margin-bottom: 24px; }
.auth-logo {
  width: 60px;
  height: 60px;
  margin: 0 auto 14px;
  position: relative;
  border-radius: 18px;
  background: linear-gradient(135deg, var(--accent), #7c3aed);
  box-shadow: 0 12px 24px -12px var(--accent), inset 0 1px 0 rgba(255, 255, 255, .3);
}
.auth-logo::before {
  content: "";
  position: absolute;
  inset: 8px;
  background: url("data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Cpath d='M20 68 L50 56 L80 68 L80 74 L20 74 Z' fill='%23fff' fill-opacity='.92'/%3E%3Cpath d='M50 56 L50 74' stroke='%23fff' stroke-opacity='.3' stroke-width='1.2'/%3E%3Cpath d='M20 68 L50 60 L50 74 L20 74 Z' fill='%23000' fill-opacity='.06'/%3E%3Cpath d='M80 68 L50 60 L50 74 L80 74 Z' fill='%23000' fill-opacity='.06'/%3E%3Cg stroke='%23fff' stroke-opacity='.35' stroke-width='1' stroke-linecap='round'%3E%3Cline x1='27' y1='66' x2='45' y2='63'/%3E%3Cline x1='27' y1='69' x2='45' y2='66'/%3E%3Cline x1='55' y1='63' x2='73' y2='66'/%3E%3Cline x1='55' y1='66' x2='73' y2='69'/%3E%3C/g%3E%3Ccircle cx='50' cy='36' r='13' fill='%23ffd97e'/%3E%3Ccircle cx='50' cy='36' r='13' fill='none' stroke='%23fff' stroke-opacity='.5' stroke-width='.6'/%3E%3Ctext x='50' y='36' text-anchor='middle' dominant-baseline='central' font-family='sans-serif' font-size='13' font-weight='700' fill='%237e51e8'%3E%C2%A5%3C/text%3E%3Cellipse cx='46' cy='32' rx='4' ry='2.5' fill='%23fff' fill-opacity='.35'/%3E%3C/svg%3E") center/contain no-repeat;
}
.auth-logo::after {
  content: "";
  position: absolute;
  inset: 1px;
  border-radius: 17px;
  background: radial-gradient(circle at 30% 20%, rgba(255, 255, 255, .4), transparent 60%);
  pointer-events: none;
}
.auth-title { font-size: 21px; line-height: 1.25; font-weight: 700; letter-spacing: .01em; }
.auth-sub { margin-top: 6px; font-size: 13px; color: var(--text); opacity: .68; }

.auth-fields { display: flex; flex-direction: column; gap: 16px; }
.auth-field { display: flex; flex-direction: column; gap: 7px; }
.auth-label {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
}
.auth-optional { font-weight: 500; font-size: 12px; color: var(--text); opacity: .68; }
.auth-input {
  width: 100%;
  height: 48px;
  padding: 0 14px;
  font-size: 16px; /* ≥16px：iOS 聚焦不触发自动缩放 */
  font-family: inherit;
  color: var(--text);
  background: var(--panel-2);
  border: 1px solid var(--border);
  border-radius: 12px;
  outline: none;
  -webkit-appearance: none;
  transition: background-color .16s, border-color .16s, box-shadow .16s;
}
.auth-input::placeholder { color: var(--muted); opacity: 1; }
/* 占位符比正文浅、又比原本的浅灰可读：70% 正文色 ≈ 5.4:1（浅色） */
@supports (color: color-mix(in srgb, black 50%, white)) {
  .auth-input::placeholder { color: color-mix(in srgb, var(--text) 70%, var(--panel-2)); }
}
.auth-input:focus {
  background: var(--panel);
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-soft);
}

.auth-pw { position: relative; display: flex; }
.auth-pw .auth-input { padding-right: 52px; }
.auth-pw-toggle {
  position: absolute;
  top: 2px;
  right: 2px;
  width: 44px;
  height: 44px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--muted);
  background: transparent;
  border: 0;
  border-radius: 10px;
  cursor: pointer;
  transition: color .16s, background-color .16s;
}
.auth-pw-toggle:active { background: var(--accent-soft); }
.auth-pw-toggle.shown { color: var(--accent); }
.auth-pw-toggle svg { width: 20px; height: 20px; }
.auth-pw-toggle .ico-eye-off { display: none; }
.auth-pw-toggle.shown .ico-eye { display: none; }
.auth-pw-toggle.shown .ico-eye-off { display: block; }

.auth-alert {
  margin: 2px 0 14px;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.55;
  color: var(--c-error);
  background: var(--c-error-soft);
  border: 1px solid var(--c-error);
  border-radius: var(--r-sm);
}
.auth-input:disabled { opacity: .7; cursor: not-allowed; }
.auth-submit {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  width: 100%;
  height: 50px;
  margin-top: 22px;
  font-size: 16px;
  font-weight: 600;
  font-family: inherit;
  color: #fff;
  background: linear-gradient(135deg, var(--accent), #7c3aed);
  border: 0;
  border-radius: 14px;
  cursor: pointer;
  box-shadow: 0 12px 22px -12px var(--accent);
  transition: transform .12s, opacity .16s, box-shadow .16s;
}
.auth-submit:active:not(:disabled) { transform: scale(.98); }
.auth-submit:disabled { opacity: .72; cursor: default; }
.auth-spinner {
  width: 16px;
  height: 16px;
  border: 2px solid rgba(255, 255, 255, .45);
  border-top-color: #fff;
  border-radius: 50%;
  animation: authSpin .7s linear infinite;
}
@keyframes authSpin { to { transform: rotate(360deg); } }

/* 深色底下柔和阴影不可见，改为更亮的边框勾勒卡片 */
:global([data-theme="dark"]) .auth-card {
  border-color: rgba(148, 163, 184, .22);
  box-shadow: 0 18px 40px -24px rgba(0, 0, 0, .8);
}
:global([data-theme="dark"]) .auth-glow { opacity: .22; }

@media (prefers-reduced-motion: reduce) {
  .auth-submit { transition: none; }
  .auth-spinner { animation-duration: 1.4s; }
}
</style>
