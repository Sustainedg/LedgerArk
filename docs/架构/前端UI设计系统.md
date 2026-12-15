# LedgerArk 前端 UI 设计系统与分层基线

| 项 | 内容 |
| --- | --- |
| 文档状态 | 生效（项目级 UI 基线，v1.1） |
| 负责 | CTO-首席架构师（Atlas） |
| 执行 | UI-前端设计师；QA 按同一口径复核 |
| 适用范围 | 桌面 `frontend/**`、移动 `frontend-mobile/src/**` 的展示层 |
| 上级规范 | 全团队 `ui-design-system` v1.0（NIH-258 文档） |
| 更新日期 | 2026-11-07 |

> 本文只覆盖 UI 展示层：令牌、组件、状态、响应式、可访问性与写集边界。金额、余额、权限、结账顺序等业务口径仍以 `docs/架构/system-architecture.md` 与 `docs/规范/coding-standards.md` 为准；前端不得自算。

---

## 一、现状事实（2026-11-07 核对）

LedgerArk 有两个独立前端：

| 维度 | 桌面 `frontend/` | 移动 `frontend-mobile/` | 结论 |
| --- | --- | --- | --- |
| 技术栈 | 原生 ESM、零构建，后端同源托管 | Vue 3 + Vant + Vite | 两套实现，不能共享运行时代码 |
| 规模 | 142 个 JS 模块、31 个顶层视图、1 个 `css/style.css` | 10 个视图、`src/styles/main.css` 143 行 | 桌面是主实现，移动是独立精简实现 |
| 主题能力 | 浅/深色、5 套强调色、壁纸、玻璃拟态、动效变量 | 浅/深色 + Vant 主题变量 | 桌面能力更完整，移动缺主题/动效/数字字体令牌 |
| 强调色 | `--accent:#4f6ef7`、`--accent-2:#7e51e8` | `--accent:#4f6ef7` | 强调色一致，但桌面有第二强调色 |
| 语义色 | `--inc:#1f9d63`、`--exp:#e04a4a`、`--warn:#d98520` | `--inc:#22c55e`、`--exp:#ef4444`、`--warn:#f59e0b` | **项目内语义色漂移** |
| 圆角 | 16 / 12 / 8 | 12 | **档位不一致** |
| 字体 | 系统字体栈 + `--font-num` 等宽数字 | 系统字体栈，无等宽数字 | 金额展示可能不对齐 |
| 间距/阴影/动效 | 有阴影与动效变量；间距多为局部数值 | 无阴影令牌、无动效令牌；间距局部数值 | 缺统一节奏 |

**判断**：桌面已有较完整的“视觉事实源”，移动端是另一套精简 token；问题不是“没有设计系统”，而是**两套 token 没有共同语义名、没有共同验收口径**。因此第一阶段不重写视觉，先建立共享语义层并对齐差异。

---

## 二、目标架构

```
桌面 frontend/
  index.html
  css/style.css                 # 现有视觉事实源；新增规范语义别名层
  js/views/**                   # 视图：组合 + 绑定路由
  js/ui/**                      # 跨视图展示组件（charts / form-controls / selection / combo / gallery / tx-common）
  js/core/api.js                # 唯一数据出入口
  js/core/store.js              # 运行期状态收口

移动 frontend-mobile/
  src/styles/main.css           # 现有样式；新增规范语义别名层
  src/styles/tokens.css         # 新增：移动端语义 token（只定义值/别名，不放组件规则）
  src/views/**                  # 视图
  src/components/**             # 展示组件
  src/api/index.js              # 唯一数据出入口
```

依赖方向（只许单向）：

```
views → components / ui → core store / api adapter → core/api.js → 后端 API
```

硬规则：

- `views/` 不直接 `fetch`，不直接读写 `localStorage` 业务数据，不做金额/余额/权限计算。
- `js/ui/` 与 `src/components/` 只做展示与交互，不依赖具体页面状态。
- `core/api.js` / `src/api/index.js` 是唯一数据出入口；错误信封统一在这里解析。
- 桌面与移动不共享运行时代码，但共享**同一套语义 token 名**与**同一套验收清单**。

---

## 三、令牌映射（第一阶段）

采用“**新增规范别名，不一次性重命名旧变量**”的策略，避免大范围视觉回归：

1. 在桌面 `frontend/css/style.css` 的 `:root` 增加规范别名，指向现有值。
2. 在移动 `frontend-mobile/src/styles/tokens.css` 定义同一套规范名，并由 `main.css` 引入/消费。
3. 新代码只使用规范名；旧代码按任务逐步迁移，不在同一提交里全量替换。
4. `dist/` 不手改；移动端构建产物由 Vite 生成。

