# PWA 与离线策略

> 目标只有一句话：**装到桌面上的那个图标，在没有后端的时候也打得开。**
> 它**不是**「离线记账」——账目数据一律实时向后端要，断网时宁可报错，也不给过期快照。
>
> 相关文件：`frontend/manifest.webmanifest` · `frontend/sw.js` · `frontend/js/core/pwa.js` · `frontend/icons/`

---

## 一、装上之后是什么样

| | 表现 | 由谁决定 |
| --- | --- | --- |
| 打开方式 | **standalone**：独立窗口，没有地址栏与标签页 | manifest 的 `display` |
| 图标 | 圆角渐变「记」；Android 上会被系统按自己的形状裁切 | `icons/*` + `purpose: maskable` |
| 名字 | 桌面显示「LedgerArk」，完整名「LedgerArk · 多币种记账」 | `short_name` / `name` |
| 主题色 | 状态栏 / 窗口边框跟随当前主题色（`--accent`） | `<meta name="theme-color">`，由 `core/theme.js::applyAccent()` 运行期改写 |
| 长按图标 | 三个快捷方式：流水 / 总览 / 投资 | manifest 的 `shortcuts` |
| 首次安装 | 需要 **https 或 localhost**。`http://<局域网IP>` 属于非安全上下文，装不了也注册不了 Service Worker | 浏览器策略 |

> 📱 **iOS 与 Android 不一样**：iOS 没有 `beforeinstallprompt`，也不认 maskable，
> 只能「分享 → 添加到主屏幕」；它读的是 `<link rel="apple-touch-icon">`（那张 180px 的，
> 底不透明，因为 iOS 会把透明区合成成黑底）。

---

## 二、四个文件各管什么

```
frontend/
├── manifest.webmanifest   声明「我是什么、长什么样」——纯数据，没有逻辑
├── sw.js                  Service Worker：唯一决定「离线能看到什么」的地方
├── icons/
│   ├── icon.svg           图标源（圆角，用于标签页 favicon 与 192/512）
│   ├── icon-maskable.svg  图标源（满幅 + 字缩小到安全区，用于 maskable 与 iOS）
│   ├── render-icons.cjs   ★ 把上面两个 SVG 光栅化成下面四个 PNG 的脚本
│   └── icon-192.png · icon-512.png · icon-maskable-512.png · apple-touch-icon.png
└── js/core/pwa.js         注册 / 更新提示 / 离线提示（只接线，不含业务）
```

**分工的边界**：`sw.js` 关心「缓存」，`pwa.js` 关心「什么时候提示用户」，`manifest` 只描述外观。
数据出入口始终只有 `core/api.js` —— `pwa.js` 一个请求都不发。

`pwa.js` 里的三件事都**刻意安静失败**：不支持就跳过，不弹窗、不阻塞启动。
非安全上下文下 `navigator.serviceWorker` 根本不存在，页面照常用，只是不能离线。

---

## 三、缓存策略：四类请求，四种做法

`sw.js` 的 `fetch` 里只有四条分支，顺序就是判定顺序：

| 请求 | 策略 | 为什么 |
| --- | --- | --- |
| **附件图片**（`/api/attachments/{id}/view` · `/attachments-static/**`） | **缓存优先**：命中直接回、不再发网络请求；未命中走网络，只在 200 且非 `no-store` 时落盘 | 纪律② 的唯一例外（字节终身不可变），见本节末尾 |
| `/api/**`（以及 `/api`） | **只走网络**。断网时返回 `503` + `{"detail": "离线：账目数据需要后端…"}` | 财务数据缓存一次就再也说不清「你看到的余额是哪天的」。给 503 而不是让它抛异常，是为了让前端那条统一错误处理能把它变成一句人话 |
| 导航（`mode === 'navigate'`） | **网络优先**，失败回落到缓存里的 `index.html` | 前端是 hash 路由，任何页面实际请求的都是 index.html |
| 静态资源（`document / style / script / image / font / manifest`） | **网络优先**，成功后顺手进缓存；失败读缓存 | 见下 |

> ⚠️ **附件图那条必须排在 `/api` 之前**。它两条路径里的 `/api/attachments/{id}/view`
> 也带 `/api` 前缀 —— 落到下面那条就被 `apiOnly` 拦走，豁免**静默失效**（不报任何错，
> 只是永远不快，DevTools 里也看不出异常）。e2e 的 `static_checks()` 把这个顺序钉死了。

