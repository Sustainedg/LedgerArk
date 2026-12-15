# LedgerArk UI 现状审计与设计基线映射

> 任务：NIH-259 / LA-UI-01　审计人：UI-前端设计师　日期：2026-11-07
> 状态：**待 Atlas 边界复核**（无产品代码变更；不改前端、后端、契约、依赖）
> 写集：`docs/评估/**`　审计对象：桌面 `frontend/`、移动 `frontend-mobile/src/`
> 上级口径：NIH-258 `ui-design-system` v1.0、`ui-collaboration` v1.0；项目级 `docs/架构/前端UI设计系统.md`、`docs/架构/system-architecture.md` §15、`docs/规范/coding-standards.md` §12.8

---

## 〇、结论摘要

| 指标 | 实测值 |
| --- | --- |
| 桌面顶层视图 | **31 个** `.js`（7 个 hidden、11 个 module；24 个非 hidden，实际菜单还受 module/账本类型过滤） |
| 桌面共享展示层 | `frontend/js/ui/` 6 个文件、1,787 行；`forms/` 23 个文件、7,023 行 |
| 移动视图 | **10 个** `.vue`；`components/` 3 个；`styles/main.css` 143 行 |
| 桌面样式 | `frontend/css/style.css` **5,543 行** |
| 语义 token | 桌面 71 个变量、移动 40 个变量；**两边都没有规范名 `--c-* / --r-* / --sp-* / --fs-* / --sh-* / --dur-*` 别名层** |
| 硬编码扫描 | 桌面 CSS：**278 个 hex、80 个 rgb/rgba**；移动 src：**44 个 hex、10 个 rgb/rgba** |
| 内联样式 | 桌面 JS **901 处** `style="`（views 内 695）；移动 src 52 处 |
| 弹窗 | `openModal()` **54 处调用**（97 处引用）；`role="dialog"` / `aria-modal` **0 处** |
| 原生确认框 | `confirm(...)` **50 处、29 个文件** |
| 图标按钮 | 桌面 `.iconbtn` 47 处、`aria-label` **0 处**；移动裸 `van-icon` 点击 4 处及以上无名称 |
| 浏览器渲染 | 桌面静态校验 17 项通过；**真实浏览器受环境缺库阻断**（见 §十） |
| 构建 | 移动端 `vite build` 通过（327 模块，产物写入 `/tmp`，未触碰仓库 `dist/`） |

**一句话结论：** LedgerArk 不是“没有设计系统”，而是**两套可用的视觉事实源 + 缺一层共享语义契约**。桌面视觉能力完整但 token 消费不彻底、内联样式多；移动端只有精简变量，语义色/深色值/圆角/数字字体与桌面漂移，且缺少键盘焦点、错误态和可访问名称。首批应先补 token 别名层和三处核心路径的状态/键盘收口，不做全站视觉重绘。

**审计发现数量（本报告口径）：P0 7 项、P1 2 项、P2 1 项**（§七），另有 5 个需 Atlas 先裁定的契约/边界问题（§九）。

---

## 一、审计方法与证据口径

### 1.1 已读文档

1. NIH-258 `ui-design-system`（UI 设计系统基线 v1.0）与 `ui-collaboration`（协作/写集/评审规则）。
2. `docs/架构/system-architecture.md` §15、`docs/规范/coding-standards.md` §12.8。
3. `docs/架构/前端UI设计系统.md`、`docs/架构/前端架构.md`。
4. `frontend/README.md`、`frontend-mobile/package.json`、`frontend-mobile/vite.config.js`。

### 1.2 代码扫描口径

- 视图清单以 `frontend/js/core/catalog.js` 的 `VIEWS` 与 `frontend/js/core/router.js` 为准，不按 README 的历史计数猜测。
- Token 差异以 `frontend/css/style.css` 的 `:root` / `[data-theme="dark"]` 与 `frontend-mobile/src/styles/main.css` 的 `:root` / `[data-theme="dark"]` 为准。
- 组件与状态以实际 DOM 模板、`openModal()`、`handleError()`、`showFailToast()` 等调用点为准。
- 对比度按 WCAG 2.x 相对亮度公式计算；正文阈值 4.5:1，大字号 3:1。
- 行号均为 2026-11-07 当前工作区行号；本次未改任何产品代码。

### 1.3 计数说明

仓库文档写“28 个顶层视图”，但当前 `VIEWS` 为 **31** 个（`catalog.js` 顶部常量；`views/*.js` 也是 31 个）。差额来自后续新增的 `architecture`、`financial_statements`、`trial_balance` 等页面未回写历史说明。**以 31 为准，建议后续文档维护时同步**；本任务不修改架构文档。

---

## 二、全视图清单

### 2.1 桌面端（31 个顶层视图）

频度：★★★ = 高频资金/结账核心路径；★★ = 经营分析/设置常用；★ = 低频或工具页。

