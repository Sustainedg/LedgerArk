# 前端

纯渲染层：**没有构建步骤**，用浏览器原生 ES Module，由后端按 `server.serve_static` 同源托管。

- 不出现业务逻辑（余额、周期、统计全在后端算好下发）
- **账目数据一个字节都不落浏览器**：`localStorage` 只用来存「不是账」的几样东西 ——
  ① 登录令牌 / 用户快照（`js/core/auth.js`、`index.html` `<head>` 的启动态内联脚本：
     它要在**任何模块加载之前**判断是否已登录，才能不闪错页）；
  ② 登录页明暗主题（`js/core/auth-view.js` 的 `ledger_auth_theme`）；
  ③ 衣柜陈列框格子顺序（`js/core/wardrobe.js` —— **服务端账本级 `ledger_settings.module_settings` 的 `wardrobe_outfit_order` 才是权威值**，本地只是同步快照）；
  ④ （历史注：AI 悬浮头像已随 2026-10-20 去 AI 化删除）（`js/views/reports/global-chat.js`）。
  真正的数据出入口只有 `js/core/api.js`（后端数据库是唯一持久化）
- 不做字段映射（后端字段名与前端一致，camelCase）

## 目录

```
index.html            骨架 + 启动态内联脚本 + 报表中心引擎（Gridstack / Chart.js，`vendor/` 内置）+ 一个 <script type="module">
manifest.webmanifest  PWA 清单：「装到桌面」的声明（纯数据，无逻辑）
sw.js                 Service Worker：离线缓存策略只写在这一个文件里
icons/                图标：两个 SVG 源 + 光栅化脚本 + 四个尺寸的 PNG
css/style.css         样式
tests/e2e_test.py     前端渲染冒烟（无头 Chrome + CDP）
js/                   共 123 个模块
  app.js              入口：启动、顶栏交互
  actions.js          动作派发入口：动作表 data-act → 处理函数（159 条），实体按域拆进下面 12 个分片
    ctx.js            分片共享的纯函数（CSV 解析；根科目定位已迁到 ui/form-controls.js::catRootId）
    tx.js             流水与回收站 12
    account.js        账户与分类树 13
    plan.js           分期 / 折旧 / 定期交易 19
    recon.js          账户对账 8
    todo.js           待办任务与规则 15
    taxonomy.js       分组 / 标签 / 对象 / 币种 / 标的类型 13
    storage.js        系统设置 / 存储 / 云盘 / 通知设置 20
    appearance.js     外观与模块管理 8
    investment.js     投资分组勾选 3
    income_share.js   收入分摊（新建 / 编辑 / 明细 / 执行 / 终止 / 删除）8
    wardrobe.js       电子衣柜 18
    assets.js         资产管理 22
  registry.js         视图注册表：取数 + 渲染（含侧栏分组与拖动排序）
  core/               基础设施（无业务语义）
    api.js            后端接口客户端，唯一数据出入口
    store.js          ★ 运行期状态：所有后端快照 + 派生读取
    auth.js           令牌与会话（token / KEY_TOKEN）
    auth-view.js      登录 / 初始化向导首屏
    session.js        会话加载：拉快照 → 应用主题 → 重绘
    catalog.js        视图目录：一级菜单 / 设置标签（纯数据）
    wardrobe.js       衣柜共享数据层：快照加载 / 筛选状态 / 照片 blob URL 缓存 /
                      格子顺序 / 枚举兜底字典（2026-10-11 自 views 下沉，解逆分层）
    router.js         hash 子链接路由（含视图路由表）
    render-hook.js    渲染钩子：打破「底层要触发重绘」的循环依赖
    pwa.js            注册 Service Worker / 更新与离线提示（只接线，不发请求）
    dom.js format.js image.js markdown.js notify.js modal.js theme.js
  ui/                 跨视图复用的展示片段
    charts.js tx-common.js form-controls.js selection.js combo.js gallery.js
  views/              一个视图一个文件；investment/ · settings/ · income_share/ 按子标签、reports/ 按面板与组件（widgets/）分子目录；顶层另有 `liabilities.js`（负债管理）/ `financial-statements.js`（财务报表）/ `changelog.js`（版本历史）等，共 27 个顶层 .js
  forms/              模态表单（attachments.js 为 todo / wardrobe 共享的附件挂载 helper）
```