> ⚠️ **只缓存同源资源**。`sw.js` 对 `url.origin !== self.location.origin` 的请求直接放行、不拦截。
> 今天**已经没有这样的资源**了 —— Chart.js 与 Gridstack 已在「首屏瘦身」里本地化到
> `frontend/vendor/`，与其它静态资源同源，走上面那条「网络优先 + 缓存兜底」；
> 又因为它们由 `index.html` 用 `defer` 每次随首屏请求，**首次在线访问之后就进缓存**，
> 离线时报表中心的图表与网格照样渲染得出来。
> 若将来又从 CDN 引东西，它会**静默地**缓存不到（外壳能开、那块功能渲染不出来）。

### 附件预览：`/api` 下唯一被允许缓存的端点（P0 2026-10-12 · P2 2026-10-13）

`/api/attachments/{id}/view` 与它的 302 落点 `/attachments-static/{file_key}` 是
上面那条「`/api` 一律只走网络」的**唯一例外**。缓存**三层、各自独立生效**（不是叠加，
生效范围各不相同：有的管普通网页、有的只管 PWA、有的两者都管）：

**第一层 · 浏览器 HTTP 缓存**（P0，全环境生效，包括**没有 Service Worker** 的
`http://` + 局域网 IP 非安全上下文）——由后端响应头承接：

| 响应头 | 值 | 谁发的 |
| --- | --- | --- |
| `Cache-Control` | `private, max-age=31536000, immutable` | 后端 `/view`（流式代理路径直接发；302 路径由落点 `serve_attachment` 发） |
| `ETag` | `"sha256-<hex>"`（复用附件表去重时落的 `sha256` 列；存量未回填的行不发） | 同上 |
| `If-None-Match` 命中 | `304`，零回源 | 流式代理路径在 `/view` 答；`local` 路径由落点答（浏览器跟随后对落点发条件请求） |

**为什么安全**：附件字节**终身不可变**——`file_key` 是 `att_` 随机名、上传后没有任何接口
能改写它指向的字节、内容去重复用的是同一个 `file_key`、软删除也不删物理文件。
`private` 而不是 `public`：文件是用户的私密凭证，中间任何共享缓存都不该存它。

**部署时的一条硬约束**：`deploy/nginx.conf` 必须给 `^/api/attachments/[^/]+/view$`
单开 location（已开）。`location /api/` 的 `add_header Cache-Control "no-store" always`
是**追加**语义——后端发了 `private, max-age=...` 之后 nginx 会再贴一个 `no-store`，
浏览器以 no-store 为准，**缓存静默失效**（症状：改了后端也没变快）。
账目接口仍一律不缓存，这条 location 只放行附件预览。

顺带说明：存量附件 `sha256` 只回填了 7/103（评估当时口径；本仓库当前库为 **8 行
附件 / 7 行有 `sha256`**），未回填的行**不发 ETag、只发
Cache-Control**——照样被浏览器缓存（`immutable` 下连刷新验证都省），
只是不参与 304 协商。回填脚本见评估报告 §八.3。

**第二层 · 后端读穿透磁盘缓存**（P1，2026-10-13，**全环境生效 —— 与浏览器缓存、
Service Worker 都无关**）：`/view` 的 webdav 流式代理
路径第一次回源后会把字节落到 `data/attachments-cache/`（`services/attachment_cache.py`），
之后同一个 `file_key` 直接读本地吐——慢挂载上同一张 7MB 图从 11.4s 降到 18ms 级。
它在**无 SW 的非安全上下文**（`http://` + 局域网 IP）同样生效，且对「换设备 / 换浏览器 /
首次访问」这类浏览器缓存帮不上的场景也有效。
缓存目录是**纯派生数据**（整个删掉只是下次预览重新回源），已进 `.gitignore`；
容积上限 `storage.cache_max_bytes`（默认 512MB，按 mtime 淘汰最旧的）。

**第三层 · Service Worker**（P2，2026-10-13，只在 PWA / `localhost` 等**安全上下文**生效）
——就是第三节表里的第 1 行：这两条路径在 `sw.js` 里走**缓存优先**，命中即回、
**不再发网络请求**，所以离线也能看已经浏览过的图。缓存落在**单独的**
`ledgerark-images-v1` 命名空间：不混进 `ledgerark-shell-*`（两摊各管各的，
图片不会把外壳挤出去），`activate` 也**不清**它（字节不可变，SW 升级没理由让用户重下），
条目上限 120 条（超了按 `keys()` 顺序丢最早的几条）。

