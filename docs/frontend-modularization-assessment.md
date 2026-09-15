# 前端模块化可行性评估报告

> 评估对象：`frontend/`（4 文件 / 5513 行）
> 参照文档：[modular-architecture-feasibility.md](modular-architecture-feasibility.md)（后端三层拆分）
> 评估日期：2026-09-15

## 一、结论先行

**两个诉求要分开回答，答案相反：**

| 诉求 | 结论 | 理由 |
|------|------|------|
| ① 按功能层归文件夹（像后端那样分层分目录） | ✅ **必要，现在就该做** | 单文件 4575 行已到定位成本显著的量级；现有 21 个编号章节已天然划好边界，拆目录近乎零风险物理移动 |
| ② 跟随 `modular-architecture-feasibility.md` 建 `modules/personal/` 三层 | ❌ **现在不必要，且有害** | 动机错配。后端分层是为了「多业务场景复用同一账务内核」，前端没有第二个业务场景，提前建是纯粹的过度设计 |

**一句话**：前端要拆，但应该**按「层」拆**（core / ui / views），不是**按「业务模块」拆**（core / modules / shared）。

---

## 二、现状实测

### 2.1 规模

| 文件 | 行数 | 说明 |
|------|------|------|
| `js/app.js` | **4575** | 单文件，21 个编号章节，承载全部 UI 逻辑 |
| `css/style.css` | 682 | 单文件 |
| `js/api.js` | 201 | **已经是良好模块**：IIFE 封装，前端唯一数据出入口 |
| `index.html` | 55 | 骨架 + 两个 script 标签 |

无 `package.json`、无构建步骤，由后端 `server.serve_static: true` 同源托管。

### 2.2 前端职责已经很干净（这是拆分的本钱）

`app.js` 头部注释与实测一致：前端只做渲染、必填校验、格式化；**不含**余额计算、周期推算、统计聚合、数据持久化。`api.js` 是唯一出入口，字段名与后端一致（camelCase）、无映射层。

这一点非常关键：**前端没有业务逻辑可下沉，"模块化"能拿到的收益只剩「可定位性」和「可扩展性」，拿不到「解耦业务」**。评估下面的方案时必须记住这个前提。

### 2.3 耦合面实测

```
顶层 let（可变全局）: 22 个
  DB 113 处引用 | META 38 | TXPAGE 21 | currentView 20 | RECON_CTX 14
  RECON_BOARD 13 | SET_TAB 13 | TRASH 12 | DBINFO 9 | ROUTE_HASH 9
  JR_FILTER/JRPAGE/FX_FILTER 6 | FXPAGE/fxExpanded/INSTS 5 | 其余 ≤3
```

- **一个全局 click 委托派发器**：第 18 章（L3977–4326，约 350 行）用一条 `if (a === 'xxx')` 链处理全部 **75 个 `data-act`** 动作，横跨所有视图。
- **零 inline 事件**：全文无 `onclick=` / `onchange=` / `oninput=`，事件全走委托，HTML 是纯字符串模板 —— 这对拆分是**重大利好**，事件层可整体迁移而不必改模板。
- **10 个 `render*` 视图函数**，由第 5 章的 `render()` switch 统一调度。

---

## 三、为什么不能直接照搬后端的三层架构

后端这份文档的设计意图写得很清楚：

> 设计意图：让个人记账系统不影响到企业级功能模块，为后续支持企业记账、ERP 系统……做铺垫。

后端 `modules/personal/` 存在的唯一理由，是**预期会有第二个业务模块（enterprise）共用同一账务内核**。这个理由成立，因为后端确实有可复用的内核（复式记账、成本结转、科目树），且这个内核已被实测为「纯函数、零 IO」。

前端的对应关系不成立：

| | 后端 | 前端 |
|---|---|---|
| 可复用内核 | ✅ 有（`domain/` 纯函数） | ❌ 无 —— 记账内核在后端，前端没有 |
| 第二个业务场景 | ✅ 有明确预期（企业/ERP） | ❌ 无 |
| 拆分的驱动力 | 多业务复用内核 | **单文件过大** |

**驱动力不同 ⇒ 目标架构不同。** 后端的 `modules/` 是「业务场景边界」，前端照搬只会得到一个名叫 `modules/personal/`、里面装着全部视图的空壳目录，外加一层"前后端对称"的错觉。

而且这份文档自己在 Phase 3 就写着：

> **不要在没有企业模块需求的情况下过早抽象**——那只会增加复杂度而不产生价值。

这条原则对前端同样适用，甚至更适用 —— 因为前端连"内核"都没有。

---

## 四、真正的痛点（比"模块边界"更值钱的三处发现）

拆分如果只是把 4575 行切成 15 个文件，收益有限。下面三处**结构性问题**才是这次改造该解决的问题，它们不是"文件太大"，是"改一处要动多处"。