## 启动与首屏归属

**「没登录时先闪一下工作台、然后才跳到登录页」曾经是个 bug**，根因不在登录逻辑，
而在首屏归属：`index.html` 里那份侧栏 + 顶栏是**已登录形态**的静态骨架，
浏览器解析 HTML 就画得出来；而「该显示登录页」这个判断要等模块脚本执行完才知道。
**JS 救不了这一帧 —— 它天生比解析器晚。**

所以判据前移到 `index.html` 的 `<head>`：一段内联脚本**同步**读 `ledger_token`，
没有令牌就给 `<html>` 打上 `boot-auth`，由 `css/style.css` 的「启动态」一节藏掉骨架、
改摆一个中性占位（`#boot`）。`js/core/auth-view.js` 画出真正的首屏（登录 / 初始化向导）
后摘掉这个类（那里的 `paint()`）。有令牌则**不打任何类**，骨架照旧可见。
`js/app.js` 的 `init()` 里，未登录分支是**先同步 `showLogin()`、再回头问 `setupStatus`**。

这三处写法是耦合的，别单独改回去：

| 位置 | 必须这么写 | 改错了会怎样 |
| --- | --- | --- |
| `index.html` `<head>` | 内联、同步读令牌 | 挪进 `app.js` 就晚了一帧，症状原样复现 |
| `app.js` 未登录分支 | 先画登录页再问后端 | 多一次网络往返的停顿，且停顿期间停在骨架上 |
| `app.js` 顶栏事件 | `bind()` 判空绑定 | `showLogin()` 在 `DOMContentLoaded` **之前**就跑完了，顶栏控件已被移出文档，硬绑当场抛 TypeError |

`boot-auth` 这个字符串横跨三个文件（`index.html` / `css/style.css` / `core/auth-view.js`），
改名字要一起改；同理 `ledger_token` 与 `core/auth.js` 的 `KEY_TOKEN` 是同一个键。

## 依赖方向

```
app → registry / actions → views → forms → ui → core
```

`actions/`（动作分片）与 `views/` 同层：它要 import 表单来打开弹窗、要 import
视图来跳详情页，但**不反过来** —— 视图里出现 `data-act` 即可，不该 import 动作表。
分片之间也互不 import（公共部分放 `actions/ctx.js`），否则拼出一个环。

**core 不允许反向依赖 ui / views / registry / actions。** 这条靠两件事守住：

1. `core/store.js` 只放状态与派生读取，取完要「应用主题 + 重绘」的编排放在 `core/session.js`
   —— 否则 store 会同时依赖 theme 与 render，两头成环。
2. 底层需要触发重绘时调用 `requestRender()`（`core/render-hook.js`），
   真正的 `render` 由 `app.js` 启动时注入。这是回调，不是事件总线。

改完后值得跑一遍依赖检查：确认 `core/*` 没有 import `ui/`、`views/`、`registry.js`、
`actions/`，且 `forms/*` 没有 import `views/`。实测口径：`frontend/js` 共 123 个模块、**640** 条静态 `import` / `export … from` 语句（口径：去块注释与行注释后按**语句**计数，多行 `import { … } from` 拼成一条。📌 2026-10-21 用 acorn 逐文件复算：`ImportDeclaration 640` + `ExportFrom 0` = **640**；旧值 613 是 2026-10-20 的快照，此后 MCP 配置页 / API 测试页 / AI 助手（含新增 `core/ai-assistant.js` / `views/ai-chat.js`）等页面陆续新增，本次一并复算。⚠️ 复算不通就别照抄），逆分层 0（最后一处 `forms/wardrobe.js → views/wardrobe.js` 已随 `core/wardrobe.js` 下沉收口）、依赖环 0。