| # | 视图 id / 标题 | 可见性 | 频度 | 实现文件 | 备注 |
| --- | --- | --- | --- | --- | --- |
| 1 | `dashboard` 总览 | 一级菜单 | ★★★ | `views/dashboard.js` | 首页；含报表组件与空态 |
| 2 | `accounts` 账户管理 | 一级菜单 | ★★★ | `views/accounts.js` | 账户卡片、分组合计、拖拽排序 |
| 3 | `chart` 科目管理 | 一级菜单（企业/团队） | ★★ | `views/chart.js` | 五要素科目树 |
| 4 | `closings` 月末结账 | 一级菜单（企业/团队） | ★★★ | `views/closings.js` | 预览/结账/反结账；已有 `preview_stale` 自动重拉 |
| 5 | `investment` 证券投资 | 一级菜单，module | ★★ | `views/investment/index.js` + 6 子页 | 7 个子标签 |
| 6 | `tx` 流水明细 | 一级菜单 | ★★★ | `views/tx.js` | 筛选、分页、批量操作 |
| 7 | `fx` 汇兑损益 | 一级菜单 | ★ | `views/fx.js` | 期间筛选 |
| 8 | `liabilities` 负债管理 | 一级菜单（个人） | ★★ | `views/liabilities.js` | 明细异步加载 |
| 9 | `recon` 对账 | hidden（账户卡片进入） | ★★ | `views/recon.js` | 账户级页面 |
| 10 | `account` 账户详情 | hidden（账户卡片进入） | ★★★ | `views/account.js` | 余额构成、最近流水、对账记录 |
| 11 | `changelog` 版本历史 | hidden（设置入口） | ★ | `views/changelog.js` | 只读 |
| 12 | `architecture` 系统架构 | hidden（设置入口） | ★ | `views/architecture.js` | 已有独立错误卡片 + 重试 |
| 13 | `installments` 分期付款 | 一级菜单，module | ★ | `views/installments.js` | 计划列表 |
| 14 | `depreciations` 折旧摊销 | 一级菜单，module | ★ | `views/depreciations.js` | 计划列表 |
| 15 | `recurring` 定期交易 | 一级菜单，module | ★ | `views/recurring.js` | 计划列表 |
| 16 | `todo` 待办任务 | 一级菜单，module | ★ | `views/todo.js` | 任务/规则双标签 |
| 17 | `reports` 报表中心 | hidden，module | ★★ | `views/reports/index.js` + widgets | 面板/组件/手机布局 |
| 18 | `income_share` 收入分摊 | 一级菜单，module | ★ | `views/income_share/index.js` | 计划/明细 |
| 19 | `invoices` 发票 | 一级菜单 | ★★ | `views/invoices.js` | 列表 + 前端汇总 |
| 20 | `clouddrive` 云盘 | 一级菜单 | ★ | `views/clouddrive.js` | 上传队列/进度浮窗 |
| 21 | `wardrobe` 电子衣柜 | 一级菜单，module（个人） | ★ | `views/wardrobe.js` | 照片墙/搭配 |
| 22 | `assets` 资产 | 一级菜单，module | ★★ | `views/assets.js` / `asset-detail.js` / `assets-admin.js` | 一个 id 三个子页 |
| 23 | `audit` 操作日志 | 一级菜单 | ★★ | `views/audit.js` | 筛选 + 分页 |
| 24 | `journal` 凭证明细 | 一级菜单 | ★★ | `views/journal.js` | 期间筛选 + 分页 |
| 25 | `trial_balance` 试算平衡 | 一级菜单 | ★★ | `views/trial-balance.js` | 全账口径 |
| 26 | `financial_statements` 财务报表 | 一级菜单，module（企业） | ★★ | `views/financial-statements.js` | 资产负债表/利润表/现金流 |
| 27 | `trash` 回收站 | hidden（流水页入口） | ★ | `views/trash.js` | 已删流水恢复 |
| 28 | `ai_chat` AI 对话 | hidden，module | ★ | `views/ai-chat.js` | 全屏聊天 |
| 29 | `api_test` 接口调试 | 工具页 | ★ | `views/api-test.js` | 仅内部使用；直连 `fetch` 属例外 |
| 30 | `mcp` MCP 配置 | 工具页 | ★ | `views/mcp.js` | 配置片段 + tools/list 降级 |
| 31 | `settings` 设置 | 底部一级菜单 | ★★ | `views/settings/index.js` + 12 子页 | 标签页外壳；全仓子视图 37 个 |

> 另有 `views/` 下 37 个子视图文件（investment / settings / reports / income_share 子目录），本报告按顶层视图审计，子页只在状态/组件证据处抽样，未逐页列矩阵（见 §10.2）。

### 2.2 移动端（10 个视图）

| # | 路由 | 标题 | 频度 | 实现文件 | 备注 |
| --- | --- | --- | --- | --- | --- |
| 1 | `/login` | 登录 / 初始化 | ★★★ | `views/LoginView.vue` | 登录、三步初始化 |
| 2 | `/accounts` | 账户列表 | ★★★ | `views/AccountsView.vue` | 净资产卡、分组折叠、编辑模式 |
| 3 | `/account/:id` | 账户详情 | ★★★ | `views/AccountDetailView.vue` | 余额 + 最近流水 |
| 4 | `/group/:id/transactions` | 分组流水 | ★★ | `views/GroupTransactionsView.vue` | 逐账户取数后合并 |
| 5 | `/tx/:id` | 记一笔 / 编辑 | ★★★ | `views/TxFormView.vue` | 支出/收入/转账 |
| 6 | `/transactions` | 全部交易 | ★★ | `views/AllTransactionsView.vue` | 搜索 |
| 7 | `/reports` | 报表中心 | ★★ | `views/ReportsView.vue` | 面板列表 |
| 8 | `/reports/:id` | 报表详情 | ★★ | `views/ReportDetailView.vue` | 组件 KPI |
| 9 | `/settings` | 设置 | ★★ | `views/SettingsView.vue` | 主题/本位币/账本/退出 |
| 10 | `/architecture` | 系统架构 | ★ | `views/ArchitectureView.vue` | 五份文档 + iframe 架构图 |

**移动端边界事实：** 仅支持个人账本；企业/团队账本在 `AccountsView.vue:198-202` 显示“暂不支持”，且 `App.vue:30-47` 会自动切到个人账本。审计不把“移动端没有企业账本功能”列为缺陷，属于已登记的产品范围。

---

## 三、Token 差异表

### 3.1 颜色（含语义色）

| 语义 | 桌面浅色 | 桌面深色 | 移动浅色 | 移动深色 | 结论 / 证据 |
| --- | --- | --- | --- | --- | --- |
| 页面底 `bg` | `#f4f6fb` | `#0c0f17` | `#f4f6fb` | `#0f172a` | 浅色同值；深色不同（桌面 `style.css:98`，移动 `main.css:33`） |
| 面板 `panel` | `#ffffff` | `#1a1f2c` | `#ffffff` | `#1e293b` | 深色不同（`style.css:99` / `main.css:34`） |
| 次级面 `panel-2` | `#fbfcfe` | `#1f2434` | `#f8fafc` | `#16213a` | 四值均漂移（`style.css:25` / `main.css:7`） |
| 三级面 `panel-3` | `#f3f5fb` | `#262b3b` | **无** | **无** | 移动缺三级面（`style.css:26`；移动 `main.css` 无对应） |
| 边框 `border` | `#e6e9f2` | `#2b3146` | `#e2e8f0` | `#334155` | 漂移（`style.css:27` / `main.css:10`） |
| 弱边框 `border-soft` | 无独立 token（复用 `--border`） | 同左 | 无独立 token | 无独立 token | 映射表要求弱化，但两端都没有弱边框变量（`style.css:27`；`main.css:10`） |
| 主文本 `text` | `#1b2036` | `#e7eaf5` | `#1e293b` | `#e2e8f0` | 漂移（`style.css:29` / `main.css:8`） |
| 次文本 `text-2` | `#3a4360` | `#bcc3d9` | **无** | **无** | 移动缺次文本（`style.css:30`；移动无对应） |
| 弱文本 `muted` | `#737b95` | `#828aa6` | `#94a3b8` | `#64748b` | 漂移；移动浅色对白底仅 **2.56:1**（`style.css:31` / `main.css:9`） |
| 品牌强调 `accent` | `#4f6ef7` | `#7b8df8` | `#4f6ef7` | `#6b8aff` | 浅色同品牌；深色值不同（`style.css:15/102` / `main.css:3/31`） |
| 强调柔和 `accent-soft` | `#eef1ff` | `#222a48` | `#eef2ff` | `#1e2540` | 浅色差 1 个十六进制值（`style.css:18/102` / `main.css:4/32`） |
| 第二强调 `accent-2` | `#7e51e8` | `#9aa9ff` | **无** | **无** | 桌面品牌扩展；移动无（`style.css:16/102`） |
| 强调深 `accent-strong` | `#3a55e0` | `#9aa9ff` | **无** | **无** | 移动无 hover/active 变色 token（`style.css:19/102`） |
| 成功/收入 `inc` | `#1f9d63` | `#3ed598` | `#22c55e` | `#4ade80` | **项目内语义色漂移**（`style.css:34/103` / `main.css:12/39`） |
| 危险/支出 `exp` | `#e04a4a` | `#ff7b7b` | `#ef4444` | `#f87171` | **漂移**（`style.css:35/104` / `main.css:13/40`） |
| 警告 `warn` | `#d98520` | `#ffc266` | `#f59e0b` | 深色未覆盖（继承浅色 `#f59e0b`） | **漂移**；移动深色用错警告色（`style.css:47/105` / `main.css:14`） |
| 信息 `info` | `#1b9ddb` | `#5fc3ff` | **无** | **无** | 移动缺信息态（`style.css:48/106`） |
| 额外 `danger` | 无（使用 `exp`） | 无 | `#ef4444` | `#ef4444`（未覆盖） | 移动多一个与 `exp` 重复的 `danger`（`main.css:15`） |