### 4.1 新增一个视图要改 4 个地方，其中 2 处是必须手工保持对称的 if 链

| # | 位置 | 内容 |
|---|------|------|
| 1 | `VIEWS` 数组（L256） | 菜单声明 |
| 2 | `render()` switch（L496） | 取数 + 渲染分发 |
| 3 | `routeHash()` if 链（L341–363） | 状态 → URL **编码** |
| 4 | `applyRoute()` if 链（L378–401） | URL → 状态 **解码** |

第 3、4 条是**成对的手写对称逻辑**：`tx` 视图的 9 个筛选字段在这两处各写一遍。任何一侧漏一个字段，表现是"筛选条件刷新后静默丢失"——不报错、不白屏，就是悄悄不对。这是本项目记忆里反复出现的那类"静默退化"。

**正确做法**：把视图收敛成注册表，每个视图自己声明 `id / label / encode / decode / load / render`，四处变一处。

### 4.2 22 个可变全局，其中 `DB` 被引用 113 次

这是拆分的**最大阻力**：如果直接按章节切文件，每个视图文件都要 import 一堆全局，结果是"物理拆了、逻辑更乱"。

**必须先做 `store` 收口**，把 22 个全局变成显式的读写接口（`getState/setState` + 派生读取器），然后视图文件只依赖 store。这一步不做，后面全是返工。

### 4.3 350 行 / 75 分支的巨型动作派发器

第 18 章一个 `if` 链处理全部动作。加一个动作要往 350 行中间插一段，且**没有任何机制防止两个视图注册同名 action**（现在是靠人眼保证唯一）。

**正确做法**：换成动作注册表 `ACTIONS = { 'del-tx': fn, ... }`，派发器退化成 3 行查表，同名注册直接抛错。

---

## 五、目标架构

按「层」拆，不按「业务模块」拆：

```
frontend/
  index.html
  css/
    style.css              # F1 阶段可拆 base/layout/components，优先级低于 JS
  js/
    core/                  # 基础设施，无业务语义
      api.js               # 原样迁入（已是良好模块）
      dom.js               # $ / $$ / escapeHtml / debounce
      format.js            # fmtMoney / fmtDate / fmtMD / fmtSigned / fmtBytes
      store.js             # ★ 22 个全局的收口：读写接口 + 派生读取器
      router.js            # routeHash / applyRoute / syncRoute / navTo / onRouteEvent
      modal.js             # openModal / closeModal
      notify.js            # toast / handleError
      theme.js             # applyTheme / applyAccent / applyWallpaper / applyScrim

    ui/                    # 跨视图复用的展示片段
      charts.js            # monthlyBarsSVG / trendChartSVG / donutHTML / rankedBarsHTML / ...
      tx-common.js         # txTitle / txBadges / txMetaText / txAmountHTML / txRow / trashRow
      form-controls.js     # colorRow / bindColorRow / optAccounts / optFundingAccounts
      selection.js         # 批量勾选（TX_SEL / TRASH_SEL / RECON_SEL / PAGE_IDS）

    views/                 # 一个视图一个文件，各自导出 render() 与 actions
      dashboard.js   accounts.js   positions.js  tx.js
      trash.js       recon.js      installments.js
      stats.js       fx.js         journal.js
      settings/                    # 设置页 8 个标签，体量大，单独成目录
        index.js  appearance.js  currency.js  taxonomy.js
        data.js    database.js    closing.js

    registry.js            # ★ 视图注册表：一处声明 id/encode/decode/load/render
    actions.js             # ★ 动作注册表：'del-tx' -> fn，替掉 350 行 if 链
    app.js                 # 只剩 init() + 全局 click 委托（3 行查表）

    modules/               # ← 暂不建。等业务模块真的出现再建
```

依赖方向（单向，与后端同构）：

```
views/  →  ui/  →  core/
   ↓
registry.js / actions.js
```

---

## 六、分阶段路线

### Phase F0（前置，必做）：补前端冒烟测试

**这是全案最大的风险点：后端有 604 条冒烟断言，前端是零测试。**

4575 行手工拆文件，任何一处 import 写漏、任何一个全局忘了收口，表现是运行时白屏或某个视图静默不工作 —— 而没有任何 CI 能拦住它。

**做法**：无头浏览器（playwright / agent-browser）跑一遍全部入口，断言「无 JS 异常 + 每个视图渲染出内容」：

- 8 个一级视图：`#/dashboard` `#/accounts` `#/positions` `#/tx` `#/fx` `#/installments` `#/stats` `#/settings`
- 8 个设置标签：`appearance` `currency` `taxonomy` `data` `database` `closing` `trash` `journal`
- 至少 2 个带参数的深链：`#/tx?accountId=…&page=2`、`#/recon/<id>?on=…`