## 状态

**44 个可变全局 + 9 个可变容器**全部收在 `core/store.js`。ESM 的 import 绑定是**只读**的，
所以别的模块写不了 `DB = ...` —— 必须走 `setDB(...)`。这层约束由语言保证，不是靠约定。

> **硬规则：新增可变状态时，setter 也要一并加**，并且赋值不能写成 `if (x) FOO = 1;`
> 这种行内形式（正则批量替换会漏，而 ESM 只在运行到那一行时才报错，静态检查抓不到）。

**这条规则有一个例外，别把它当成漏网的 bug：**

| 改动方式 | 要不要 setter | 例子 |
| --- | --- | --- |
| **整体重新赋值**（换掉整个绑定） | ✅ 必须走 `setXxx()` | `setDB(payload)`、`setTXPAGE(payload)`、`setCurrentView('accounts')` |
| **就地改属性**（对象 / 数组内部） | ❌ 不需要，也不受影响 | `JR_FILTER.period = 'month'`、`TX_FILTER.page = 1`、`TX_SEL.add(id)` |

⚠️ 表里两个**不存在的 setter** 别去找：`setTX_FILTER` / `setJR_FILTER` 都没有 ——
`TX_FILTER` 是 `export const` 容器（在 `core/router.js` 里用 `Object.assign` 就地改），
`JR_FILTER` 是 `export let` 但只被 `.period = …` 就地改。下图同理。

🚨 **`TX_FILTER` 的键名清单写了三份，必须逐字一致**：`core/store.js` 的字面量、
`core/router.js::resetTxFilter()`、以及同一文件 `VIEW_ROUTES.tx` 的 `encode` / `decode`
两侧。漏一处的表现是「筛选刷新后静默丢失」或「点了重置还剩着上一次的值」——
不报错、不白屏，只是用户看到的东西和他选的不一样。`e2e_test.py::static_checks()`
里有三条源码级断言钉住这件事（键名一致 / 两侧都写 / `userId` 进了请求体）。

原因是 ESM 只把**绑定本身**设成只读，不改对象内部的可见性 —— 就地改属性从头到尾
不涉及重新赋值，语言层面根本拦不到，也不需要拦。

实测 44 个可变全局只有 **41 个 setter**，差额正是 `JR_FILTER` / `FS_FILTER` / `FX_FILTER` 这类就地改写的筛选对象（**这 3 个无 setter**）：
它们被 `core/router.js` / `views/fx.js` / `views/journal.js` 用 `.period = …` 就地改属性。
**看到「变量比 setter 多」时先按这张表对一遍**，不要急着补 setter ——
补了不会错，但会让人误以为这两个是历史遗漏。

> ⚠️ 反过来说：**不要给这类对象用「先整体替换、再就地改」的混合写法。**
> 一旦某处开始写个 `setJR_FILTER({...})`（这类 setter 现在**并不存在**，此处只是举例）、
> 另一处又只改属性，两边的修改会互相覆盖，
> 且没有报错。要么全走 setter，要么全就地改 —— 现状是后者，保持一致。

## 加东西改几处