**对比度实测（WCAG）：**

| 组合 | 对比度 | 判定 |
| --- | --- | --- |
| 桌面 `muted` / `bg` | **3.89:1** | 正文不达标（`style.css:31/22`） |
| 桌面 `muted` / `panel` | **4.20:1** | 正文不达标（`style.css:31/24`） |
| 桌面 `exp` / `panel` | **4.00:1** | 正文不达标（`style.css:35/24`） |
| 桌面 `warn` / `panel` | **2.87:1** | 正文不达标（`style.css:47/24`） |
| 移动 `muted` / `bg` | **2.37:1** | 严重不达标（`main.css:9/5`） |
| 移动 `muted` / `panel` | **2.56:1** | 严重不达标（`main.css:9/6`） |
| 移动 `inc` / `panel` | **2.28:1** | 不达标（`main.css:12/6`） |
| 移动 `warn` / `panel` | **2.15:1** | 严重不达标（`main.css:14/6`） |
| 移动深色 `muted` / `panel` | **3.07:1** | 正文不达标（`main.css:37/34`） |
| 移动深色 `danger` / `panel` | **3.89:1** | 正文不达标（`main.css:15/34`） |

> 说明：金额常用粗体/大字号，可按 3:1 判定；但 `muted` 同时用于说明文字、日期、副标题（如 `main.css:93`、`AccountsView.vue:414`），不能一律按大字号豁免。桌面 `warn` 主要用于徽标/提示，仍低于 3:1。

### 3.2 圆角、间距、阴影

| 类别 | 桌面 | 移动 | 差异结论 |
| --- | --- | --- | --- |
| 圆角 token | `--radius:16px`、`--radius-sm:12px`、`--radius-xs:8px`（`style.css:73-75`） | 仅 `--radius:12px`（`main.css:11`） | 移动只有一个档位；桌面 16/12/8 |
| 圆角实际使用 | token 之外大量字面量：10px 按钮/输入（`style.css:406/444`）、20px 弹窗（`761/767`）、14px 空态/筛选（`822/831`）、11px 分段控件（`545`）、9px 下拉项（`917`）、6px 焦点（`177`） | 24px 登录卡（`LoginView.vue:158`）、18px logo（`168`）、17px 按钮（`182`）、12/10/14px 输入/提交（`209/239/264`）、20px 搜索框（`AllTransactionsView.vue:103` 等）、10/9/8/4/1px 多处（`AccountsView.vue:378/394/449/497`） | 两端都未做到“圆角只来自 token”；移动档位更多 |
| 间距 token | **无 `--sp-*`** | **无 `--sp-*`** | 全部局部数值；4px 节奏无法验收 |
| 阴影 token | `--shadow-sm` / `--shadow` / `--shadow-lg`（`style.css:76-78`）；深色三档（`112-114`） | **无阴影 token**；字面量 `0 4px 16px rgba(...)`（`AccountDetailView.vue:141`）、登录卡 `0 18px 40px ...`（`LoginView.vue:159`） | 移动无统一阴影；深色需按主题重定义 |
| 焦点环 | `:focus-visible` 全局 2px accent（`style.css:177`） | **无任何 `:focus-visible`** | 移动键盘/外接键盘用户无可见焦点 |

### 3.3 字体与数字字体

| 项 | 桌面 | 移动 | 结论 |
| --- | --- | --- | --- |
| 正文字体 | `--font`：`-apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei"`（`style.css:81`） | body 直接写：`-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Noto Sans CJK SC"`（`main.css:51`） | 字体栈不同；移动未使用 token |
| 数字字体 | `--font-num`：SF Mono / JetBrains Mono / Roboto Mono（`style.css:82`），`.num` 同时 `tabular-nums`（`style.css:475`），共 13 处消费 | **无等宽数字 token**；仅 5 处局部 `font-variant-numeric: tabular-nums`（`main.css:120`、`AccountDetailView.vue:131`、`GroupTransactionsView.vue:146`、`TxFormView.vue:191`、`ReportDetailView.vue:86`） | 移动金额字符宽度不稳定；跨行金额可能不齐 |
| 字号 token | **无 `--fs-*`**；385 处 `font-size` 字面量 | **无 `--fs-*`**；51 处 `font-size` 字面量 | 两端均未建立字号层级 |
| 字号分布 | 9–28px 多档（如 11/11.5/12/12.5/13/14/15/16/17/18/20/22/24/28） | 12–28px（`main.css:54/92/96/119/120`；各视图 scoped） | 设备基准不同（桌面 14px、移动 15px），需登记为平台差异 |
| 字体粗细 | 400/500/600/700 分散 | 同左 | 无 token，可接受 |

### 3.4 动效

| 项 | 桌面 | 移动 | 结论 |
| --- | --- | --- | --- |
| 时长 token | `--t1:160ms`、`--t2:280ms`（`style.css:85-86`），77 处消费 | **无**；`.3s` / `.8s` / `.16s` / `.12s` 等字面量（`main.css:133/141`、`LoginView.vue:212/241/267`） | 移动无 `--dur-fast/--dur-base` |
| 动效数量 | 116 处 `transition`、39 处 `animation` | 8 处（`grep` 实测） | 移动少，但均未 token 化 |
| `prefers-reduced-motion` | 5 处局部规则（`style.css:1989/2024/4992/5317/5452`），覆盖品牌/登录/AI/吉祥物 | 仅登录页 1 处（`LoginView.vue:288-291`） | 移动账本切换过渡 `.ltFadeIn/.ltSpin`（`main.css:133/141`）无降级 |

### 3.5 主题能力差异（应保留，不要求拉平）

