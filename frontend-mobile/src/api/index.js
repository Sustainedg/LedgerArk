// AI生成
/* 移动端 API 客户端 — 与桌面端同口径，同源 /api/** */
const BASE = import.meta.env.VITE_API_BASE || ''

class ApiError extends Error {
  constructor(message, status, path) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.path = path
  }
}

async function request(method, path, body) {
  const init = { method, headers: { Accept: 'application/json' } }
  const token = localStorage.getItem('ledger_token')
  if (token) init.headers.Authorization = `Bearer ${token}`
  if (body !== undefined && body !== null) {
    init.headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(body)
  }
  let resp
  try {
    resp = await fetch(BASE + path, init)
  } catch {
    throw new ApiError('无法连接后端服务', 0, path)
  }
  const text = await resp.text()
  let data = null
  if (text) { try { data = JSON.parse(text) } catch { data = text } }
  if (!resp.ok) {
    const detail = (data && (data.detail || data.message)) || resp.statusText || '请求失败'
    const msg = typeof detail === 'string' ? detail
      : Array.isArray(detail) ? detail.map(d => d.msg || JSON.stringify(d)).join('；') : JSON.stringify(detail)
    throw new ApiError(msg, resp.status, path)
  }
  return data
}

function qs(params) {
  if (!params) return ''
  const sp = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v === undefined || v === null || v === '') return
    sp.append(k, v)
  })
  const s = sp.toString()
  return s ? `?${s}` : ''
}

const get = (p, params) => request('GET', p + qs(params))
const post = (p, body) => request('POST', p, body ?? {})
const patch = (p, body) => request('PATCH', p, body ?? {})
const del = (p, body) => request('DELETE', p, body ?? undefined)

export const api = {
  ApiError,

  // ---- 认证 ----
  setupStatus: () => get('/api/auth/setup-status'),
  register: (u, p, n) => post('/api/auth/register', { username: u, password: p, displayName: n }),
  login: (u, p) => post('/api/auth/login', { username: u, password: p }),
  me: () => get('/api/auth/me'),

  // ---- 元信息 + 状态 ----
  meta: () => get('/api/meta'),
  /* 系统架构（设置 → 关于 → 系统架构）：清单固定五份；正文服务端渲染并消毒。 */
  architectureDocs: () => get('/api/meta/architecture'),
  architectureDoc: (id) => get(`/api/meta/architecture/${encodeURIComponent(id)}`),
  state: () => get('/api/state'),
  settings: () => get('/api/settings'),
  updateSettings: (body) => patch('/api/settings', body),

  // ---- 账本 ----
  ledgers: () => get('/api/ledgers'),
  setDefaultLedger: (id) => request('PUT', `/api/ledgers/default/${id}`),

  // ---- 账户 ----
  accounts: (params) => get('/api/accounts', params),
  accountOverview: (id) => get(`/api/accounts/${id}/overview`),
  createAccount: (body) => post('/api/accounts', body),
  updateAccount: (id, body) => patch(`/api/accounts/${id}`, body),
  deleteAccount: (id) => del(`/api/accounts/${id}`),

  // ---- 分组 ----
  groups: () => get('/api/groups'),
  createGroup: (body) => post('/api/groups', body),
  updateGroup: (id, body) => patch(`/api/groups/${id}`, body),
  deleteGroup: (id) => del(`/api/groups/${id}`),

  // ---- 流水 ----
  transactions: (params) => get('/api/transactions', params),
  createTransaction: (body) => post('/api/transactions', body),
  updateTransaction: (id, body) => patch(`/api/transactions/${id}`, body),
  deleteTransaction: (id) => del(`/api/transactions/${id}`),

  // ---- 报表 ----
  reports: () => get('/api/reports'),
  reportsWidgetData: (body) => post('/api/reports/widget_data', body),

  // ---- 模块 ----
  modules: () => get('/api/modules'),
}