三处判据错了都是**静默失效**，所以代码里钉死、e2e 里也钉死：

| 判据 | 正确写法 | 写错的后果 |
| --- | --- | --- |
| 匹配方式 | **URL 路径**（`/api/attachments/{id}/view` 与 `/attachments-static/**`） | 写成 `req.destination` 就**永远不命中** —— 前端取图走 `fetch()`，它的 destination 是**空串** |
| 分支位置 | 排在 `/api` 判断**之前** | 排后面会被 `apiOnly` 拦走，豁免静默失效（DevTools 里看不出异常） |
| 登出清理 | `logout()` → `pwa.js::clearImageCache()` → 给 SW 发 `CLEAR_IMAGE_CACHE` | 附件是 **per-user 私密凭证照片**，缓存按 URL 键控、不带身份 ⇒ 上一个人的照片留给下一个登录的人 |

> 缓存名只在 `sw.js` 里写一份，页面发消息让它自己清 —— 不在两个文件里抄同一个名字。
> 非安全上下文下 `navigator.serviceWorker` 不存在，`clearImageCache()` 直接返回，
> 也就不存在这份缓存要清。

> ⚠️ **别指望这一层治「列表页慢」。** 它省的是**重复访问的网络往返**，
> 省不掉**首屏的字节量**（衣柜一页仍是几 MB 一张的原图）——那是 P3 缩略图的事。

### 为什么**静态资源**是「网络优先」（而附件图反过来是缓存优先）

SWR（先给缓存、后台更新）在前端项目里是更常见的写法，但这个项目**不适合**：
它会让「改完代码刷新一次还是旧页面」——不报错、不白屏，只是你看到的是上一版。
这类「静默地看到旧内容」的坑，本项目在 `--reload` 那件事上已经踩过一次
（`WatchFiles detected changes` 打印了，代码却没生效）。
在线时多一个 SW 转发环节，本地与局域网都无感；离线时照样有缓存兜底 —— 没有理由换。

**附件图是唯一的例外，而且刻意反过来（缓存优先、连后台更新都不做）**：
「网络优先」防的是「代码变了你还看旧的」，而附件的字节**终身不变** ——
没有「旧版本」这回事，那还发那个网络请求干什么。判据是「这份内容有没有可能变」：
**会变的走网络优先，不会变的走缓存优先**。

### 预缓存清单为什么不列全所有 js 模块

`SHELL` 只列了 10 项（首页 / 样式 / 入口脚本 / 清单 / 图标）。
理由是：**只有「打开页面就已经在用的那几个文件」值得预缓存**，其余交给运行期缓存
（`networkFirst` 里那次 `cache.put`）—— `catalog.js` 里那张 `VIEWS` 静态表列了 28 个视图，
但视图模块是 `registry.js` 按需 `import()` 的：**切过去那一下才下载，下载成功就进缓存**。
手工维护一份 40+ 行的清单只会和代码脱节 —— 那种清单最后一定会少几个文件，
而少的那几个恰恰是某个视图才会用到的。

> ⚠️ **按需加载的代价：没打开过的视图不在缓存里，离线点进去是白屏。**
> 视图（`registry.js` 的 `lazy()`）与两个非视图模块（登录首屏 `core/auth-view.js`、
> 组件选择器 `views/reports/widget-picker.js`）都适用这一条。
> 六只 AI 吉祥物 `js/mascots/<id>.js` 2026-10-25 起同样按需加载（首屏只拉选中的那只，
> 其余等打开选择器）：离线时**当前那只仍在缓存里**（启动时就拉过），
> 但**没打开过的那几只卡片是一片空白** —— 连 2D 兜底图都画不出来，因为
> 兜底用的 `full` 就在那个没下载到的文件里。
> 这不是缓存策略能补的（要补的正确做法是在空闲时把要用的视图逐个 `import()` 预热，
> 而不是往 `SHELL` 里手抄清单）。
>
> 反过来，`index.html` 里那两个 **`defer` 引入的引擎**（`vendor/chart.umd.min.js` ·
> `vendor/gridstack-all.js`）**每次都随首屏请求**，所以首次在线访问之后就在缓存里了 ——
> 离线时报表中心的图表与网格**能**渲染出来（它们曾经是 CDN 上的跨域资源，
> 那时确实缓存不到；已在「首屏瘦身」里本地化，见 `frontend/vendor/README.md`）。