| 能力 | 桌面 | 移动 | 处理 |
| --- | --- | --- | --- |
| 浅/深色 | `[data-theme]` 完整覆盖（`style.css:97-127`） | `[data-theme]` 覆盖核心变量（`main.css:30-46`） | 保留，补缺省变量 |
| 强调色预设 | 5 套：indigo/forest/sunset/rose/ink（`style.css:90-94`） | 无选择器，固定 accent | 保留移动精简；不要求复制 5 套 |
| 壁纸/玻璃拟态 | `--bg-image/--glass-*`（`style.css:60-64`，主题 JS `core/theme.js:126-158`） | 无 | **保留桌面品牌能力**；移动第一阶段不复制 |
| 收支/涨跌色切换 | `[data-income-expense-color]` / `[data-gain-color]`（`style.css:120-135`） | 无 | 保留桌面能力；移动如需支持再单独立项 |
| Vant 主题 | 不适用 | `--van-*` 映射（`main.css:19-27`） | 保留 Vant，不换组件库 |

### 3.6 Token 违规现状（需在 LA-UI-02 小步收敛）

1. **没有规范别名层**：`grep -- '--c-|--r-|--sp-|--fs-|--sh-|--dur-|--ring'` 在两端 `main.css` / `style.css` 均为 0 命中。
2. **桌面 CSS 硬编码**：278 个 hex、80 个 `rgb/rgba`。高频值包括 `#fff`（52）、`#6366f1`（27）、`#e5e7eb`（18）、`#999`（16）、`#333`（12）、`#e04a4a`（6）等；说明仍有大量规则绕过 token。
3. **移动 CSS/组件硬编码**：44 个 hex、10 个 rgba。典型：`#7c3aed`（`main.css:110`）、`#fff`（`main.css:116`）、`#4f6ef7`（`GroupEditDialog.vue:12`）、`#ef4444`（`GroupEditDialog.vue:15` 调色板）、`rgba(79,110,247,.35)`（`AccountDetailView.vue:141`）。
4. **内联样式 901 处**：视图模板直接写颜色/间距/字号，主题切换时无法统一消费 token；移动 52 处，且 `style="font-size: 24px"` 等直接写死（`ReportDetailView.vue:86`）。
5. **字号 385 + 51 处字面量**：组件层没有 `--fs-*` 可消费。

### 3.7 与 `docs/架构/前端UI设计系统.md` §三 映射表的差异（需 Atlas 裁定）

| # | 项目文档写法 | 全团队基线写法 | 影响 | 建议 |
| --- | --- | --- | --- | --- |
| 1 | `--c-danger`（§三表） | `--c-error`（§3.1） | 两端若各自实现会出现第三个名字 | 以团队 `--c-error` 为规范名，项目保留 `--c-danger` 别名；请 Atlas 确认 |
| 2 | `--font-mono`（§三表） | `--mono`（§3.1） | 同上 | 以 `--mono` 为规范名，`--font-mono` 作为别名；请 Atlas 确认 |
| 3 | 移动 `--c-surface-3` / `--c-info` 写“新增（= panel-2 或更浅）”，无具体值 | 基线只规定语义，不规定值 | 实施时容易各自取值 | 建议在 LA-UI-02 由 Atlas 批准一组值后再落 |
| 4 | 移动深色 accent 未在映射表登记覆盖 | 基线允许项目品牌覆盖 | 桌面 `#7b8df8` 与移动 `#6b8aff` 不一致 | 建议移动深色对齐桌面值，或登记“移动独立覆盖”；需视觉复核 |

> 除上述 4 项外，映射表的 `--c-bg / --c-surface / --c-surface-2 / --c-border / --c-text / --c-text-muted / --c-accent / --c-accent-soft / --c-success / --c-warning / --r-xs / --r-sm / --r-md / --sh-1..3` 均可按现有值建立别名，不需要改变现有视觉。

---

## 四、重复组件清单

| 交互 | 桌面实现 | 移动实现 | 重复/漂移证据 | 风险 |
| --- | --- | --- | --- | --- |
| 按钮 | `.btn` + `.btn.primary/danger/sm/icon`（`style.css:405-441`） | Vant `van-button` + 各页裸 `<button>` / `<select>` | 桌面另有 47 处 `.iconbtn`；移动 `TxFormView.vue:167-169` 与 `LoginView.vue:113` 各自写按钮状态 | 同一 disabled/loading/focus 行为多处维护 |
| 弹窗 / 抽屉 | `openModal()`（`core/modal.js:10-32`） | Vant `van-dialog`（`AccountAddDialog.vue:53`、`GroupEditDialog.vue:38`）、`van-action-sheet`（`LedgerSwitcher.vue:50`）、`showConfirmDialog` | **54 处 `openModal()` 调用（97 处引用）**；桌面另有 **50 处 `confirm()`、29 个文件** | 焦点、ESC、遮罩策略不统一；原生确认框无法主题化/读屏体验差 |
| Toast / 通知 | `core/notify.js:10-16` 自绘 `#toast` | 直接 `showFailToast/showSuccessToast`，**12 个文件、54 处** | 移动没有统一 toast 包装；桌面 `toast()` 无 `role/aria-live` | 错误不可被读屏稳定播报；文案/时长策略分散 |
| 空态 | `.empty`（`style.css:820`），JS 中 **91 处** `class="empty"` | 仅 1 处 `van-empty`（`AccountsView.vue:198`）+ 6 处临时文案（`AllTransactionsView.vue:88` 等） | 桌面空态文案/结构也各写各的（`account.js:100`、`tx.js:246`） | 空态不可复用；无“为什么空 + 下一步”统一结构 |
| 加载态 | 全局 `view.innerHTML='加载中…'`（`registry.js:872`） + 个别页重复文本（`architecture.js:65/158`、`clouddrive.js:159`、`financial-statements.js:92/156/219`） | 多数页只有 `loading` ref，无占位 DOM；`ArchitectureView.vue:115-116` 是少数例外 | 无 skeleton 组件；桌面 `skeleton` 仅用于图库缩略图（`style.css:3687`） | 首屏/刷新白屏或整页闪“加载中…” |
| 表格/列表行 | `ui/tx-common.js`（`txRow` 10 处 import） | 三个视图各自实现流水行 | `txTypeLabel` / `txColor` 在 `AllTransactionsView.vue:45/49`、`GroupTransactionsView.vue:75/79`、`AccountDetailView.vue:36/40` 各一份 | 金额正负、颜色、日期格式改一处漏两处 |
| 表单控件 | `ui/form-controls.js`（11 + 11 处 import）+ `.input/.select` | `van-field` + 原生 `<select>`（`TxFormView.vue:135/145/155`、`SettingsView.vue:84/95`） | 移动没有字段错误文案关联、readonly/disabled 统一封装 | label/aria-describedby/错误态无法统一 |
| 顶栏 / 返回 | `index.html` 静态骨架 + `app.js` | 9 个视图各写 `.topbar`，6 个 `.tb-back` | `grep -rl 'class="topbar"'` = 9；`ArchitectureView.vue:90` 有 `aria-label`，其余返回按钮没有 | 键盘/读屏名称不一致 |
| 搜索框 | 各视图筛选栏 | 3 个视图各自复制 `.search-bar` / `.search-input`（`AllTransactionsView.vue:96`、`GroupTransactionsView.vue:148`、`AccountDetailView.vue:143`） | 3 份 CSS 完全相同；均 `outline:none` 无 focus 替代（`AllTransactionsView.vue:112`） | 重复样式、无焦点可见 |
| 金额格式化 | `core/format.js`：`fmtMoney(amt, code, showSign)`、`fmtBase` 读全局 DB（`format.js:46-53`） | `utils/format.js`：`fmtMoney(amt, code, currencies, showSign)`、`fmtBase(amt, base, currencies)`（`format.js:18-25`） | 两套签名/依赖不同，但格式规则相同 | 未来金额规则改动需改两处；易漂移 |

