/* ============================================================
 * LedgerArk · Service Worker（离线外壳）
 * ------------------------------------------------------------
 * 目标只有一个：**装到桌面上的那个图标，在没有后端的时候也能打开**，
 * 并且不要拿旧数据糊弄人。所以它做的是「App Shell 缓存」，不是「离线记账」。
 *
 * 三条缓存纪律（改动前先读一遍，很容易顺手写反）：
 *   ① 只拦 GET + 同源 + 静态资源（document / style / script / image / font / manifest）；
 *   ② `/api/**` **一律不进缓存** —— 账目数据宁可报错，也不能给一份过期快照：
 *      离线时返回 503 + JSON，前端那条统一的错误处理会把它变成一句人话的提示；
 *   ③ 静态资源走「**网络优先** + 缓存兜底」，不用 stale-while-revalidate：
 *      后者会让「改完前端刷新一次还是旧代码」，这个项目已经为此排查过不止一次。
 *
 * ② 的**唯一例外**：附件图片（2026-10-13 P2）。
 *   `/api/attachments/{id}/view` 与它 302 的落点 `/attachments-static/**` **进缓存** ——
 *   这些字节**终身不可变**（`att_` 随机名 + 只软删不删物理文件 + 去重复用同一个 key），
 *   缓存它等于缓存一张常量图，不存在「给了一份过期快照」的问题；换来的收益是
 *   PWA 下重复访问**零网络**、断网也能看已经浏览过的图（与「离线外壳」的目标自洽）。
 *   它们**单开** `ledgerark-images-*` 命名空间，绝不混进外壳缓存，
 *   `activate` 也**不清**它（字节不可变，SW 升级没有理由让用户重下），
 *   登出时由页面发 `CLEAR_IMAGE_CACHE` 整体清掉（附件是 per-user 私密数据）。
 *   ⚠️ 判据是 **URL 路径**，不是 `req.destination` —— 前端取图走 `fetch()`，
 *   它的 destination 是**空串**（`CACHEABLE` 集合永远接不住它）。
 *   所以这条分支必须排在下面 `/api` 判断**之前**，否则会被 `apiOnly` 拦走。
 *
 * ⚠️ 改了 index.html / css / js 之后，如果是**结构性**改动（换了预缓存清单里的文件），
 *    把 VERSION 加一。日常改代码不用动 —— 在线永远是网络优先，拿到的就是最新的；
 *    VERSION 只决定「离线时那份外壳有多新」。
 *
 *   2026-10-09 v1 → … → v15：每一步都因为 `css/style.css` 在 SHELL 清单里且被改过
 *   （资产表单精简 / 详情页流水按月折叠 / 月份小计 / 流水详情弹窗 / 附件墙挂回详情页 / 关联规则改条件行 / 资产封面与字段显示 / 资产页分组与折叠 / 资产设置子页），按上面那条纪律加一。
 *   2026-10-10 v16：资产设置子页拆成两个标签 + 详情页自定义信息改软性磁贴（`style.css` 又被改过）。
 *   2026-10-16 v17：AI 聊天 FAB 支持拖拽移动 + 移动端全屏聊天页（`style.css` + `global-chat.js` 被改过）。
 *   2026-10-16 v18：移动端聊天页修复 —— 打开不自动弹输入法 + 面板高度不再与视口脱节。
 *   2026-10-16 v19：移动端面板 height/max-height 未覆盖桌面端 520px，补上 height:auto。
 *   2026-10-19 v20：负债管理页移动端适配（`style.css` 加了 .liab-* 一整段布局与
 *   680px 重排 —— `style.css` 又被结构性改过，按纪律加一）。
 *   2026-10-20 v21：分析报表移动端优化 —— `style.css` 加了 ai-panel 的 680px
 *   媒体查询段与 .mobile-preview 预览容器（结构性变更，按纪律加一）。
 *   2026-10-21 v22：API 测试页 —— `style.css` 加了 .api-resp / .badge.success /
 *   .badge.error（结构性变更，按纪律加一）。
 *   2026-10-21 v23：AI 助手模块 —— `style.css` 加了 .ai-fab / .ai-panel 整段，
 *   `js/app.js` 加了 initAiAssistant 调用，新增 `js/core/ai-assistant.js` +
 *   `js/views/settings/ai.js`（结构性变更，按纪律加一）。
 *   2026-10-21 v24：修复 `style.css` 一处**预先存在的括号损坏** —— 侧栏抽屉那个
 *   `@media (max-width:680px)`（原 3840 行）的闭合 `}` 被误删成两个空格，
 *   导致其后所有顶层样式（财务报表 .fs-*、.api-resp、.badge.*、.ai-fab 等）
 *   全被吞进该媒体查询，只在 ≤680px 生效、桌面端完全失效。
 *   补回 `}` 后全文件括号平衡（depth 0），并修好 AI 悬浮图标"无样式"问题。
 *   2026-10-21 v25：AI 聊天面板**鼠标点不动**修复 —— `#ai-fab-root` 是
 *   `pointer-events:none`，重写该段时漏了 `#ai-fab-root > *{pointer-events:auto}`
 *   （只给 .ai-fab 单独加了 auto），面板因此继承 none、整个点不了。
 *   补回通配规则 + 给 .ai-panel 显式加 auto（结构性变更，按纪律加一）。
 *   2026-10-21 v26：AI 三处修复 —— ①设置齿轮改用 navTo（原 setUrl('settings/ai')
 *   少了 '#/'，被当成相对路径跳到 /settings/ai 整页 404）；②「测试连接」不再先
 *   `reload()`（重绘会让结果容器变游离节点 ⇒ 点了没反应）；③后端
 *   `domain/context.build_context` 用了不存在的 `account_type`，抛异常中断 SSE
 *   （前端只看到 network error）—— 已改用 `is_funding_account` / `leaf_ids`
 *   两个唯一判据，并给流包了一层「异常转 error 事件」。
 *   `index.html` 的 `?v` 19→20（ai-assistant.js 在 app.js 静态 import 图里）。
 *   2026-10-21 v27：**多 Agent 框架** + 对话等待提示 ——
 *   ①后端新增框架注册表（`services/frameworks.py`）与 DeepSeek Harness
 *     子进程驱动（`services/dsh.py`，`dsh --profile headless --json`），
 *     路由按 `ai_framework` 分派，新增 `GET /api/ai-assistant/frameworks`；
 *   ②设置页「AI 助手」标签改成**框架卡片 + 动态字段**（选项由后端下发）；
 *   ③对话面板加「正在思考 / 正在调用工具」提示、推理折叠块、发送键兼作停止键。
 *   `style.css` / `js/core/ai-assistant.js` / `js/views/settings/ai.js` 均结构变更；
 *   `index.html` 的 `?v` 20→21。
 *   2026-10-21 v28：**API 测试页补「接口列表」** —— 运行时读后端
 *   `/openapi.json`，按 tag 分组列出全部接口（含路径/查询参数与必填标记），
 *   点一行即填入方法 + 路径；`style.css` 加了 `.api-cat-*` 一整段
 *   （结构性变更，按纪律加一）。`views/api-test.js` 是 registry **按变量路径
 *   懒加载**的视图，不在 `app.js` 的静态 import 图里 ⇒ `index.html` 的 `?v` 不动。
 *   加一之后已装 PWA 的访问者会收到「已更新到新版本」提示并**立刻**换新 SW
 *   （旧缓存被清掉）—— 顺带治「后端重启那几秒里刷新，SW fetch 失败回落到旧缓存，
 *   于是页面一直跑内存里的旧 JS」这个反复出现的现象。
 *   2026-10-21 v29：**AI 助手两处优化** ——
 *   ①「刷新时正在进行的对话就没了」：前端把当前会话 id 按账本记进
 *      `localStorage`（`ai_active_conv:<ledgerId>`），刷新后自动重开面板并恢复同一
 *      会话；恢复失败**不再静默**（面板里常驻错误条 + 一次性 toast）。
 *      后端 `orchestrator` 把落库从「跑完才写」改成边流边写 + `finally` 收尾
 *      （用户消息写入即提交），治「流式中刷新 ⇒ 这一轮回复永久丢失」。
 *   ②新增**全屏聊天页** `#/ai_chat`（`views/ai-chat.js`，不进侧栏，由弹窗头部的
 *      放大按钮进入）：左栏历史会话列表（切换 / 删除 / 清空）+ 右栏消息与输入，
 *      与弹窗共用 `core/ai-assistant.js` 抽出的**模块级单例控制器**（不复制一份
 *      聊天实现）。`style.css` 加了 `.ai-chat-*` 一整段、`index.html` 的 `?v`
 *      21→22（`core/ai-assistant.js` 在 `app.js` 的静态 import 图里）。
 *   2026-10-24 v30：**移动端 AI 悬浮球拖不动**修复 —— `createFab` 的拖拽
 *   原来只绑 mousedown/mousemove/mouseup，触摸屏不产生这些事件。改用
 *   Pointer Events（pointerdown/pointermove/pointerup）统一鼠标/触摸/手写笔，
 *   并给 .ai-fab 加 `touch-action:none` 防止浏览器抢手势（滚动/缩放）。
 *   `style.css` + `js/core/ai-assistant.js` 均改，`index.html` 的 `?v` 22→23。
 *   2026-10-24 v31：**API Token 显隐 / 复制改成图标按钮** —— 文字「显示 / 隐藏 / 复制」
 *   换成眼睛（含划线眼睛）与剪贴板 SVG；并且**旧 Token（api_token_encrypted=NULL、
 *   明文没留存）也照常渲染这两枚图标**，只是加 `.is-dim` 置灰 + 点击 toast 说明
 *   「先点重置」。原实现对旧 Token 只留一句提示、控件整个不渲染，用户因此找不到
 *   按钮。`style.css` 加 `.btn.sm.icon` / `.token-ico` 一小段（结构性变更，按纪律加一）；
 *   `profile.js` 是**懒加载**视图，不在 `app.js` 静态 import 图里 ⇒ `index.html` 的 `?v` 不动。
 *   2026-10-24 v32：**AI 弹窗不再刷新自动弹出** + **AI 回复 Markdown 渲染**。
 *   2026-10-25 v33：系统更新功能 —— 设置→系统设置→系统信息卡片新增「检查更新」
 *   与「立即更新」按钮（后端 /api/system/check-update + /api/system/update），
 *   `actions/storage.js` + `views/settings/storage.js` + `core/api.js` 结构变更，按纪律加一。
 *   ① `restoreActiveConversation` 去掉 `openPanel()`（成功 / 失败两处）—— 只恢复
 *     会话到内存，面板等用户点悬浮球才开（用户要求）。
 *   ② 助手消息从 `escapeHtml` 改走 `core/ai-render.js` 的 `renderAiContent`（Markdown
 *     + 可扩展组件管线：```chart / ```map 等围栏按注册表分发）；`core/markdown.js`
 *     加 GFM 表格。`style.css` 加 `.ai-md` 作用域 + `.md-table` + `.ai-component`。
 *   `ai-render.js` 是新文件、在 `app.js` 静态 import 图里（经 ai-assistant.js），
 *   `index.html` 的 `?v` 23→24。
 *   2026-10-30 v34：品牌 Logo 重新设计 —— 账本+方舟+硬币图形替代纯「记」字。
 *   `style.css` `.brand-logo` 改 `::before` data URI 图形；`icon.svg` /
 *   `icon-maskable.svg` 及衍生 PNG 全部重绘。SHELL 里 6 个文件被改过，按纪律加一。
 *   `core/auth-view.js` 6 处 brand-logo 文字清空（在 app.js 静态 import 图里），
 *   `index.html` 的 `?v` 26→27。
 * ============================================================ */