---

## 四、后端要配合的两件事

都在 `backend/app/main.py` 的静态托管那一段，两件都是**浏览器不会报错、只会静默不生效**的：

1. **`.webmanifest` 的 MIME**。Python 的 `mimetypes` 表里没有这个后缀，
   StaticFiles 会发成 `application/octet-stream`，浏览器据此拒绝把它当清单解析
   （表现：图标能进桌面，但名字不对 / 装不上）。→ `mimetypes.add_type(...)`。
2. **`/sw.js` 的响应头**。`Cache-Control: no-cache`（浏览器查更新时本来会绕过 HTTP 缓存，
   中间有代理时不一定）+ `Service-Worker-Allowed: /`（把作用域钉在根路径，
   免得有人挪动这个文件后作用域静默缩到子目录）。

> ⚠️ 这两条路由必须注册在 `app.mount("/", StaticFiles(...))` **之前**：
> Starlette 按注册顺序匹配，挂在根上的 StaticFiles 会把后注册的路径一并吞掉。
> 两者都带 `include_in_schema=False` —— 它们不是接口，
> 也不该让 `routers/README.md` 那个「路径 170 条 / 操作 248 个」的实测值漂移。

---

## 五、更新流程

```
改代码 → 用户下次打开（在线）→ 静态资源走网络，拿到的就是最新的
                ↓
        sw.js 本身变了（或浏览器定期查更新时发现它变了）
                ↓
   新 SW 安装 → state === 'installed' 且页面已有 controller
                ↓
   toast「已更新到新版本，刷新页面后生效」 + 向新 SW 发 SKIP_WAITING
```

- 预缓存只影响**离线时那份外壳有多新**，不影响在线。
- 因此 **`VERSION` 只在动了 `SHELL` 清单里的文件时才需要加一**（换了首页、样式、入口脚本的结构）。
  日常改业务代码不用动它 —— 在线永远是网络优先。
- 不去做「自动刷新页面」：用户可能正开着「记一笔」表单，后台重绘会把它冲掉。
  提示 + 交回给用户，和 `pwa.js` 里「网络恢复后不自动重拉数据」是同一条理由。

---

## 六、改东西时的注意

| 你要做的事 | 改哪里 |
| --- | --- |
| 改图标 | 只改 `icons/icon.svg` / `icon-maskable.svg`，然后 `node frontend/icons/render-icons.cjs` 重新光栅化（**必须重跑**，PNG 不会自己跟着变） |
| 加一个要离线可用的外壳文件 | `sw.js` 的 `SHELL`，并把 `VERSION` 加一 |
| 改离线行为 | `sw.js`（策略）与 `js/core/pwa.js`（提示 / 清缓存），两边别串味 |
| 改附件图的缓存范围 | `sw.js` 的 `IMAGE_PATHS` —— 想放行第二条路径，先回答「它凭什么不会过期」，答不上来就别加 |
| 加一个新视图 | `catalog.js` 的 `VIEWS` + `registry.js` 的 `VIEW_RENDERERS`；**缓存不用管**（切过去那次就进缓存）。但要注意它**离线时只有在访问过之后才可用** |

> ⚠️ **图标源里别写「连续两个减号」**。XML 注释不允许出现 `--`，连 CSS 变量名
> （比如 `--accent-grad`）写进注释都会让整张 SVG 解析失败。Chrome 不会报错，
> 它会直接把页面换成解析错误提示 —— 光栅化出来的「图标」就是那张错误页。
> `render-icons.cjs` 里已经加了「根元素必须是 &lt;svg&gt;」的断言，就是为了让这种情况当场报错。

> ⚠️ **别把 `/api` 缓存进 Service Worker**。缓存一次，之后刷新页面看到的都是那一刻的余额，
> 而且没有任何提示 —— 比直接报错危险得多。
> 到今天为止**只有一个例外**：附件预览（`/api/attachments/{id}/view` 与 `/attachments-static/`），
> 理由是它的字节**终身不可变**（`att_` 随机名 + 只软删不删物理文件 + 去重复用同一个 key）。
> 想加第二个例外，先按上面那条「它凭什么不会过期」自问一遍。
> （层与层的关系见第三节末尾：浏览器 HTTP 缓存那层 P0 全环境生效，SW 这层 P2 只在安全上下文生效。）

