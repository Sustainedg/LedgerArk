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
 * ⚠️ 改了 index.html / css / js 之后，如果是**结构性**改动（换了预缓存清单里的文件），
 *    把 VERSION 加一。日常改代码不用动 —— 在线永远是网络优先，拿到的就是最新的；
 *    VERSION 只决定「离线时那份外壳有多新」。
 *
 *   2026-10-09 v1 → … → v15：每一步都因为 `css/style.css` 在 SHELL 清单里且被改过
 *   （资产表单精简 / 详情页流水按月折叠 / 月份小计 / 流水详情弹窗 / 附件墙挂回详情页 / 关联规则改条件行 / 资产封面与字段显示 / 资产页分组与折叠 / 资产设置子页），按上面那条纪律加一。
 *   2026-10-10 v16：资产设置子页拆成两个标签 + 详情页自定义信息改软性磁贴（`style.css` 又被改过）。
 *   加一之后已装 PWA 的访问者会收到「已更新到新版本」提示并**立刻**换新 SW
 *   （旧缓存被清掉）—— 顺带治「后端重启那几秒里刷新，SW fetch 失败回落到旧缓存，
 *   于是页面一直跑内存里的旧 JS」这个反复出现的现象。
 * ============================================================ */

const VERSION = 'v16';
const CACHE = `ledgerark-shell-${VERSION}`;

/* 预缓存清单：只为「离线首屏」服务，**不追求列全所有模块**。
   运行时缓存（下面的 cacheFirst 兜底里 cache.put）会把首屏实际用到的
   模块图全部接住 —— 前端没有动态 import，一次在线访问就等于全量预热。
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

/* 页面侧发来 SKIP_WAITING ⇒ 立刻换新版（否则要等所有标签页关掉） */
self.addEventListener('message', event => {
  if (event.data && event.data.type === 'SKIP_WAITING') self.skipWaiting();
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

/** 接口：只走网络。离线时给一个**说得清原因**的 503，而不是让 fetch 抛异常。 */
async function apiOnly(req) {
  try {
    return await fetch(req);
  } catch {
    return new Response(
      JSON.stringify({ detail: '离线：账目数据需要后端，请检查服务是否已启动', kind: 'Offline' }),
      { status: 503, headers: { 'Content-Type': 'application/json; charset=utf-8' } },
    );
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