const VERSION = 'v34';
const CACHE = `ledgerark-shell-${VERSION}`;

/* 预缓存清单：只为「离线首屏」服务，**不追求列全所有模块**。
   其余模块交给运行期缓存（`networkFirst` 里那次 `cache.put`）——
   视图是 `registry.js` 按需 `import()` 的，切过去那一下才下载、下载完就进缓存。
   六只吉祥物 `js/mascots/<id>.js` 2026-10-25 起同为按需加载（首屏只拉选中的那只），
   打开过选择器才下载其余五只 —— 与视图同一条纪律：**没打开过的离线不可用**。
   手工维护一份 40+ 模块的清单只会和代码脱节。 */
const SHELL = [
  './',
  './index.html',
  './manifest.webmanifest',
  './css/style.css',
  './js/app.js',
  './icons/icon.svg',
  './icons/icon-192.png',
  './icons/icon-512.png',
  './icons/icon-maskable-512.png',
  './icons/apple-touch-icon.png',
];

/* 能进缓存的请求类型。其余（fetch/json/……）一律放行不管：
   接口数据在 /api 下，其它 JSON 请求也没有缓存价值。 */
const CACHEABLE = new Set(['document', 'style', 'script', 'image', 'font', 'manifest']);

/* ------------------------------------------------------------
 * 附件图片：② 的唯一例外（见顶部说明），单开一份缓存
 * ------------------------------------------------------------ */