---

## 七、怎么验证

```bash
# 1. 前端 e2e 的第 7 段（含「杀掉后端仍能从缓存自举」与 §7c 的附件图豁免）
python frontend/tests/e2e_test.py

# 2. 附件缓存头 / ETag / 304 回归（P0，不需要起服务）
cd backend && python tests/attachment_cache_test.py

# 3. 只重新生成图标 + 看它们对不对
node frontend/icons/render-icons.cjs
```

浏览器里手查：DevTools → **Application**
→ *Manifest*（有没有报错、图标有没有解析出来）
→ *Service Workers*（active 状态、勾 Offline 后刷新，页面应当还能立起来）
→ *Cache Storage* → `ledgerark-shell-*`（清单里那 10 项应当都在）；
预览过附件图之后还会多出 `ledgerark-images-v1`，**登出后它应当消失**。

e2e 里那一段为什么这么写（都是「静默失效」的场景）：

- manifest 的 **MIME** 与 `sw.js` 的两个响应头：错了浏览器不报错，只是不给装；
- 每张图标的**实际像素**要和清单里 `sizes` 一致（声明 512 实际 180 的话，桌面图标会被拉糊）；
- **真的把后端进程杀掉**再刷新，而不是用 CDP 模拟断网 ——
  CDP 的网络模拟作用于页面那次会话，**骗不过 SW 自己发的请求**，
  用模拟断网写出来的「离线测试」其实一直在走网络，是一条假测试。
- 附件图豁免的四条（§7c）也是在**后端已经停掉**之后验的。**故意不真上传**——
  那会往配置的云盘写文件（冒烟测试不往外发东西，同 §6d），改成从页面直接往
  `ledgerark-images-v1` 里塞一条假响应，再把它取回来：取不回来只可能是分支没生效
  （旧版会落到 `/api` 那条、拿到 503）。同一段里顺带验「`/api` 其它路径仍然只走网络」
  与「登出能把它清掉」——**三条一起验才有意义**，单看「能取到图」区分不出是缓存给的
  还是网络给的。
- 另有两条**不需要浏览器**的静态校验（`static_checks()`）：SW 里附件图那条分支
  **必须在 `/api` 判断之前**、判据必须是 `url.pathname` 而不是 `req.destination` ——
  这两条写错都不报错、只是永远不快，所以钉在源码上。

---

## 八、明确不做的事

| 不做 | 理由 |
| --- | --- |
| 离线写入 / 后台同步（Background Sync） | 记账是「读多写少且要求确定」的场景，排队补写会把「钱到没到」变成薛定谔状态。写失败就是失败，让用户重来 |
| 推送通知（Push） | 没有服务端事件源，也没有要推的事 |
| 页面内「安装」按钮 | 桌面 Chrome 地址栏自带安装入口，Android 有 `beforeinstallprompt` 的默认路径；自建按钮要处理 `appinstalled`、iOS 无 API 的降级文案，收益不抵复杂度 |
| 给 PWA 引入构建工具（Workbox / Vite PWA 插件） | `sw.js` 就这一个文件、没有构建步骤，手写比配插件更好读；插件的默认策略恰恰是 SWR，与上面第三节的选择相反 |

---

## 附：图标再生成

```bash
node frontend/icons/render-icons.cjs        # 需要 Node ≥ 22 与本机 Chrome
CHROME_PATH=/path/to/chrome node frontend/icons/render-icons.cjs   # Chrome 不在默认位置时
```

它做的事：用系统里已装的 Chrome（headless + CDP）把两个 SVG 按视口大小光栅化，
产出 `icon-192.png` / `icon-512.png` / `icon-maskable-512.png` / `apple-touch-icon.png`。

为什么不用 Pillow / sharp / ImageMagick：前端是零依赖的，为了四张图标引入图像库不划算；
而 Chrome 本来就是这些 SVG 的最终渲染器（含中文字体回退），
让它按视口尺寸渲染，拿到的就是浏览器里真正会长成的样子。
