# AI 编码规范（LedgerArk 移动端）

> 本规范面向在 `frontend-mobile/` 工作的 AI 编码代理。移动端是**独立于桌面端的全前端**，
> 技术栈为 Vue 3 + Vite + Vant 4，与桌面端（原生 ESM 零构建）互不影响。
>
> 项目速览：LedgerArk 移动端是个人账本的 app 化体验，底部三栏 tab（账户 / 报表 / 设置），
> 暂不支持企业账本。后端 API 与桌面端共用同一套 `/api/**`，同源部署在 `/m/` 路径下。

---

## 〇、总原则

1. **移动端是独立代码库，不碰桌面端。** `frontend/` 的任何文件都不许改。两端共享的只有
   后端 API 契约和 `localStorage` 键名（`ledger_token` / `ledger_user`）。
2. **构建只影响移动端。** `npm run build` 产物在 `dist/`，后端挂载 `dist/`。桌面端仍零构建。
3. **Vant 优先，不重复造轮子。** 能用 Vant 组件就不手写。需要 Vant 没有的交互才自己写，
   且必须放 `src/components/` 并写明为什么不用 Vant。

---

## 一、技术栈

| 项 | 版本 | 用途 |
| --- | --- | --- |
| Vue 3 | `<script setup>` SFC | 响应式 UI + 组件化 |
| Vite 5 | 构建工具 | 开发 dev server + 生产构建 |
| Vant 4 | 移动端组件库 | Tabbar / PullRefresh / Form / Dialog 等 |
| Vue Router 4 | `createWebHashHistory` | hash 路由（同源 `/m/` 下无需 server 配置） |
| Pinia 2 | 状态管理 | 替代手写全局 store |

**不引入**的东西及理由：
- TypeScript：当前阶段用 JSDoc + Vue 的类型推断已够用；引入 TS 会增加 `tsconfig` 维护
  和 `vue-tsc` 构建步骤。等组件数超过 20 个再评估。
- Tailwind / UnoCSS：Vant 的设计系统 + scoped style 已够用，加原子 CSS 框架会让样式
  变成两套心智模型。
- Vuex：已用 Pinia（更简洁、TypeScript 友好、Vue 3 官方推荐）。

---

## 二、目录结构与分层

```
frontend-mobile/
├── ai编码规范.md          ← 本文件
├── package.json
├── vite.config.js
├── index.html             Vite 入口 HTML
├── public/                不经过 Vite 处理的静态资源
│   ├── manifest.webmanifest
│   ├── sw.js
│   └── icons/
├── dist/                  构建产物（gitignore，后端挂载此处）
└── src/
    ├── main.js            入口：创建 app + 挂载插件
    ├── App.vue            根组件：Topbar + RouterView + Tabbar
    ├── router/            路由声明
    │   └── index.js
    ├── stores/            Pinia 状态（全局可变状态唯一住所）
    │   ├── auth.js        认证状态（token / user / 登登出）
    │   └── app.js         应用状态（DB / META / LEDGERS / SETTINGS）
    ├── api/               后端接口客户端
    │   └── index.js       唯一的数据出入口
    ├── utils/             纯函数工具
    │   └── format.js      格式化（日期 / 金额 / 账户类型标签）
    ├── composables/       Vue 组合式函数（可复用逻辑）
    │   └── useTheme.js    主题切换
    ├── components/        通用组件（跨视图复用）
    │   └── LedgerSwitcher.vue
    └── views/             页面级组件（与路由一一对应）
        ├── AccountsView.vue
        ├── AccountDetailView.vue
        ├── TxFormView.vue
        ├── ReportsView.vue
        ├── ReportDetailView.vue
        └── SettingsView.vue
```

### 分层依赖方向（单向，不许成环）

```
views/  →  components/  →  composables/  →  stores/  →  api/  →  utils/
    ↓                                                        ↓
  router/                                              后端 /api/**
```