const IMAGES_CACHE = 'ledgerark-images-v1';

/* 条目上限。Cache Storage 不会自己清、浏览器的淘汰时机也不可控，
   所以自己兜一道：超了按 `keys()` 返回顺序丢最早的几条（近似插入序）。
   120 条 ≈ 几页衣柜的量级；真到几千张图时该上的是缩略图（P3），不是把这个数调大。 */
const IMAGES_MAX_ENTRIES = 120;

/* 匹配的是**路径**（不是 destination）：
   · `/api/attachments/{id}/view` 带鉴权取字节（前端 thumbUrl() 走这条）
   · `/attachments-static/{file_key}` 上面那条 302 的落点；直接开这个地址也会命中 */
const IMAGE_PATHS = [/^\/api\/attachments\/[^/]+\/view$/, /^\/attachments-static\//];

function isAttachmentImage(pathname) {
  return IMAGE_PATHS.some(re => re.test(pathname));
}

/* ------------------------------------------------------------
 * 安装：把外壳灌进缓存
 * ------------------------------------------------------------ */
self.addEventListener('install', event => {
  event.waitUntil(precache());
});

/**
 * ⚠️ 这里**刻意用 `for...of` 顺序下载，不要改成 `Promise.all` 并发**。
 *
 * 实测（Chrome 152 / Windows）：10 个 `cache.add()` 并发时，安装的 promise 会挂住不
 * resolve，浏览器最后把这个 worker 判成 redundant。症状非常隐蔽 ——
 * **注册成功、缓存建好了、但里面是空的、Service Worker 永远不激活，控制台一行错都没有**
 * （`navigator.serviceWorker.ready` 也跟着永远不 resolve，谁 await 它谁一起挂）。
 * 而同一个清单顺序下载，连续跑都是绿的。10 个小文件不到 100ms，
 * 不值得为这点时间换回一个「偶发离线白屏」。
 *
 * 最外层再兜一层 catch：预缓存整体失败也必须让 install **成功** ——
 * 宁可退化成「在线能用、离线打不开」，也不要留下一个卡在 installing 的注册。
 */
async function precache() {
  try {
    const cache = await caches.open(CACHE);
    for (const url of SHELL) {
      try {
        // cache:'reload' —— 绕开 HTTP 缓存，确保拿到的不是浏览器里那份旧的
        await cache.add(new Request(url, { cache: 'reload' }));
      } catch (err) {
        // 单个文件缺失不该让整次安装失败（少一张图标就装不上 SW，代价太大）
        console.warn('[sw] 预缓存跳过：', url, err);
      }
    }
  } catch (err) {
    console.warn('[sw] 预缓存整体失败，降级为在线可用：', err);
  }
}

/* ------------------------------------------------------------
 * 激活：清掉旧版本缓存，并立刻接管已打开的页面
 * ------------------------------------------------------------ */
self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    try {
      const keys = await caches.keys();
      // 顺序删除，理由同上面 precache()：这个文件里不并发操作 Cache Storage
      for (const k of keys) {
        if (k.startsWith('ledgerark-shell-') && k !== CACHE) await caches.delete(k);
      }
      await self.clients.claim();
    } catch (err) {
      // 清不掉旧缓存不该让「接管页面」也一起失败（离线外壳还能用）
      console.warn('[sw] 激活阶段清理失败：', err);
    }
  })());
});