| 规范名 | 桌面现有来源 | 移动目标来源 | 说明 |
| --- | --- | --- | --- |
| `--c-bg` | `--bg` | `--bg` | 页面底色 |
| `--c-surface` | `--panel` | `--panel` | 卡片/面板 |
| `--c-surface-2` | `--panel-2` | `--panel-2` | 次级面 |
| `--c-surface-3` | `--panel-3` | `--panel-2`（第一阶段不新造三级面） | 三级面 |
| `--c-border` | `--border` | `--border` | 边框 |
| `--c-border-soft` | `--border`（弱化） | `--border` | 弱边框 |
| `--c-text` | `--text` | `--text` | 主文本 |
| `--c-text-2` | `--text-2` | `--text`（第一阶段先建别名） | 次文本 |
| `--c-text-muted` | `--muted` | `--muted` | 弱文本 |
| `--c-accent` | `--accent` | `--accent` | 品牌强调色（保留 #4f6ef7） |
| `--c-accent-strong` | `--accent-strong` | `--accent` | hover/active |
| `--c-accent-soft` | `--accent-soft` | `--accent-soft` | 柔和底 |
| `--c-success` | `--inc` | `--inc` | **项目内对齐桌面值 #1f9d63** |
| `--c-error` | `--exp` | `--exp` | **规范名；项目内对齐桌面值 #e04a4a**。`--c-danger` 仅保留兼容别名 |
| `--c-warning` | `--warn` | `--warn` | 项目内对齐桌面值 #d98520 |
| `--c-info` | `--info` | 新增：浅 `#1b9ddb` / 深 `#5fc3ff` | 信息态，对齐桌面 |
| `--r-xs` | `--radius-xs`（8px） | 新增 8px | 小圆角 |
| `--r-sm` | `--radius-sm`（12px） | 12px（现有 `--radius`） | 控件/小卡 |
| `--r-md` | `--radius`（16px） | 新增 16px | 卡片/弹窗 |
| `--r-lg` | 新增 20px | 新增 20px | 大容器（按需） |
| `--r-pill` | 999px | 999px | 胶囊 |
| `--sp-1` … `--sp-8` | 新增 4/8/12/16/20/24/32/40 | 同左 | 4px 节奏 |
| `--sh-1` | `--shadow-sm` | 新增（对齐桌面） | 轻阴影 |
| `--sh-2` | `--shadow` | 新增（对齐桌面） | 中阴影 |
| `--sh-3` | `--shadow-lg` | 新增（对齐桌面） | 重阴影 |
| `--ring` | 新增（accent 16% 透明） | 同左 | 焦点环 |
| `--font-sans` | `--font` | body 字体统一为同一栈 | 保留平台回退 |
| `--mono` | `--font-num` | 新增同栈 | 金额/数字列；`--font-mono` 仅保留兼容别名 |
| `--fs-xs` … `--fs-2xl` | 新增（11/12/13/14/15/17/20px） | 同左 | 字号层级 |
| `--dur-fast` / `--dur-base` | `--t1` / `--t2` | 新增 120ms / 200ms | 动效 |

**注意**：

- 强调色保留 LedgerArk 现有品牌色；全团队规范中“避免紫/靛默认色”的条款在 LedgerArk 登记为**品牌覆盖**，不得为了合规而改品牌色。
- 桌面已有 `--accent-2` 与壁纸/玻璃能力，作为 LedgerArk 主题扩展保留；移动端第一阶段不复制壁纸/玻璃，只对齐基础语义 token。
- 语义色对齐会改变移动端观感，必须用浅/深色截图与 QA 复核确认；若产品要求移动端保留独立语义色，需在本文件登记覆盖理由。

---

## 四、组件与页面收口范围

第一阶段优先收口高频、跨页面复用的组件：

| 组件 | 桌面落点 | 移动落点 | 验收 |
| --- | --- | --- | --- |
| Button | `frontend/css/style.css` 现有按钮类 | Vant Button 封装 / `components/` | default/hover/active/disabled/loading/focus-visible |
| Input/Select | `js/ui/form-controls.js` + 现有样式 | Vant Field/Picker 封装 | error/disabled/readonly + label 关联 |
| Modal/Drawer | `js/core/modal.js` + 样式 | Vant Popup/Dialog | ESC/遮罩策略/焦点回归 |
| Toast/Alert | `js/core/notify.js` | Vant Toast/Notify | 成功/警告/错误/信息 |
| 表格/列表 | `js/ui/tx-common.js`、各 view | `components/` + 列表视图 | loading/empty/error/partial/pagination |
| 卡片/统计 | dashboard/accounts 等 view | 移动首页卡片 | loading/disabled/stale；等宽数字 |
| 空态/错误态 | 现有各 view 分散实现 | 各 view 分散实现 | 统一文案结构 + 重试路径 |
| Skeleton | 现有加载态 | 现有加载态 | 首屏/刷新不白屏 |

**不做**：全站视觉重绘、替换 Vant 组件库、改路由/权限模型、改后端接口。

---

## 五、状态与可访问性验收