**规则：**
- `views/` 不许互相 import（页面间跳转走 `router.push`）。
- `components/` 不许 import `views/`（通用组件不依赖具体页面）。
- `stores/` 不许 import `views/` 或 `components/`（状态层不依赖 UI）。
- `api/` 不许 import `stores/`（API 层是纯调用，状态由调用方写入 store）。
- `utils/` 不许 import 任何非 `utils/` 的模块（纯函数，零依赖）。

---

## 三、组件规范

### 3.1 命名

| 类型 | 命名规则 | 示例 |
| --- | --- | --- |
| 页面组件 | `XxxView.vue`（`View` 后缀） | `AccountsView.vue` |
| 通用组件 | `XxxYyy.vue`（PascalCase，无后缀） | `LedgerSwitcher.vue` |
| composable | `useXxx.js`（`use` 前缀） | `useTheme.js` |
| store | `xxx.js`（小写，Pinia 惯例） | `auth.js` |

### 3.2 SFC 结构

每个 `.vue` 文件按以下顺序组织，段间空一行：

```vue
<!-- 1. 文件头注释（一句话说明这个组件做什么） -->
<script setup>
// 2. import（按：vue → vant → stores → api → utils → components 排序）
// 3. props / emits 定义
// 4. 响应式状态（ref / reactive / computed）
// 5. 生命周期钩子（onMounted 等）
// 6. 方法（普通函数 / async 函数）
</script>

<template>
  <!-- 7. 模板 -->
</template>

<style scoped>
/* 8. 作用域样式（scoped 必写） */
</style>
```

### 3.3 Props 与 Emits

- 用 `defineProps()` + `defineEmits()`，不引入 `defineOptions`。
- Props 用对象类型声明，不用运行时验证的简写：
  ```js
  // ✅ 正确
  const props = defineProps({ account: { type: Object, required: true } })
  // ❌ 错误（丢失类型信息，IDE 无法推断）
  const props = defineProps(['account'])
  ```

### 3.4 组件通信

- **跨页面共享状态** → Pinia store（`stores/`）。
- **父子直接通信** → props down / emits up。
- **跨组件非父子** → Pinia store，不用 `provide/inject`（项目规模不需要）。
- **全局事件**（如「账本已切换，所有页面刷新」）→ Pinia store 的 action + 组件 `watch`。

---

## 四、状态管理（Pinia）

### 4.1 什么放 store

- 认证状态（token / user）→ `stores/auth.js`
- 后端快照（DB / META / LEDGERS / SETTINGS）→ `stores/app.js`
- **页面局部状态**（如表单输入、折叠展开）→ 组件内 `ref` / `reactive`，**不放 store**

### 4.2 store 写法

```js
// stores/auth.js
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'

export const useAuthStore = defineStore('auth', () => {
  // state
  const token = ref(localStorage.getItem('ledger_token') || '')
  const user = ref(JSON.parse(localStorage.getItem('ledger_user') || 'null'))

  // getter
  const isLoggedIn = computed(() => !!token.value)

  // action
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

  return { token, user, isLoggedIn, setAuth, clearAuth }
})
```

**规则：**
- 用 **Setup Store** 写法（函数 + ref/computed），不用 Options Store。
  理由：与 `<script setup>` 风格一致，且能直接用 `watch` / `computed`。
- `localStorage` 读写只在 store 的 action 里做，组件不直接碰 `localStorage`。
- store 的命名是 `useXxxStore`（`use` 前缀 + `Store` 后缀）。

---

## 五、API 调用规范

### 5.1 唯一出入口

所有后端调用经 `src/api/index.js` 的 `api` 对象。组件 / store 调用 `api.xxx()`，
**不在组件里直接 `fetch`**。

### 5.2 API 对象组织

```js
// src/api/index.js
const BASE = import.meta.env.VITE_API_BASE || ''

async function request(method, path, body) { /* ... */ }

export const api = {
  // 按域分组，注释分隔
  // ---- 认证 ----
  login: (u, p) => request('POST', '/api/auth/login', { username: u, password: p }),
  // ---- 账户 ----
  accounts: () => request('GET', '/api/accounts'),
  // ...
}
```