> **不视为重复的例外：** `views/api-test.js:194/408` 直接 `fetch` 是接口调试工具本身；`ui/gallery.js:104` 直接 `fetch` 是为了用 Bearer 取 blob 图片。两者都不应在 token/组件统一中被误删，但需在代码注释中保持“例外说明”。

---

## 五、状态覆盖缺口（按页面）

图例：✓ 有专用实现；△ 只有全局兜底/Toast；✗ 缺失；— 不适用。
“Loading”的全局兜底指 `registry.js:872` 的文本占位；“Error”的全局兜底指 `registry.js:903` 的整页错误 + `handleError()` Toast。

### 5.1 桌面端

| 视图 | Loading | Empty | Error | Disabled/无权限 | Partial/Stale | 证据 / 缺口 |
| --- | --- | --- | --- | --- | --- | --- |
| dashboard | △ | ✓ | △ | — | ✗ | 空态 `dashboard.js:74`；无骨架、无重试 |
| accounts | △ | ✓ | △ | △ | ✗ | 空态 `accounts.js:180`；错误 Toast `405/553` |
| chart | △ | ✗ | △ | △ | ✗ | 无空态/错误态专用文案 |
| closings | △ | ✓ | ✓ | △ | ✓ | 空态 `107`、页面错误 `119`、`preview_stale` 自动重拉；权限按钮是“隐藏”而非“禁用+原因”（`57-80`） |
| investment | △ | ✓ | △ | — | ✗ | 各子页空态分散，无统一重试 |
| tx | △ | ✓ | △ | ✓ | ✗ | 空态 `246`；分页 disabled `255-256` |
| fx | △ | ✓ | △ | — | ✗ | 空态 `67`；错误仅 Toast |
| liabilities | △ | ✓ | △ | — | ✗ | 空态 `64`；明细加载 `89` |
| recon | △ | ✓ | △ | ✓ | ✗ | 空态 `97/123/169`；禁用 `51/160/202-205` |
| account | △ | ✓ | △ | — | ✗ | 空态 `100/207/264`；无页面级错误 |
| changelog | ✓ | ✓ | ✗ | — | — | 加载 `126`、空态 `147`；无错误态 |
| architecture | ✓ | ✓ | ✓ | — | — | 加载 `65/158`、错误卡 `76-79`、重试 `128-129` |
| installments | △ | ✓ | △ | — | ✗ | 空态 `44` |
| depreciations | △ | ✓ | △ | — | ✗ | 空态 `20` |
| recurring | △ | ✓ | △ | — | ✗ | 空态 `42` |
| todo | △ | ✓ | △ | — | ✗ | 空态 `128/175`；附件局部加载 `62` |
| reports | △ | △ | ✓ | — | ✗ | 失败页 `reports/index.js:92`，但无重试；无“无面板”独立空态 |
| income_share | △ | ✓ | △ | — | ✗ | 空态 `index.js:29` |
| invoices | △ | ✓ | ✓ | — | ✗ | 页面级错误 `invoices.js:51-53`；空态 `123`；无重试 |
| clouddrive | ✓ | ✓ | △ | — | ✓ | 加载 `159`、空态 `160`、上传单文件失败面板（`README` 记录）；列表错误仍 Toast |
| wardrobe | △ | ✓ | △ | — | △ | 空态 `258/280/385/424`；照片失败静默 `281/393` |
| assets | △ | ✓ | △ | △ | △ | 空态 `335-336`；附件/关联失败静默降级 `347`、`asset-detail.js:35-37` |
| audit | △ | ✓ | △ | ✓ | ✗ | 空态 `209`；分页 disabled `217-218` |
| journal | △ | ✓ | △ | ✓ | ✗ | 空态 `129`；分页 disabled `174-176` |
| trial_balance | △ | △ | △ | — | ✗ | 无专用空态/错误态 |
| financial_statements | ✓ | △ | △ | — | ✗ | 三块各自“加载中”`92/156/219`；任一接口失败整页由 registry 兜底 |
| trash | △ | ✓ | △ | ✓ | ✗ | 空态 `41`；清空 disabled `20` |
| ai_chat | △ | ✓ | ✓ | ✓ | — | 恢复失败有错误条+重试（`ai-chat.js:251-260`）；输入禁用 `383` |
| api_test | △ | ✓ | ✓ | — | — | 响应区 `328/401`、错误 `413` |
| mcp | ✓ | ✓ | ✓ | — | ✓ | 加载 `505/585`、错误提示 `451-459`、tools 失败降级 |
| settings | △ | △ | △ | — | ✗ | 设置外壳 `settings/index.js:102` 仅“未实现”；子页错误依赖全局 |

**桌面共性问题：**

1. **Loading 只有文本**：`registry.js:872` 把整页换成“加载中…”，没有骨架；切视图时旧内容立刻消失，常见整页闪烁。`financial-statements.js:92/156/219` 和 `architecture.js:65` 又各写一份“加载中…”。
2. **Error 只有 Toast + 通用整页**：`registry.js:903` 显示 `加载失败：${err.message}`；大多数页面没有“重试”按钮。全仓有重试入口的仅 `architecture.js:69-79/128-129`、`ai-chat.js:251-260`，`closings.js` 的 `preview_stale` 是特定业务重拉，不是通用错误态。
3. **Disabled/无权限不解释**：`closings.js:66-80` 根据 `canClose/canReopen` 直接不渲染按钮，用户看不出“为什么不能结账”。基线要求“禁用并说明原因”。
4. **Partial 几乎没有**：只有 `closings` 的 stale 重拉、`assets/asset-detail` 的附件/关联静默降级、`mcp` tools 降级；没有统一的“部分数据”标识。

### 5.2 移动端