/* 页面侧发来的消息：
 *   SKIP_WAITING      ⇒ 立刻换新版（否则要等所有标签页关掉）
 *   CLEAR_IMAGE_CACHE ⇒ 登出时把附件图缓存整体清掉（附件是 per-user 私密数据，
 *                       不能留给下一个在这台机器上登录的人）
 */
self.addEventListener('message', event => {
  const msg = event.data;
  if (!msg) return;
  if (msg.type === 'SKIP_WAITING') self.skipWaiting();
  if (msg.type === 'CLEAR_IMAGE_CACHE') event.waitUntil(caches.delete(IMAGES_CACHE));
});

/* ------------------------------------------------------------
 * 请求分发
 * ------------------------------------------------------------ */
self.addEventListener('fetch', event => {
  const req = event.request;
  if (req.method !== 'GET') return;                       // 写入永远直连后端

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;        // 跨域（CDN 等）不碰
  if (req.headers.has('range')) return;                   // 分段请求：缓存里给不出 206

  /* 附件图片：② 的唯一例外（见顶部说明）。判据是**路径**，不是 destination。
     ⚠️ 必须排在下面 /api 判断**之前** —— 它两条路径里的 `/api/attachments/{id}/view`
     也是 /api 前缀，落到 apiOnly 就被拦走了（缓存豁免直接失效，且不报任何错）。
     另一条 `/attachments-static/**` 不在 /api 前缀下，靠同一个判据一起接住。 */
  if (isAttachmentImage(url.pathname)) {
    event.respondWith(imageFirst(req, event));
    return;
  }

  if (url.pathname === '/api' || url.pathname.startsWith('/api/')) {
    event.respondWith(apiOnly(req));
    return;
  }

  if (req.mode === 'navigate') {
    event.respondWith(navigateFirst(req));
    return;
  }

  if (!CACHEABLE.has(req.destination)) return;            // 其它类型：不缓存，直接放行

  event.respondWith(networkFirst(req));
});