### 5.3 调用模式

```js
// ✅ 在 store action 或组件 onMounted 里调用
const data = await api.accounts()
appStore.setDB(data)

// ✅ 错误处理：用 Vant 的 showFailToast
try {
  await api.createTransaction(body)
  showSuccessToast('已记账')
} catch (err) {
  showFailToast(err.message || '操作失败')
}
```

- 不用 `.then().catch()`，用 `async/await`。
- 不在每个组件里写 `try/catch` + `showFailToast`——抽成 composable
  （`useApiCall`）或由 store action 统一处理。

---

## 六、路由规范

### 6.1 声明

```js
// src/router/index.js
const routes = [
  { path: '/accounts', name: 'accounts', component: () => import('@/views/AccountsView.vue') },
  { path: '/account/:id', name: 'accountDetail', component: () => import('@/views/AccountDetailView.vue') },
  { path: '/tx/:id', name: 'txForm', component: () => import('@/views/TxFormView.vue') },
  { path: '/reports', name: 'reports', component: () => import('@/views/ReportsView.vue') },
  { path: '/reports/:id', name: 'reportDetail', component: () => import('@/views/ReportDetailView.vue') },
  { path: '/settings', name: 'settings', component: () => import('@/views/SettingsView.vue') },
  { path: '/', redirect: '/accounts' },
]
```

- 用 `createWebHashHistory()`（hash 路由）：同源 `/m/` 下不需要 server 端路由配置。
- 路由懒加载（`() => import()`）：首屏只加载当前页，其余按需。
- 路由 `name` 必填：用 `router.push({ name: 'accountDetail', params: { id } })` 跳转，
  不拼路径字符串（改路径不用改调用方）。

### 6.2 跳转

```js
import { useRouter } from 'vue-router'
const router = useRouter()
router.push({ name: 'accountDetail', params: { id: accountId } })
```

- 不用 `location.hash = '...'`（绕过路由器，丢失过渡动画）。
- 不用 `<a href="#/...">`（用 `<router-link>` 或编程式导航）。

---

## 七、样式规范

### 7.1 CSS 变量

全局变量在 `src/styles/main.css` 的 `:root` 里声明，暗色模式在 `[data-theme="dark"]` 里覆盖。
组件内 **不重新定义** 全局变量，只引用。

### 7.2 scoped 必写

每个 SFC 的 `<style>` 必须加 `scoped`：
```vue
<style scoped>
.my-card { /* 只影响本组件 */ }
</style>
```

### 7.3 Vant 主题定制

通过 CSS 变量覆盖（Vant 4 支持）：
```css
:root {
  --van-primary-color: var(--accent);
  --van-tabbar-item-active-color: var(--accent);
}
```
不用 Vant 的 less 变量定制方式（那需要 less 预处理器 + 构建配置）。

### 7.4 不用的东西

- 不用 CSS Modules（scoped 已够用）。
- 不用 Tailwind / UnoCSS（见 §一）。
- 不在组件里写全局样式（`<style>` 不带 `scoped`）——全局样式只在 `main.css`。

---

## 八、Vant 使用规范

### 8.1 按需引入

Vant 4 默认支持 tree-shaking，直接 import 即可：
```js
import { showSuccessToast, showFailToast } from 'vant'
```

### 8.2 组件映射

| 场景 | Vant 组件 | 不用手写 |
| --- | --- | --- |
| 底部导航 | `van-tabbar` + `van-tabbar-item` | — |
| 列表项 | `van-cell` / `van-cell-group` | — |
| 下拉刷新 | `van-pull-refresh` | — |
| 左滑操作 | `van-swipe-cell` | — |
| 底部弹出 | `van-action-sheet` | — |
| 表单 | `van-form` + `van-field` | — |
| 对话框 | `showConfirmDialog` | — |
| 轻提示 | `showSuccessToast` / `showFailToast` | — |
| 加载 | `van-loading` / `showLoadingToast` | — |
| 骨架屏 | `van-skeleton` | — |
| 空状态 | `van-empty` | — |
| 标签页 | `van-tabs` + `van-tab` | — |