| 视图 | Loading | Empty | Error | Disabled/无权限 | Partial/Stale | 证据 / 缺口 |
| --- | --- | --- | --- | --- | --- | --- |
| Login | ✓ | — | △ | ✓ | — | 按钮 spinner/disabled `LoginView.vue:113-114`；错误仅 Toast `59` |
| Accounts | ✗ | ✗ | △ | — | ✗ | 依赖 `App.vue:72-74` 启动遮罩；无“无账户”空态；操作错误 Toast `138-189` |
| AccountDetail | △ | ✓ | △ | — | ✗ | `loading` 无 UI `17/54`；空态 `104-106`；取数失败静默“空列表”`58` |
| GroupTransactions | △ | ✓ | △ | — | ✗ | 空态 `126-128`；失败 Toast `70` |
| TxForm | ✓ | — | △ | ✓ | — | 保存按钮 `:loading` `169`；校验/保存错误仅 Toast `54-84` |
| AllTransactions | △ | ✓ | △ | — | ✗ | 空态 `86-88`；失败 Toast `40` |
| Reports | △ | ✓ | △ | — | ✗ | 空态自绘 `75-76`；失败 Toast `34` |
| ReportDetail | △ | ✓ | △ | — | ✗ | 空态 `70-71`；失败 Toast `44` |
| Settings | — | — | △ | — | — | 切换失败 Toast `46/56`；无页面级错误 |
| Architecture | ✓ | ✓ | ✓ | — | — | 加载/错误/重试 `115-116/102` |

**移动共性问题：**

1. **启动遮罩 ≠ 页面加载态**：`App.vue:72-74` 只在首次 `loadMeta/loadState` 时显示全屏 spinner；列表页自己的 `loading` ref 大多没有模板分支（`AccountDetailView.vue:17/54`、`AllTransactionsView.vue:13/30`、`GroupTransactionsView.vue:15/50`、`ReportsView.vue:20/28`、`ReportDetailView.vue:16/25`）。
2. **错误 = Toast，列表退回空态**：`AccountDetailView.vue:58` 的 `catch { /* 空列表兜底 */ }`、`AllTransactionsView.vue:40`、`GroupTransactionsView.vue:70` 都只提示后保留空数组，用户无法区分“没有数据”和“请求失败”。全移动端仅 `ArchitectureView.vue:102` 有重试按钮。
3. **空态文案敷衍**：`AllTransactionsView.vue:88` / `GroupTransactionsView.vue:128` / `AccountDetailView.vue:106` 只写“暂无流水”，没有“下一步”；`ReportsView.vue:75-76` 写“请在桌面端创建”，但未提供跳转/说明。
4. **无 partial / stale 标识**：`GroupTransactionsView.vue:46-70` 逐账户取数，某个账户失败会整体 `txs=[]`（`loadTransactions` catch），没有“部分账户加载失败”的标注。

---

## 六、可访问性缺口

### 6.1 键盘与焦点

| 缺口 | 证据 | 影响 |
| --- | --- | --- |
| 移动端无 `:focus-visible` | `grep ':focus-visible' frontend-mobile/src` = 0；`main.css` 无 `:focus` 规则 | 外接键盘/辅助技术用户无法看到焦点位置；Vant 默认样式不保证全部控件 |
| 移动搜索框主动移除 outline | `AllTransactionsView.vue:112`、`GroupTransactionsView.vue:164`、`AccountDetailView.vue:159` 均 `outline: none`，无 `:focus` 替代 | 搜索框获得焦点时无视觉反馈 |
| 桌面全局焦点被局部覆盖 | 全局 `:focus-visible` 在 `style.css:177`；但 17 处 `outline:none/0`，部分仅保留边框色（如 `style.css:1838/1844`） | 弱化输入框焦点，键盘路径不稳定 |
| 桌面依赖原生 `confirm` | 50 处、29 个文件（例：`actions/tx.js:34`、`views/settings/ledgers.js:292/359/367`、`forms/tx-form.js:1125`） | 原生对话框不可主题化、不可读屏、不可扩展；与自绘弹窗两套交互 |
| 移动裸图标点击 | `AccountsView.vue:217-220` 的 4 个 `van-icon @click`（眼睛/编辑/分组/新增）不是 button，无 tabindex、无 `aria-label`；6 个 `.tb-back` 中仅 `ArchitectureView.vue:90` 有名称 | 键盘不可达、读屏无名称 |

### 6.2 弹窗 / 抽屉焦点

- 桌面 `openModal()` 只注入 DOM，**没有** `role="dialog"`、`aria-modal="true"`、`aria-labelledby`（`core/modal.js:10-29`；全仓 `role="dialog"` / `aria-modal` 命中 0）。
- **没有焦点陷阱**：Tab 可离开 `.modal` 到背景页面；**没有初始焦点**（13 处 `.focus()` 分散在表单，不是统一行为）；**关闭后不回归触发元素**（`closeModal()` 直接清空 `#modal-root`，`modal.js:32`）。
- ESC 关闭已实现（`modal.js:46-51`），遮罩 `mousedown` 防误关也实现（`22-28`），这是应保留的现有优点。
- 移动端使用 Vant Dialog/ActionSheet，框架层有部分焦点处理，但**没有统一验证**；`GroupEditDialog.vue` 的颜色选择是 `div @click`（`GroupEditDialog.vue:52-58`），键盘不可选。

### 6.3 图标可访问名称

| 端 | 证据 | 结论 |
| --- | --- | --- |
| 桌面 | `.iconbtn` 47 处，`aria-label` 0；`modal.js:17` 关闭按钮连 `title` 都没有；`views/settings/taxonomy.js:105/117` 的编辑/删除图标既无 `title` 也无 `aria-label` | 至少 4 处硬失败；其余靠 `title` 兜底，但 `title` 不是可靠的读屏名称 |
| 移动 | 9 个 `.topbar`、6 个 `.tb-back`；仅 `ArchitectureView.vue:90` 有 `aria-label="返回设置"`，其余 5 个返回按钮无（`ReportDetailView.vue:61`、`AllTransactionsView.vue:60`、`GroupTransactionsView.vue:90`、`AccountDetailView.vue:69`、`TxFormView.vue:113`）；`AccountsView.vue:217-220` 4 个裸图标 | 返回/工具图标大多无可访问名称 |

### 6.4 对比度

见 §3.1 对比度表。**P0 重点：**

- 移动 `muted` 2.37:1（bg）/2.56:1（panel），却被用于日期、副标题、说明文字（`main.css:93`，`AccountsView.vue:414`）。
- 移动 `warn` 2.15:1、`inc` 2.28:1；语义色不能只靠色相区分，需同时有文字/图标。
- 桌面 `warn` 2.87:1、`exp` 4.00:1、`muted` 3.89/4.20:1，正文场景不达标。
- 深色移动 `danger` 3.89:1；`--warn` 未在深色覆盖（`main.css:30-46` 无 `--warn`），但继承的 `#f59e0b` 在深色底约 6.81:1，尚可；`--danger` 则仍用浅色值。

### 6.5 动态状态播报

