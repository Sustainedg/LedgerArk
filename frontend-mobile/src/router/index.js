// AI生成
import { createRouter, createWebHashHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const routes = [
  { path: '/login', name: 'login', component: () => import('@/views/LoginView.vue') },
  { path: '/accounts', name: 'accounts', component: () => import('@/views/AccountsView.vue') },
  { path: '/account/:id', name: 'accountDetail', component: () => import('@/views/AccountDetailView.vue') },
  { path: '/group/:id/transactions', name: 'groupTransactions', component: () => import('@/views/GroupTransactionsView.vue') },
  { path: '/tx/:id', name: 'txForm', component: () => import('@/views/TxFormView.vue') },
  { path: '/transactions', name: 'allTransactions', component: () => import('@/views/AllTransactionsView.vue') },
  { path: '/reports', name: 'reports', component: () => import('@/views/ReportsView.vue') },
  { path: '/reports/:id', name: 'reportDetail', component: () => import('@/views/ReportDetailView.vue') },
  { path: '/settings', name: 'settings', component: () => import('@/views/SettingsView.vue') },
  { path: '/architecture', name: 'architecture', component: () => import('@/views/ArchitectureView.vue') },
  { path: '/', redirect: '/accounts' },
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
})

// 路由守卫：未登录 → 登录页
router.beforeEach((to) => {
  const auth = useAuthStore()
  if (!auth.isLoggedIn && to.name !== 'login') {
    return { name: 'login' }
  }
  if (auth.isLoggedIn && to.name === 'login') {
    return { name: 'accounts' }
  }
})

export default router