| 要做的事 | 改哪里 |
| --- | --- |
| 加一个视图 | `core/catalog.js` 的 `VIEWS`（菜单）+ `registry.js` 的 `VIEW_RENDERERS`（取数/渲染）+ 新建 `views/xxx.js` |
| 让某个视图沉到底部一组 | `VIEWS` 那项加 `bottom: true`（渲染与排序都不用改） |
| 加 / 改设置标签 | `core/catalog.js` 的 `SETTINGS_TABS` + 新建 `views/settings/xxx.js` + `views/settings/index.js` 的 switch + 需要取数时 `views/settings/load.js` |
| **合并 / 改名设置标签** | 除了上一条，还要在 `catalog.js` 加 `TAB_ALIASES` 与 `canonicalTab()`，并让 `router.js` 的 settings decode 走 `canonicalTab(seg[1])` —— 否则用户收藏的旧深链（如 `#/settings/database`）会掉到兜底标签 |
| 调默认菜单顺序 | 改 `VIEWS` 的声明顺序。**用户拖过的顺序存在 `settings.navOrder`，不要去动它** |
| 视图要带 URL 参数 | `core/router.js` 的 `VIEW_ROUTES` 加一项 —— **encode 与 decode 写在同一个对象里** |
| 加一个按钮动作 | 去 `actions/<对应域>.js` 加一行 —— **先看 12 个分片哪个是它的域**，别往 `actions.js` 里塞（那里只剩委托与合并）。分片内键名撞了不会互相覆盖，但 `buildActions` 有 `assertNoDup` 会在启动时直接抛出来报出「谁撞了谁」 |
| 加一个状态字段 | `core/store.js`（变量 + setter） |
| 改图标 | 改 `icons/*.svg` 后**必须重跑** `node icons/render-icons.cjs`（PNG 不会自己跟着变） |
| 让某个文件离线可用 | `sw.js` 的 `SHELL`，并把 `VERSION` 加一 |

## PWA 与离线

装上之后是 standalone 窗口；**离线只能打开外壳，读不到数据**（`/api` 永远走网络）。
四条容易写反的纪律：

- 静态资源是**网络优先**（不是 stale-while-revalidate）：否则「改完代码刷新一次还是旧的」；
- `/api/**` **永不进缓存**：账目宁可报错，也不能给一份说不清是哪天的快照；
- **唯一例外是附件图**（`/api/attachments/{id}/view` 与 `/attachments-static/**`）：
  它的字节**终身不可变**，所以反过来走**缓存优先**、单开一个 `ledgerark-images-*`
  命名空间（不混进外壳缓存），登出时清掉。判据是 **URL 路径**，且分支必须排在
  `/api` 判断**之前** —— 两条写错都只是「永远不快」，不报任何错；
- 视图是**按需加载**的（`registry.js` 的 `lazy()`），所以「打开过的才进缓存」：
  离线时点一个没访问过的视图会是白屏。缓存配置本身**不用**为新增视图改。

细节（含图标怎么再生成、后端要配合的两个响应头、更新流程）见
[docs/核心/PWA 与离线策略.md](../docs/核心/PWA 与离线策略.md)。

## 记一笔弹窗（`forms/tx-form.js`）

六种形态（支出 / 收入 / 转账 / 兑币 / 买入 / 卖出）共用**一个**弹窗，页签常驻，
切页签只重建页签下面那一块 `#tx-fields`：

- 🚫 **不要写成「取快照 → `closeModal()` → 重开一个新弹窗」** —— 弹窗一关一开会把
  遮罩的 `fade` 与弹窗的 `pop` 两个动画重放一遍，用户看到的就是**整页闪一下**。
- 页脚的「保存 / 删除」**只绑一次**（页脚不参与重建），读外层那个 `cur` 拿当前形态；
  字段区每次重建后由 `bindFields()` 重新绑定。
- 买卖的金额公式只有一处：`tradeAmount(type, qty, price, fee)`（买 `+` 费、卖 `−` 费），
  数量 / 单价 / 费用任一变动都按它重算金额；反方向（手填金额）才反推单价。

`VIEW_ROUTES` 之所以把编码/解码放在一起：以前它们分处 `routeHash` / `applyRoute` 两条 if 链，
是手写对称逻辑，漏一侧的表现是「筛选刷新后静默丢失」——不报错、不白屏，最难查。

## 测试

```bash
python frontend/tests/e2e_test.py                     # 自起临时后端（临时库 + 独立端口）
python frontend/tests/e2e_test.py --base http://127.0.0.1:8877
```

> **Chrome 是自动定位的**：先看环境变量 `CHROME_PATH`，再按平台探测常见安装位置
> （macOS / Windows / Linux 都覆盖）。探测失败时脚本会打印该平台的 `CHROME_PATH` 写法，
> 直接照抄即可 —— **不要改脚本里的路径**。