- 桌面 `toast()` 无 `role="alert"` / `aria-live`（`notify.js:10-16`）；全仓仅 `ledger-switch.js:181` 有 `aria-live="polite"`。
- 移动端 Vant Toast 是否播报取决于 Vant 内部实现，项目没有显式 live region；错误/加载完成对读屏不稳定。
- 表单错误没有 `aria-describedby` / `role="alert"` 关联；移动 `van-field` 校验仅 Toast，桌面 `.input` 错误多为静态文案。

### 6.6 触控目标与动效

- 桌面 `.iconbtn` 30×30px（`style.css:562`），低于基线最小 40×40；`.btn.sm.icon` 更小（`style.css:434`）。
- 移动 `.tb-back` 只有 20px 图标、无最小尺寸（`main.css:77-86`），`AccountsView.vue:217-220` 的图标直接 20px 且无 padding 容器；低于 40/44px 建议。
- 移动账本切换过渡 `animation: ltFadeIn .3s` / `ltSpin .8s infinite`（`main.css:133/141`）未包 `prefers-reduced-motion`；移动仅登录页有降级（`LoginView.vue:288-291`）。

---

## 七、前 10 项改进建议

| # | 严重度 | 建议 | 影响面 | 预估 | 依赖 / 门 |
| --- | --- | --- | --- | --- | --- |
| 1 | **P0** | **建立共享语义 token 别名层**：桌面 `style.css` `:root` 增加 `--c-* / --r-* / --sp-* / --fs-* / --sh-* / --dur-* / --ring` 并指向现有值；移动新增 `src/styles/tokens.css` 定义同名 token，`main.css` 引入；新代码只用规范名 | 两端全部页面；LA-UI-02 基础 | 2–3 人日 | 先由 Atlas 裁定 §3.7 的 4 项命名/值；不删除旧变量 |
| 2 | **P0** | **修正对比度**：移动 `muted` 提到 ≥4.5:1（如深一档灰），`warn/inc` 用于正文时改深色或只用于大字号+图标；桌面 `muted/warn/exp` 同步复核 | 移动全部文字/状态；桌面提示/金额 | 1–2 人日 | 需 QA 浅/深色截图；品牌色不变 |
| 3 | **P0** | **弹窗与确认框统一可访问性**：`openModal` 增加 `role=dialog`、`aria-modal`、`aria-labelledby`、初始焦点、Tab 陷阱、关闭回归；用共享确认弹窗替换 50 处 `confirm()` | 全站表单/删除/结账 | 3–4 人日 | 需先定义共享组件 API；不改变业务确认文案 |
| 4 | **P0** | **核心路径状态收口**：登录/工作台/账户/流水/结账补 skeleton、inline error + retry、partial 标识；把 `registry.js` 的通用“加载中/加载失败”改为可复用 State 组件 | 5 个高频页面（LA-UI-03 范围） | 3–5 人日 | 依赖 #1 token；需要 QA 三视口 |
| 5 | **P0** | **图标按钮可访问名称**：`.iconbtn` 全部补 `aria-label`（无可见文字时），装饰图标 `aria-hidden`；桌面/移动返回、编辑、删除、显隐金额优先 | 全站工具栏/表格行 | 1 人日 | 需逐页清单；可脚本扫描 |
| 6 | **P0** | **移动端键盘与焦点**：补全局 `:focus-visible`、搜索框 focus 替代、裸 `div/span` 操作改为 `<button>`；Vant 弹窗/抽屉验证焦点陷阱与回归 | 移动 10 视图 | 2 人日 | 需真机/浏览器验证；依赖 #3 |
| 7 | **P0** | **前端业务汇总下线或改由后端下发**：`accounts.js:121/141`、`AccountsView.vue:70`、`GroupTransactionsView.vue:46`、`invoices.js:38-40`、`donut_chart.js:62` 的 `reduce` 求和 | 账户/分组流水/发票/报表 | 1–2 人日（前端） + 后端字段 | **先由 Atlas 决策**；不得用前端 mock 绕过 |
| 8 | **P1** | **移动端数字排版**：新增 `--mono`/`font-variant-numeric` 统一消费；账户余额、流水金额、报表 KPI、输入金额全部使用；新增 `--fs-*` 后统一字号 | 全部金额展示 | 1–2 人日 | 依赖 #1 |
| 9 | **P1** | **组件去重**：抽取移动 `TopBar`、`SearchBar`、`TxRow`；桌面 `EmptyState/ErrorState/Skeleton`；统一 Toast 包装与确认框；空态文案改为“原因 + 下一步” | 两端全部列表页 | 3–4 人日 | 依赖 #1/#3/#4 |
| 10 | **P2** | **响应式与触控/动效补齐**：登记现有 680px 断点，补 360/768/1280 验收；触控目标 ≥40px；移动补 `prefers-reduced-motion` 全局降级 | 桌面窄屏 + 移动全部 | 2 人日 | 先确认是否保留 680 断点（§九） |

> 补充 P2 待办（未进前 10）：统一 `:focus` 样式、跨端日期/金额格式、PWA 离线/过期提示、报表组件加载骨架。

---

## 八、明确的“不改”清单

以下现状是产品/品牌/工程资产，**LA-UI-02 不应顺手改掉**：

1. **LedgerArk 品牌强调色** `#4f6ef7` 与 5 套强调色预设（`style.css:15-19/90-94`）。全团队基线“避免紫/靛默认色”的条款已在项目文档登记为品牌覆盖，不为合规改品牌色。
2. **桌面壁纸、玻璃拟态、蒙版**（`style.css:60-64`、`core/theme.js:126-158`）及深色玻璃基色。它们是桌面旗舰体验的一部分，移动端第一阶段不复制。
3. **桌面零构建 ESM + 懒加载视图**（`frontend/README.md`、`registry.js:52-100`）。不为 token 统一引入构建步骤或框架。
4. **移动 Vue 3 + Vant + Vite**（`frontend-mobile/package.json`、`main.css:19-27`）。保留 Vant 组件与主题变量，不替换组件库、不新增依赖。
5. **等宽数字能力** `--font-num` 与 `tabular-nums`（`style.css:82/475`）。应推广而不是删除。
6. **收支/涨跌颜色语义切换**（`style.css:120-135`）。`--amt-*` 与 `--gain/--loss` 的双语义设计是对的，token 统一时必须保留。
7. **桌面 AI 形象/全屏聊天/图库灯箱/架构 iframe 沙箱**（`mascots/**`、`ui/gallery.js`、`views/architecture.js`、`docs/架构/system-architecture.md` §14）。不属于本次视觉统一范围。
8. **桌面 680px 窄屏断点**：现有规则大量依赖它（`style.css:469` 等 31 处）。第一阶段保留，不强行改成 768px；只补 360/768/1280 验收证据。
9. **移动个人账本范围**：企业/团队账本提示是已登记产品限制（`AccountsView.vue:198-202`），不按“缺失功能”处理。
10. **错误码/recompute 信封消费**：桌面 `core/api.js:57-68` 的 `code`/`recompute` 解析是正确的，不要为了移动端统一而退化成匹配中文 `detail`。