每个页面交付必须逐项说明：

- Loading：首屏骨架/占位；刷新保留旧数据并显示轻量刷新态。
- Empty：说明“为什么空 + 下一步做什么”，不使用“暂无数据”敷衍。
- Error：可读错误 + 重试/返回；不泄露堆栈；不把 `Failed to fetch` 直接抛给用户。
- Disabled/无权限：按钮禁用并说明原因；服务端仍是最终权限判据。
- Partial：部分接口失败时保留可用数据并标注“部分数据”。
- Responsive：360 / 768 / 1280 三档无横向溢出、无遮挡、无文字截断。
- Keyboard：Tab 顺序、focus-visible、弹窗焦点陷阱、ESC 关闭、关闭后焦点回归触发元素。
- Contrast：正文 ≥ 4.5:1；大字号 ≥ 3:1；图标按钮有可访问名称。

---

## 六、API 与业务边界（不得越界）

- 金额、余额、净利润、结转额、净资产、权限、可结账期间全部直接渲染后端字段；前端不得相加、相减、汇总或推断。
- 前端只通过 `core/api.js` / `src/api/index.js` 访问后端；不得在 view 内直接 `fetch` 或拼 URL。
- 错误码按后端信封解析；不得靠匹配中文 `detail` 判断错误类型。
- 新增字段/错误码/接口必须由 Atlas 先更新 `docs/架构/system-architecture.md` 与契约，再派 SDE；设计师不得自行改契约或 mock 绕过。

---

## 七、写集与评审

| 允许 | 禁止 |
| --- | --- |
| `frontend/css/**`、`frontend/js/ui/**`、`frontend/js/views/**`、`frontend/js/core/{api,store,theme,modal,notify}.js`（仅展示层改动） | `backend/**`、`app/**`、数据库/迁移、API 契约、鉴权/权限判定 |
| `frontend-mobile/src/{views,components,styles,router}/**`（展示层） | `frontend-mobile/package.json` / lockfile、`dist/**`、构建配置（除非 Atlas 批准） |
| `docs/评估/**`（审计报告） | `docs/架构/**`（除 Atlas 指定）、部署脚本、密钥/配置 |

流程：Atlas 建单 → 设计师实现并附证据 → Atlas 边界复核 → QA 独立复核 → 通过才 done。不得自审自过，不得跳过 QA。

---

## 八、首批任务（NIH-258）

| 任务 | 优先级 | 依赖 | 交付 |
| --- | --- | --- | --- |
| LA-UI-01 UI 现状审计与基线映射 | P0 | 无 | `docs/评估/UI现状审计-LedgerArk.md`：全视图清单、token 差异、重复组件、缺失状态/可访问性问题、前 10 项建议；不改代码 |
| LA-UI-02 设计令牌统一（第一阶段） | P0 | LA-UI-01 | 桌面/移动共享语义 token；保留品牌强调色；无新增硬编码色值；浅/深色截图；构建通过 |
| LA-UI-03 关键页面状态与键盘可访问性收口 | P1 | LA-UI-02 | 登录/工作台/流水三处状态覆盖 + 360/768/1280 + 键盘路径；QA 通过 |
| LA-QA-01 令牌统一独立复核 | P0 | LA-UI-02 | 按全团队设计系统第八节逐项证据；打回附文件/行号/条款 |
| LA-QA-02 关键页面状态与可访问性独立复核 | P0 | LA-UI-03 | 按全团队设计系统第五/六/八节逐项证据；三视口 + 键盘路径；打回附文件/行号/条款 |

---

## 九、风险与缓解

| 风险 | 缓解 |
| --- | --- |
| 令牌别名导致样式覆盖顺序变化 | 只新增别名，不删除旧变量；按页面小步迁移；浅/深色截图对比 |
| 移动端语义色/圆角对齐造成视觉变化 | 先出映射表与截图，QA 复核；必要时在本文登记覆盖 |
| 桌面 `style.css` 体量大，改动易回归 | 第一阶段只改 `:root` 别名层与组件令牌消费；不在同一提交做大重构 |
| 与 SDE 在途任务冲突 | LedgerArk 当前无在途 UI 任务；任务级单写入者；冲突即停手报告 Atlas |
| 无头浏览器/构建环境缺失 | 首日环境检查；缺构建/截图能力先报 Atlas，不跳过验证 |

---

## 十、变更记录

| 日期 | 版本 | 变更 |
| --- | --- | --- |
| 2026-11-07 | v1.1 | 同步 Atlas D1–D3/D7 裁定：规范名 `--c-error`/`--mono`，移动 surface/text/border 第一阶段映射，深色 accent `#7b8df8`，顶层视图口径 31；纳入版本库 |
| 2026-11-07 | v1.0 | 首次建立 LedgerArk 项目级 UI 基线；记录桌面/移动 token 差异；确定首批任务与 QA 门 |