覆盖：27 个视图（`VIEWS` 声明 18 项进侧栏 + 3 项底部（API 测试 / MCP 配置 / 设置）+ 6 项 `hidden`（对账 / 账户详情 / 版本历史 / 报表中心 / 回收站 / AI 全屏聊天页）；进侧栏的 18 项按账本类型过滤，个人账本实渲染 16 静态项 + 报表中心 1 项按面板动态生成 = **17 项**）、**8 个设置标签**（e2e 逐个遍历其中 **6** 个 —— `TABS` 未含 `ledgers` 账本管理，见 `e2e_test.py`）、深链刷新、**侧栏结构与拖动排序**（个人账本 **17 个主菜单项** + 底部独立一组
「设置」、底部那几行状态信息确已移除、合成 DragEvent 拖动后顺序变化 → 落库 `settings.navOrder`
→ **整页刷新后仍是新顺序**、`navOrder` 只含部分 id 时未排过的视图补在后面、清空后回落默认顺序）、
**侧栏折叠**（点击折叠按钮 → 侧栏缩为图标-only → 刷新后仍保持折叠状态）、
关键交互（记一笔弹窗 + 切页签不重开 + 买卖金额自动算 / 切主题 / 点账户进对账 / 点设置标签）、
**记一笔的字段顺序与币种过滤**（日期 → 金额 → 币种 → 账户；换币种后账户下拉重列、不一致的选中项被清空；
证券交易表单没有交易对象输入框，切回去时那个名字还在）、
**分类树的折叠与拖动**（折叠只改显隐、不整块重绘；拖到分类上 `depth` +1、拖到卡片标题行回落顶层）、
**账户分组管理已搬到账户页**（工具栏「新建分组」+ 每个分组行上编辑 / 删除成对）、
**财务报表科目分组展开/折叠**（默认折叠只看分组合计、点击标题展开看子账户明细、
「展开全部/折叠全部」按钮、合计/总计行始终可见）、**财务报表移动端响应式**
（≤680px 两栏退单栏、工具栏自然换行、隐藏冗余准则文字、精简说明、收紧卡片）、
**退役与合并后的老地址仍有落脚点**（`#/stats` → 总览、`#/settings/users` → 用户）、
**新增科目的性质 tab 动线**（五个 tab 是否带齐、换到「负债」后类型下拉是否只剩负债类、
换到「支出」后资金字段是否整块收起、标题是否跟着变成「新增分类」、保存后是否成为正式分类），
外加一条**静态校验**——模板里用到的 `data-act` 必须在动作表里有对应项
（浏览器点不到全部 159 个动作，全靠这条兜底）。

> 验「刷新后还在」这类断言必须用 `hard_reload()`（`Page.reload`）而不是 `visit()`：
> 后者走 `Page.navigate`，**目标 URL 与当前 URL 只差一个 hash 时是同文档导航**，
> 页面不重载、内存里那份（乐观更新过的）快照也还在 —— 断言会**假绿**。

最后一段是 **PWA**：清单与 `sw.js` 的响应头、图标的真实像素、Service Worker 激活与预缓存、
**附件图的缓存豁免**（离线命中 `ledgerark-images-*` / `/api` 其它路径仍只走网络 / 登出清掉），
以及**把后端进程杀掉之后页面还能不能从缓存自举**。⚠️ 那一段必须真的杀进程 ——
用 CDP 模拟断网骗不过 Service Worker 自己发的请求，写出来的会是假测试。
（附件图那几条**不真上传**：那会往配置的云盘写文件；改成从页面往缓存里塞一条假响应再离线取回。）

预期输出结尾：**全部修好时**是 `通过 453 项 / 失败 0 项` → `全部通过 ✅`。