### 8.3 不用 Vant 的情况

Vant 没有的交互（如账本切换的 3 秒过渡动画）才自己写，放 `src/components/`，
并在组件头注释说明为什么不用 Vant。

---

## 九、构建与部署

### 9.1 开发

```bash
cd frontend-mobile
npm install        # 首次
npm run dev        # 开发服务器（Vite HMR）
```

开发时 `vite.config.js` 配置 `proxy` 把 `/api` 代理到后端（避免 CORS）。

### 9.2 生产构建

```bash
npm run build      # 产物在 dist/
```

后端 `main.py` 挂载 `frontend-mobile/dist/` 为 `/m` 路径。

### 9.3 与桌面端的关系

```
桌面端 frontend/        → 后端 app.mount("/", StaticFiles(frontend/))
移动端 frontend-mobile/dist/ → 后端 app.mount("/m", StaticFiles(frontend-mobile/dist/))
```

两端独立构建、独立部署。`localStorage` 键名一致 → 共享登录态。

---

## 十、测试

### 10.1 e2e

`frontend-mobile/tests/mobile_e2e_test.py` 用无头 Chrome + CDP 验证：
- 构建产物在 `dist/`，后端挂载后用 `http://host/m/` 访问。
- 测试模式与桌面端 e2e 一致（`_harness.start_temp_backend` + CDP）。
- **构建后才能跑 e2e**（`npm run build` → `python3 mobile_e2e_test.py`）。

### 10.2 断言纪律

- 每个视图至少断言「无 JS 异常 + 渲染出内容」。
- 改动后跑 `python3 frontend-mobile/tests/mobile_e2e_test.py` 确认不回归。
- 断言数变化时同步更新本文件和 `backend/tests/check_doc_counts.py`（如果它跟踪了移动端）。

---

## 十一、与后端的关系

- **API 契约是唯一耦合面。** 后端字段名 camelCase，前端不重新映射。
- **业务逻辑只在后端。** 余额、周期、统计由后端算好下发，前端只渲染。
- **模块关停**：后端关停模块后对应接口返回 404。前端用 `appStore.moduleEnabled(name)`
  判断，不指望 `catch` 兜底——404 是正常姿态，不是故障。
- **企业账本**：移动端暂不支持。`appStore.ledgerKind === 'enterprise'` 时显示提示页。
  账本切换列表只显示 `kind === 'personal'` 的账本。

---

## 十二、禁止事项

1. **不许改 `frontend/`（桌面端）的任何文件。**
2. **不许在组件里直接 `fetch`**——经 `api/` 层。
3. **不许在组件里直接读写 `localStorage`**——经 `stores/auth.js`。
4. **不许 `views/` 互相 import**——走路由跳转。
5. **不许在 `<style>` 不加 `scoped`**——全局样式只在 `main.css`。
6. **不许用 `location.hash` 直接改路由**——用 `router.push`。
7. **不许引入 Vant 之外的全量 UI 库**（如 Element Plus / Ant Design）——移动端只用 Vant。
8. **不许把页面局部状态放 Pinia**——表单输入、折叠展开等留在组件内。

---

## 十三、改动后的验证清单

| 改动 | 必跑 |
| --- | --- |
| 任何移动端代码 | `cd frontend-mobile && npm run build` |
| 视图 / 交互行为 | `npm run build && python3 frontend-mobile/tests/mobile_e2e_test.py` |
| 后端挂载路径 | `cd backend && python3 tests/check_doc_counts.py --no-api` |
| 后端代码 | `cd backend && env -u PYTHONPATH python3 -m pytest tests -q` |

---

> 本规范随代码演进更新。发现规范与现实冲突时，以实跑为准，然后回来改这份文档。