**验收**：F0 绿了才准动 F1。临时库 + 独立端口 + 绕代理（项目既有经验）。

### Phase F1（低风险，高收益）：按层物理拆分，不改运行时语义

1. 建 `core/store.js`，把 22 个全局收口（**先做这个**，否则后面全是返工）
2. 按章节切文件到 `core/` `ui/` `views/`
3. `index.html` 改用 `<script type="module" src="js/app.js">`

**约束**：
- 只做物理移动 + import 调整，**不顺手改任何逻辑**
- 切完逐文件核对：原章节代码一字未改
- 不改 `api.js`（已是良好模块）

**关于原生 ESM 的两个注意点**：
- 同源托管（http://）下 ESM 正常工作；但 `file://` 直接打开会因 CORS 失败。当前 `serve_static: true` 是同源托管，**无影响**；若将来有人直接双击 `index.html` 打开，会白屏——需在文档里写明。
- ESM 是模块作用域 + 强制严格模式。现在 `app.js` 靠"全局脚本作用域"共享 22 个变量，迁到 ESM 必须显式 export/import —— 这正是 `store.js` 必须先做的原因。

**验收**：F0 冒烟全绿 + 手工走查一遍主要路径。

### Phase F2（中风险，收益最大）：消灭两处平行扩展点

1. **视图注册表**：把 `VIEWS` + `render()` switch + `routeHash()` + `applyRoute()` 四条合并为一处声明（解决 §4.1）
2. **动作注册表**：把 350 行 / 75 分支的 if 链换成 `ACTIONS` 查表，同名注册抛错（解决 §4.3）

**理由**：这两处才是"改一处动多处"的真凶，收益高于单纯拆文件。

**验收**：F0 冒烟全绿 + 逐个视图深链刷新可复现（这是注册表的回归面）。

### Phase F3（可选，视业务而定）：CSS 拆分

`style.css` 682 行拆成 `base / layout / components / views`。优先级最低 —— CSS 没有作用域冲突风险，收益只是定位。

### Phase F4（等业务模块真的出现才做）：建 `js/modules/`

只有当后端真的出现 `modules/enterprise/` 且前端需要挂企业视图时，才把个人专属视图（`installments` / `recon` / 部分 `stats`）挪进 `js/modules/personal/`。

在此之前做这件事 = 无收益的纯成本。

---

## 七、明确不建议做的事

| 不建议 | 理由 |
|--------|------|
| **引入构建工具（Vite / webpack / Rollup）** | 当前"零依赖、零构建、后端同源托管"是项目的真实优势。为拆文件夹引入 `node_modules` + 构建产物 + 部署流程变更，成本远大于收益。原生 ESM 足够 |
| **引入前端框架（Vue / React）** | 同上。前端是纯渲染层，无复杂状态管理需求；引入框架等于重写 4575 行 |
| **现在建 `js/modules/personal/`** | 过度设计，且与后端产生"对称性错觉"。后端建它是因为有内核可复用且有第二场景预期，前端两个都不成立 |
| **拆分时顺手重构逻辑** | F1 的纪律是"只移动不改"。混着改会让 4575 行的 diff 无法审阅，且冒烟挂掉时无法定位是"移动错了"还是"改错了" |

---

## 八、与后端拆分的协同

### 8.1 后端 Phase 1 已完成（实测确认）

`modular-architecture-feasibility.md` 的 Phase 1 已落地（`50a514f` + `7089738`）：

- `domain/analytics.py` / `installments.py` / `reconciliation.py` **已物理删除**（非 shim、非复制）
- `domain/catalog.py` 已瘦身为核心常量；`services/seed.py` 已瘦身为核心播种
- `modules/personal/` 共 1099 行（analytics 391 / seed 263 / catalog 233 / installments 122 / reconciliation 90）
- **10 处 import 已改指** `modules/personal/`（`state.py` 3 / `ledger.py` 4 / `serializers.py` 1 / `meta.py` 2），无残留

### 8.2 前端唯一需要为后端拆分付的代价，已经预付过了

后端 Phase 2 若调整 API 路径（如 `/api/personal/...`），前端的改动点只有 `api.js` 一个文件 —— 这个隔离已经由现有设计保证。

**因此：后端拆分不产生前端的紧迫性。** 前端该拆是因为自己 4575 行，不是因为后端拆了。

### 8.3 唯一需要跟随的一点

后端 Phase 2 完成后计划引入 `import-linter` 锁死 `modules → shared → core`。前端若走 F1，建议同样加一条轻量约束：

> `views/` 不得被 `core/` 或 `ui/` import（反向依赖即报错）

可用一个十几行的 Node 脚本扫 import 实现，不必引入工具链。**但只在 F1 物理边界确立之后才有意义**——现在加没有边界可守。