> ✅ **2026-10-07 实测：全绿，零失败**（具体数字见上方「预期输出」）。
>
> 此前挂着的三条失败**已全部修掉**，逐条说明：
>
> | 原失败项 | 真身与修法 |
> | --- | --- |
> | `108 个动作表项都有人使用` → 未被引用 `recon-diff` | **真问题，已删动作**。`openFirstDiffBoard`（跳到最近一条差异）功能被账户卡片的「对账差异」徽标 + 「对账」按钮取代 ⇒ 删 `actions/recon.js` 的 `recon-diff` 键 + `views/recon.js` 的 `openFirstDiffBoard`（连带清理 `accById` / `DB` 两个未使用导入）。动作表 **108 → 107** |
> | `#/clouddrive` 整页加载后按配置显示「尚未启用」 | **尺子旧了**。2026-10-06 接入 WebDAV 时 `clouddrive.js:123` 已把 `webdav` 加进可用分支、配置也是 `engine: webdav`，而断言还写着「非 cloudreve ⇒ 该显示尚未启用」⇒ 页面走**正常分支**被误判。改成按「该引擎能不能有云盘管理页」分支。📌 2026-10-08 移除 Cloudreve 后可管理引擎只剩 `webdav`，分支条件随之收窄 |
> | `Cloudreve 四个输入框都带 .input` → 实际 8 个 | **尺子旧了，且写死个数必然被下次加字段打红**。2026-10-05 加「默认存储路径」、10-06 加 WebDAV 整组 4 个 ⇒ 变 8；10-08 移除 Cloudreve 又少 4 个 ⇒ 变 4。改成守不变量「**所有 `.field input` 都带 `.input`**」（`inputs == allInputs`），不再数个数。⚠️ 同一处的**探针 id** 也随引擎改过（`#storage-base-url` → `#storage-webdav-base-url`）—— 它对不上时 `if (!i) return {missing:true}` 会让断言**判红**（不是假绿），改 id 记得同步 |
>
> ⚠️ **关于后两条的教训**：它们不是代码 bug，是**断言把「当前配置」当成了「不变的前提」**。
> 接入 WebDAV 只改了页面没改断言，于是页面正确行为被判红 —— 与 PITFALLS 里
> 「文档/断言与代码语义相反」同类。**断言里凡出现具体个数与具体配置值，先问一句
> 「下次加字段 / 换引擎它会不会又红」**，会的话就别写死。
> 三次记录说明「既有债务」很容易变成「永远不查的借口」——
> 写下「与本次改动无关」之前先跑一遍，看它是不是其实已经好了。
>
> ⚠️ 这里此前挂着一段「实测 251 / 失败 3」的注记，三条都写着「与前端渲染改动无关」——
> **其中两条（主菜单 12≠10、默认顺序缺 `todo` / `clouddrive`）其实早已修好**，
> 断言里写的就是 12 与含新菜单的顺序，只是没人回来核。
> 第三条 `data-act="tasks"` 未实现是**校验脚本的误报**，不是代码问题：
> `views/todo.js` 的
> `<button data-act="${_tab === 'tasks' ? 'new-todo' : 'new-todo-rule'}">`
> 里 `'tasks'` 是**三元表达式的分支变量**，而静态校验把 `data-act` 属性值内部的
> 所有单引号字面量都当成了 action 名。已修（`e2e_test.py` 跳过 `=== 'x'` 右侧的字面量），
> **并已反向验证真漏实现仍会被抓出来** —— 假阳性比假阴性更危险，它会让整条校验失去牙齿。
>
> 这条教训值得记住：**「既有债务」这四个字很容易变成「永远不查的借口」**。
> 写下「与本次改动无关」之前先跑一遍，看它是不是其实已经好了；
> 反过来，写过的「全绿」也要定期回来复跑，否则它会变成另一种借口。

自起模式每轮换全新临时目录；回环请求一律绕代理（环境里的 `HTTP_PROXY` 会把 127.0.0.1 也代理掉）。

## 注意

`file://` 直接打开 `index.html` 会因 CORS 无法加载 ES Module —— 必须经后端托管
（或其它 HTTP 静态服务）。部署时前后端分离的话，设 `window.LEDGER_API_BASE`。

