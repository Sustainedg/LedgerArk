# 前端

纯渲染层：**没有构建步骤**，用浏览器原生 ES Module，由后端按 `server.serve_static` 同源托管。

- 不出现业务逻辑（余额、周期、统计全在后端算好下发）
- 不出现 `localStorage`，数据出入口只有 `js/core/api.js`
- 不做字段映射（后端字段名与前端一致，camelCase）

## 目录

```
index.html            骨架 + 一个 <script type="module">
css/style.css         样式
tests/e2e_test.py     前端渲染冒烟（无头 Chrome + CDP）
js/
  app.js              入口：启动、顶栏交互
  actions.js          动作表：`data-act` → 处理函数
  registry.js         视图注册表：取数 + 渲染
  core/               基础设施（无业务语义）
    api.js            后端接口客户端，唯一数据出入口
    store.js          ★ 运行期状态：所有后端快照 + 派生读取
    session.js        会话加载：拉快照 → 应用主题 → 重绘
    catalog.js        视图目录：一级菜单 / 设置标签（纯数据）
    router.js         hash 子链接路由（含视图路由表）
    render-hook.js    渲染钩子：打破「底层要触发重绘」的循环依赖
    dom.js format.js image.js notify.js modal.js theme.js
  ui/                 跨视图复用的展示片段
    charts.js tx-common.js form-controls.js selection.js
  views/              一个视图一个文件（settings 标签再分子目录）
  forms/              模态表单
```

## 依赖方向

```
app → registry / actions → views → forms → ui → core
```

**core 不允许反向依赖 ui / views / registry。** 这条靠两件事守住：

1. `core/store.js` 只放状态与派生读取，取完要「应用主题 + 重绘」的编排放在 `core/session.js`
   —— 否则 store 会同时依赖 theme 与 render，两头成环。
2. 底层需要触发重绘时调用 `requestRender()`（`core/render-hook.js`），
   真正的 `render` 由 `app.js` 启动时注入。这是回调，不是事件总线。

改完后值得跑一遍依赖检查：确认 `core/*` 没有 import `ui/`、`views/`、`registry.js`。

## 状态

22 个可变全局 + 7 个集合全部收在 `core/store.js`。ESM 的 import 绑定是**只读**的，
所以别的模块写不了 `DB = ...` —— 必须走 `setDB(...)`。这层约束由语言保证，不是靠约定。

> 因此存留一条硬规则：**新增可变状态时，setter 也要一并加**，
> 并且赋值不能写成 `if (x) FOO = 1;` 这种行内形式（正则批量替换会漏，
> 而 ESM 只在运行到那一行时才报错，静态检查抓不到）。

## 加东西改几处

| 要做的事 | 改哪里 |
| --- | --- |
| 加一个视图 | `core/catalog.js` 的 `VIEWS`（菜单）+ `registry.js` 的 `VIEW_RENDERERS`（取数/渲染）+ 新建 `views/xxx.js` |
| 视图要带 URL 参数 | `core/router.js` 的 `VIEW_ROUTES` 加一项 —— **encode 与 decode 写在同一个对象里** |
| 加一个按钮动作 | `actions.js` 的表里加一行 |
| 加一个状态字段 | `core/store.js`（变量 + setter） |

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

覆盖：8 个一级视图、8 个设置标签、深链刷新、关键交互（记一笔弹窗 + 切页签不重开 +
买卖金额自动算 / 切主题 / 点账户进对账 / 点设置标签）、**新增科目三层动线**（选「支出」后
资金专属字段是否收起、父科目下拉是否整棵换成支出树、保存后是否成为正式分类），
外加一条**静态校验**——模板里用到的
`data-act` 必须在动作表里有对应项（浏览器点不到全部 60 多个动作，全靠这条兜底）。

预期输出结尾：`通过 110 项 / 失败 0 项` → `全部通过 ✅`（2026-09-16 实测）。

自起模式每轮换全新临时目录；回环请求一律绕代理（环境里的 `HTTP_PROXY` 会把 127.0.0.1 也代理掉）。

## 注意

`file://` 直接打开 `index.html` 会因 CORS 无法加载 ES Module —— 必须经后端托管
（或其它 HTTP 静态服务）。部署时前后端分离的话，设 `window.LEDGER_API_BASE`。