/* ------------------------------------------------------------
 * 策略实现
 * ------------------------------------------------------------ */

/** 离线时统一的 503：**说得清原因**，而不是让 fetch 抛异常
 *  （前端那条统一错误处理会把它变成一句人话的提示）。 */
function offlineJson() {
  return new Response(
    JSON.stringify({ detail: '离线：账目数据需要后端，请检查服务是否已启动', kind: 'Offline' }),
    { status: 503, headers: { 'Content-Type': 'application/json; charset=utf-8' } },
  );
}

/** 接口：只走网络。 */
async function apiOnly(req) {
  try {
    return await fetch(req);
  } catch {
    return offlineJson();
  }
}

/** 附件图片：**缓存优先** —— 字节终身不可变，命中就是命中，不再发一个网络请求。
 *
 *  离线且没命中时不抛异常，回与 /api 同款的 503：前端的 `thumbUrl()` 只判 `resp.ok`，
 *  拿到 null 就当「这件衣物没有照片」，绝不会挡住整个列表渲染。 */
async function imageFirst(req, event) {
  const cache = await caches.open(IMAGES_CACHE);
  const hit = await cache.match(req);
  if (hit) return hit;

  try {
    const res = await fetch(req);
    // 只缓存「会复用的」200：206 分段给不出完整图，no-store 是明确不许存。
    // 404 / 403 更不能存 —— 存了离线就会一直看到一张已经不存在的图。
    if (res.status === 200 && !(res.headers.get('Cache-Control') || '').includes('no-store')) {
      /* ⚠️ 这里**不能** `await cache.put(...)` 再 return：那要等整条响应体落盘才把
         响应交给页面，大图会从「边下边显」变成「下完才显」。挂到 waitUntil 上 ——
         respondWith() 已经登记过 promise，所以此刻 waitUntil 仍然有效
         （规范：dispatch flag 已清但 pending promises > 0 时允许）。 */
      event.waitUntil(
        cache.put(req, res.clone()).then(() => trimImages(cache)).catch(() => {}),
      );
    }
    return res;
  } catch {
    return offlineJson();
  }
}

/** 图片缓存的条目上限保护（见 IMAGES_MAX_ENTRIES）。 */
async function trimImages(cache) {
  try {
    const keys = await cache.keys();
    for (let i = 0; i < keys.length - IMAGES_MAX_ENTRIES; i++) {
      await cache.delete(keys[i]);
    }
  } catch {
    // 清理失败不影响这次请求：最多是缓存多留几条，浏览器自己也会淘汰
  }
}

/** 导航：网络优先 —— 在线看最新页面；断网时回落到缓存里的外壳。 */
async function navigateFirst(req) {
  try {
    return await fetch(req);
  } catch {
    const cache = await caches.open(CACHE);
    // 前端是 hash 路由，任何页面实际请求的都是 index.html
    const hit = (await cache.match('./index.html')) || (await cache.match('./'));
    if (hit) return hit;
    throw new Error('离线且没有可用的外壳缓存');
  }
}

/** 静态资源：网络优先 + 缓存兜底，成功的响应顺手进缓存。 */
async function networkFirst(req) {
  const cache = await caches.open(CACHE);
  try {
    const res = await fetch(req);
    // 只缓存「完整的、可复用的」200：206 是分段响应，no-store 是明确不许存
    if (res.status === 200 && !(res.headers.get('Cache-Control') || '').includes('no-store')) {
      cache.put(req, res.clone()).catch(() => {});
    }
    return res;
  } catch (err) {
    const hit = await cache.match(req);
    if (hit) return hit;
    throw err;
  }
}
