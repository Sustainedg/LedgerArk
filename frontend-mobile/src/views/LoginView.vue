<!-- AI生成 — 登录 / 初始化页 -->
<script setup>
import { ref, onMounted } from 'vue'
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
const loading = ref(false)

onMounted(async () => {
  try {
    const status = await api.setupStatus()
    if (status.needsSetup) mode.value = 'setup'
  } catch { /* 后端没起 */ }
})

async function submit() {
  if (!username.value || !password.value) {
    showFailToast('请输入用户名和密码')
    return
  }
  loading.value = true
  try {
    if (mode.value === 'setup') {
      await api.register(username.value, password.value, displayName.value || username.value)
    }
    const { token, user } = await api.login(username.value, password.value)
    auth.setAuth(token, user)
    await app.loadMeta()
    await app.loadState()
    showSuccessToast('登录成功')
    router.push({ name: 'accounts' })
  } catch (err) {
    showFailToast(err?.message || '登录失败')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="auth-page">
    <div class="auth-card">
      <div class="auth-logo">记</div>
      <h1>{{ mode === 'setup' ? '初始化 LedgerArk' : 'LedgerArk' }}</h1>
      <van-cell-group inset>
        <van-field v-model="username" label="用户名" placeholder="请输入用户名" />
        <van-field v-if="mode === 'setup'" v-model="displayName" label="显示名称" placeholder="可选" />
        <van-field v-model="password" type="password" label="密码" placeholder="请输入密码"
          @keyup.enter="submit" />
      </van-cell-group>
      <van-button type="primary" block :loading="loading" @click="submit" style="margin-top: 16px;">
        {{ mode === 'setup' ? '创建管理员' : '登录' }}
      </van-button>
    </div>
  </div>
</template>

<style scoped>
.auth-page {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  min-height: 100dvh;
  padding: 24px;
  background: var(--bg);
}
.auth-card {
  background: var(--panel);
  border-radius: 20px;
  padding: 32px 0;
  width: 100%;
  max-width: 340px;
  box-shadow: 0 4px 24px rgba(0,0,0,.08);
}
.auth-logo {
  width: 56px; height: 56px;
  border-radius: 16px;
  background: linear-gradient(135deg, var(--accent), #7c3aed);
  color: #fff;
  font-size: 28px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  margin: 0 auto 8px;
}
.auth-card h1 { text-align: center; font-size: 22px; margin-bottom: 20px; }
</style>