---

## 九、最终建议

1. **做 F0**（补前端冒烟）—— 这一步无论是否拆分都该做，是当前的真实短板
2. **做 F1**（按层拆文件）—— 先 `store.js` 收口，再物理切分，只移动不改
3. **做 F2**（视图注册表 + 动作注册表）—— 这才是解决"改一处动多处"的实质改造
4. **不做** `modules/personal/`，不引入构建工具，不引入框架
5. **F1 完成后**加一条 import 方向检查，锁死 `views → ui → core`

预期产出：`app.js` 从 4575 行降到 100 行以内（init + 委托），各视图文件 100–400 行，加视图 / 加动作从"改 4 处"变成"改 1 处"。

---

## 十、落地状态（2026-09-15）

F0 / F1 / F2 已完成并验证。F3（CSS）与 F4（`modules/`）按计划**不做**。

| 阶段 | 状态 | 实测 |
| --- | --- | --- |
| F0 前端冒烟 | ✅ | `frontend/tests/e2e_test.py`，**80 项 / 0 失败** |
| F1 按层物理拆分 | ✅ | **38 个文件**；分层违规 **0 条**、依赖环 **0 个**；`app.js` 4575 → 126 行 |
| F2 视图注册表 + 动作注册表 | ✅ | 动作表 64 项；路由 encode/decode 合并到同一对象 |
| F3 CSS 拆分 | ⏸ 不做 | 682 行单文件，无作用域冲突风险，收益只是定位 |
| F4 `js/modules/` | ⏸ 不做 | 等业务模块真的出现 |

### F1 切分方式（可复现）

没有手工搬 4575 行，而是用脚本按「符号 → 文件」映射切分：按行首声明切块 →
自动推导每个文件需要的 import → 生成文件 → `node --check` 逐个验语法。
配套一条完整性校验：所有块的并集必须**无缝无重叠**地覆盖原文 4576 行。

### 过程中踩到的四个坑（都有真实代价）

1. **自动推导 import 会把注释和字符串里的标识符也算成依赖。**
   `id="ac-init"` 里的 `init` 被当成对 `app.js` 的 `init` 的引用，`forms/account.js`
   因此凭空 import 了入口文件；注释里的 `:func:`render()`` 同理。
   一次性造出 6 条跨层依赖和近 300 个环。**修法：推导前先剥掉注释与字符串字面量**
   （模板字符串保留 `${}` 内的代码，正则字面量先抹平，否则 `/[&<>"']/g` 里的引号会骗过扫描）。

2. **ESM 循环依赖的 TDZ 是运行时才炸的。**
   `store.js → registry.js → views/tx.js → ui/selection.js → store.js`，
   报错是 `Cannot access 'TX_SEL' before initialization` —— 静态检查全过、只有打开页面才知道。
   根因是 `store` 里塞了 `reload()`（它要调 render）和主题应用（要依赖 theme）。
   **修法：按依赖方向重划，而不是加 lazy import** —— 把取数编排拆到 `core/session.js`，
   视图目录常量下沉到 `core/catalog.js`，底层重绘改调 `requestRender()` 钩子。

3. **行内赋值会逃过批量 setter 替换，而且冒烟覆盖不到。**
   批量替换只匹配行首的 `NAME = ...`，于是 `if (opts.tab) SET_TAB = opts.tab;` 这类漏了 4 处。
   它们在 ESM 下都是"给只读绑定赋值"，但**只有运行到那一行才报错** ——
   而这 4 条路径（点设置标签、点账户进对账、刷新目录、预取数据库信息）
   恰好都不在最初的冒烟覆盖里（最初只测了直接改 hash，走的是 `applyRoute` 不是 `navTo`）。
   **修法：补真实点击的用例**（点标签、点对账），而不是只测深链。

4. **动作表的静态校验比想象中更有价值。**
   64 个动作浏览器点不完，于是在冒烟里加了一条纯静态检查：
   模板里出现的每个 `data-act` 都必须在动作表里有对应项。
   它第一跑就报了 7 条 —— 逐条查证后**全是我的判据太粗**（动态生成
   `data-act="${isTx ? 'tx-sel-clear' : 'trash-sel-clear'}"`、
   走 change 委托的 `import-json`、用 `querySelector` 单独绑的 `delete-current-tx`），
   但正是"先报出来再逐条查证"这个过程，确认了转换没有漏掉任何一个动作。

### 与后端的关系（复核结论）

后端 Phase 1 已落地期间，前端**没有**跟随建 `modules/` —— 这正是本报告的核心判断：
后端建模块是因为有多业务场景复用内核，前端没有。后端 Phase 2 若调整 API 路径，
前端唯一的改动点仍然是 `core/api.js`，这层隔离在拆之前就已经存在。