> 前后端分离部署时，`/api` 就不在前端同源下了：Service Worker 只管同源请求，
> 那条「离线时返回 503 + 人话」的兜底不生效，会退回 `api.js` 自己的
> 「无法连接后端服务」（提示措辞不同，功能一样）。离线外壳不受影响。

### 浮层组件不要长在 `#view` 里（`#drive-upload-dock`）

存储页（`#/clouddrive`）的上传进度浮窗挂在 `document.body` 下的 `#drive-upload-dock`，**不拼进 `#view` 的
innerHTML**。这不是风格偏好，是 `render()` 的机制决定的：

```js
export async function render() {
  renderShell();
  view.innerHTML = '<div class="empty">加载中…</div>';   // ← 每次渲染先把 #view 清空
  ...
  if (v.load) await v.load();                            // ← 还要再等一次网络往返
  v.render(view);
}
```

于是「把浮窗放进 `#view`」+「用 `requestRender()` 驱动进度」两条凑在一起 =
**每个进度回调都清一次屏、再重取一次列表**。实测（8MB 文件）：

| | 修复前 | 修复后 |
|---|---|---|
| 上传期间整页重渲染 | 25~32 次 | **1 次**（结束后刷新列表） |
| 上传期间 `driveList` 请求 | 26~33 次 | **1 次** |
| 浮窗「正显示着被清掉」 | 17~19 次 | **1 次**（且浮窗仍可见） |
| 只看到「加载中…」的采样占比 | 37%~58% | **0** |

用户看到的就是「页面反复刷成加载中、进度窗根本看不见、也就没有『停止任务』可点」。
正确做法：**浮窗自带容器 + 命令式更新**（`renderUploadDock()` 重画结构、
`patchUploadProgress()` 只改百分比那两个节点），进度回调里一次 `requestRender()` 都不打。

> 通用判据：**任何「生命周期长于一次视图重绘」的东西（进度条、Toast、上传队列、
> 播放器）都不该由 `requestRender()` 驱动**。`requestRender()` 的语义是「整个视图重来一遍」，
> 它必然销毁 `#view` 里的一切。

#### 失败原因要落在面板里，不能只靠 Toast

`toast()` **2.6 秒后自动消失**。而后端对「文件超过网盘前置代理的请求体上限（413）」
这类给的是**一整段可操作说明**（该改哪个 nginx 项、改成什么值），一闪而过等于没给。
所以失败时四件事一起做：

- `task.error` 挂在任务行下方（`.ut-error`，允许换行、给足行高，压成省略号等于没给）；
- **强制把面板打开**（`uploadPanelClosed = false`）；
- 面板标题计入失败数（`失败 1 · 完成 1/2`）—— 面板折叠时标题是唯一可见信息，
  只写「完成 0/1」会让人以为一切正常；
- 自动清空队列的条件**只含 `done` / `cancelled`**。原先含 `error`，于是
  「传一个大文件失败 → 2 秒后面板连原因一起消失」，回头想看看是哪个文件、为什么失败都没了。

#### `#toast` 的宽度：`width:auto` 会被拉伸到占满视口

`#toast` 是 `position:fixed` 的 flex 列容器，`width:auto` 时**不是**收缩到内容宽，
而是被拉伸到可用宽度 —— 实测 1280 宽的窗口里，**连「上传完成」这种 8 字提示都是一条
1258px 的横杠**，长报错更会横贯整屏。修法是 `width:fit-content` + `max-width` 两个都要
（前者收缩、后者保证长文案换行而不是撑破）：

```css
#toast{...;width:fit-content;max-width:min(420px,calc(100vw - 44px))}
```

实测（真实 `style.css` + 无头 Chrome）：短提示 220px、长报错 420×178px（换行 5 行、
`scrollHeight == clientHeight` 未被裁切），浅色 `rgb(224,74,74)/rgb(253,236,236)`、
深色 `rgb(255,123,123)/rgb(58,31,31)`，对比度均正常，页面无横向溢出。