---

## 九、待 Atlas 决策（不自行实现）

| # | 问题 | 选项 A | 选项 B | 建议 |
| --- | --- | --- | --- | --- |
| 1 | 规范 token 命名冲突：项目文档 `--c-danger` / `--font-mono` vs 团队 `--c-error` / `--mono` | 以团队名为规范名，项目旧名做别名 | 以项目名为准，更新团队映射 | **A**；旧名保留别名，避免破坏 |
| 2 | 前端汇总：账户分组合计、分组流水合计、发票汇总、报表 donut 总计 | 后端新增聚合字段，前端只渲染 | 去掉这些前端合计（只显示单条/后端已有值） | 需 Atlas 评估契约与 PRD；**本任务不改** |
| 3 | 移动 API 适配层未保留 `code` / `fields` / `recompute`（`frontend-mobile/src/api/index.js:28-37`） | 只补解析现有字段，不改后端 | 同时要求后端补字段/错误码 | **A 优先**；契约变更另开 SDE 任务 |
| 4 | 移动深色 accent `#6b8aff` vs 桌面 `#7b8df8` | 对齐桌面值 | 登记移动品牌覆盖 | 需视觉复核后定；不得擅自改品牌 |
| 5 | 响应式断点：基线 768/1200，现状 680/780/1100 | 保留 680，补三档验收 | 迁移到 768/1200 | **A 第一阶段**；迁移放 P2 |

---

## 十、验证记录

### 10.1 已执行

| 命令 | 结果 |
| --- | --- |
| `node --check` 遍历 `frontend/js/**/*.js` | **142 个模块全部通过** |
| `npx vite build --outDir /tmp/ledgerark-mobile-build --emptyOutDir`（`frontend-mobile/`，`ESBUILD_BINARY_PATH` 指向 `/tmp` 可执行副本） | **通过**：327 modules transformed，6.59s；产物只在 `/tmp`，**未改仓库 `dist/`** |
| `python3 frontend/tests/e2e_test.py`（`/tmp/arkvenv`，`CHROME_PATH` 指向现有 Chromium） | 静态校验 **17 项通过**；浏览器启动失败：`libglib-2.0.so.0` 等共享库缺失（环境限制） |
| 移动 e2e `frontend-mobile/tests/mobile_e2e_test.py` | **未执行**：需先构建仓库 `dist/` 并由临时后端托管；本任务写集禁止改 `frontend-mobile/dist/**`，且浏览器同样缺库 |
| `git status` / `git diff --stat` | 本任务仅新增本文件；未改产品代码（见交付说明） |

### 10.2 未覆盖 / 已知限制

1. **无真实浏览器截图**：环境 Chromium 缺 `libglib`/`libnss` 等系统库，无法验证 360/768/1280、浅/深色、焦点截图。审计结论来自代码与静态计算；**视觉回归需在 LA-UI-02/QA 环境补证**。
2. **未逐页跑交互**：未验证 Vant Dialog 的焦点陷阱、原生 `confirm` 的实际读屏表现、移动端 390×844 的布局溢出。移动 e2e 有现成脚本，但需要可运行的 Chromium。
3. **未逐项审计 37 个桌面子视图和 23 个表单文件**：本报告覆盖 31 个顶层视图、6 个 `ui/` 文件、10 个移动视图、3 个移动组件、两端全局 CSS；子视图抽样证据集中在 `views/settings`、`views/investment`、`views/reports`。
4. **对比度为静态计算**：未考虑半透明玻璃/壁纸叠加、浏览器抗锯齿和实际字体渲染；壁纸开启时需用实际背景色复测。
5. **未做 token 自动扫描器**：硬编码计数基于正则，可能包含注释/第三方内联；LA-UI-02 可考虑加只读扫描脚本（需 Atlas 批准是否纳入测试）。

---

## 十一、附：关键证据索引

| 主题 | 文件:行 |
| --- | --- |
| 桌面 token 根 | `frontend/css/style.css:13-87` |
| 桌面主题色/深色 | `frontend/css/style.css:90-135` |
| 桌面全局焦点 | `frontend/css/style.css:177` |
| 桌面按钮/输入 | `frontend/css/style.css:405-449` |
| 桌面弹窗 | `frontend/css/style.css:753-799`；`frontend/js/core/modal.js:9-46` |
| 桌面 Toast | `frontend/css/style.css:802-810`；`frontend/js/core/notify.js:10-16` |
| 桌面空态 | `frontend/css/style.css:820-826` |
| 桌面全局加载/错误 | `frontend/js/registry.js:869-906` |
| 桌面分页禁用 | `frontend/js/views/tx.js:255-256`、`journal.js:174-176`、`audit.js:217-218` |
| 桌面结账权限 | `frontend/js/views/closings.js:57-80`、`107-120` |
| 桌面报表错误 | `frontend/js/views/reports/index.js:87-93` |
| 桌面业务汇总 | `frontend/js/views/accounts.js:121/141`、`invoices.js:38-40`、`views/reports/widgets/donut_chart.js:62` |
| 移动 token 根 | `frontend-mobile/src/styles/main.css:2-46` |
| 移动字体/数字 | `frontend-mobile/src/styles/main.css:50-56/120`；`AccountDetailView.vue:131` |
| 移动企业账本空态 | `frontend-mobile/src/views/AccountsView.vue:198-202` |
| 移动裸图标 | `frontend-mobile/src/views/AccountsView.vue:217-220` |
| 移动错误 Toast | `frontend-mobile/src/views/AccountDetailView.vue:50/58/104-106`；`AllTransactionsView.vue:40/86-88` |
| 移动启动遮罩 | `frontend-mobile/src/App.vue:72-74` |
| 移动业务汇总 | `frontend-mobile/src/views/AccountsView.vue:70`；`GroupTransactionsView.vue:46` |
| 移动 API 适配 | `frontend-mobile/src/api/index.js:14-37` |
| 移动架构页可访问性 | `frontend-mobile/src/views/ArchitectureView.vue:90/102/115-116` |

---

## 十二、提交给 Atlas 的确认项

1. 是否同意 **31 个顶层视图**为本轮审计口径（而非文档旧值 28）？
2. 是否批准 §3.7 的 token 命名/值裁定，作为 LA-UI-02 的前置输入？
3. 是否认可 §九 的前端汇总问题需要另开 SDE/契约任务，本任务只记录不改？
4. 请指定 **Atlas 边界复核人**与后续 **LA-UI-02** 的写集/验收口径；本任务无代码变更，按任务说明不要求 QA 复核。

> 本任务交付物仅为本文档；未提交任何产品代码、未修改 `frontend/**` / `frontend-mobile/**` / 后端 / API / Schema / 依赖清单。
