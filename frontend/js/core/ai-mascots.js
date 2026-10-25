/* ============================================================
 * AI 助手形象注册表（mascot registry）—— **薄壳**
 * ------------------------------------------------------------
 * 这里是「AI 助手长什么样」的**唯一真相源**。一个「形象」(appearance)
 * 是一个**会动的吉祥物**（kind='mascot'，内联 SVG / WebGL 画布 + CSS 动画）。
 *
 * 🚨 本文件**不含任何几何代码**，只有注册、选择、尺寸这些「管家」逻辑。
 *    每只形象的**全部**真相（2D 几何 / 2D 画法 / 3D 建模）住在
 *    `js/mascots/<id>.js`。2026-10-25 之前它们全挤在本文件与
 *    `ai-mascot3d.js` 两个 4000 行的文件里，改一只形象要在两个文件间跳。
 *
 * 目录结构（依赖方向只有一条，无环）：
 *   mascots/kitgeo.js   纯几何（starOutline）—— 依赖树的根
 *   mascots/kit2d.js    跨形象共用的 2D 工具（f3 / pt2 / starPathD）
 *   mascots/kit3d.js    跨形象共用的 3D 工具（材质 / 布光 / 取景）
 *   mascots/<id>.js     一只形象 = 2D 几何 + 2D 画法 + 3D 建模，只导出 appearance
 *   core/ai-mascots.js  本文件：注册表 ← 上面六个
 *   core/ai-mascot3d.js 渲染器 ← 本文件
 *
 * ════════════════════════════════════════════════════════════
 * 按需加载（2026-10-25）：首屏只下载**当前选中的那只**
 * ════════════════════════════════════════════════════════════
 * 六只形象的几何加起来 3600+ 行，而用户只看见一只。所以形象的**代码**是懒加载的：
 *
 *   · 启动时 `primeActiveAppearance()` 只 `import()` 存档里选中的那只（await），
 *     拿到之后才建悬浮球 —— 视觉上就是「静态加载」，首屏不闪。
 *   · 另外五只等**打开选择器**才拉：设置页卡片清单与面板内选择器都先
 *     `await loadAllAppearances()` 再渲染卡片。
 *   · 本文件只留 CATALOG（id / 名字 / 说明 / 加载器），**不 import 任何形象文件** ——
 *     所以清单、选中状态、尺寸偏好这些「管家」逻辑在六只都还没下载时照样能用。
 *
 * 🚨 **ESM 的静态 import 不能按运行时条件挑**（没人能在首屏前就知道用户选了哪只），
 *    「只加载选中的那只」只能是**动态 import + 启动 await**。想改回全量静态加载，
 *    把 CATALOG 的 `load` 换成顶部 `import` 即可，其余调用点不用动。
 *
 * 🚨 未加载时 `renderAppearance()` 返回 **canvas 占位串**（它只需要 id，不需要几何），
 *    3D 渲染器会自己等到模型就位再把它换成会动的模型；`compact` / `flat` 这两种
 *    **要真 SVG** 的形态在未加载时返回空串（`flat` 尤其不能给占位：那是个会吃掉
 *    一个 WebGL 上下文的画布，而设置页的大小预览恰恰不许建上下文）。
 *    正常路径下它们拿到的都是已加载的形象 —— 一只在启动时、六只在选择器里。
 *
 * 🚨 离线：形象文件与视图一样是「打开过才进缓存」（sw.js 的 networkFirst），
 *    六只里没打开过的那几只离线不可用 —— 与视图的既有行为一致，不是缺陷。
 *
 * （2026-10-25：kind='icon' 的经典小图标系列 —— 机器人线条图标、水晶线条图标、
 *  🐱🐼🦊🐰🐧🦉⭐✨ 八个 emoji —— 共 10 个已全部撤掉，形象清单只剩六只会动的
 *  吉祥物。kind / isMascot() 保留：它仍是 ai-assistant.js 决定「FAB 是否透明底 /
 *  欢迎页画多大」的唯一判据，图标系列要是加回来，那两处分叉直接就能用。
 *  🚨 老用户若把被删掉的 id（如 robot）存在 localStorage.ai_fab_style 里，
 *     getActiveAppearanceId() 会因「查不到」自动回落默认小熊，不需要迁移代码。）
 *
 * 为什么要单独抽一层：
 *   ① 悬浮球 / 欢迎页 / 消息头像 / 设置页 / 面板内选择器**五处**都要画同一个形象，
 *      各写各的就会漂成「悬浮球是熊、头像是 AI、欢迎页是机器人」。
 *   ② 加新形象**只要两步**：写一个 `js/mascots/<新id>.js` 导出 appearance，
 *      再往下面的 CATALOG 数组里加一项。注册项、3D 模型表、2D 兜底图全部由
 *      makeEntry() / ai-mascot3d.js 自动派生，不用手抄（旧做法要动四处）。
 *   ③ 形象选择是**全局 UI 偏好**（和悬浮球位置 / 面板尺寸同一类），存 localStorage
 *      的 ai_fab_style 键（沿用旧键，旧值是 icon id，新值可以是 mascot id）。
 *
 * 对外 API：
 *   loadAppearance(id) / loadAllAppearances() / primeActiveAppearance()
 *                                —— 按需加载（返回 Promise）
 *   isLoaded(id)                 —— 该形象的代码是否已就位
 *   registerAppearance(a)        —— 注册一个形象（内置形象按 CATALOG 懒注册）
 *   getAppearances()             —— 全部形象（mascot 在前，icon 在后；未加载的含占位）
 *   getAppearance(id)            —— 按 id 取（含 build / full / face，给 3D 渲染器用；
 *                                   未加载时为 null）
 *   getActiveAppearanceId()      —— 当前选中的 id（读 localStorage，兜底默认）
 *   getActiveAppearance()        —— 当前选中的形象对象
 *   setActiveAppearance(id)      —— 写 localStorage
 *   isMascot(id)                 —— 是否为会动吉祥物（决定 FAB 底色等）
 *   renderAppearance(id, size, ctx) —— 渲染 HTML 字符串（svg / canvas 占位）
 *      ctx.compact=true 时吉祥物退化成「只画头」的小头像形态（26px 消息头像）
 *      ctx.flat=true    时吉祥物画**整只静态 2D**、不建 WebGL 画布（设置页尺寸预览）
 *   ASSISTANT_SIZE / getAssistantSizePx / setAssistantSizePx / fabInnerPx
 *                                —— 悬浮球大小（滑轨 44~200px，存 localStorage.ai_fab_size）
 * ============================================================ */

/* 与 ai-assistant.js 的旧 FAB_STYLE_KEY 同键：沿用，不另起。 */
const STORAGE_KEY = 'ai_fab_style';
/* 默认形象：小熊（2026-10-24 用户要求把简单圆圈图标换成可爱会动的小熊）。
   ai-mascot3d.js 的 2D 兜底也用它 —— 所以它是 export 的。 */
export const DEFAULT_ID = 'bear';

/**
 * 形象清单 = **元数据 + 加载器**，不含任何几何。
 *
 * 🚨 这里才是「加一个形象要动的地方」之一（另一处是新建一个 `mascots/<id>.js`）。
 *    描述文案与 label 写在这里而不在形象文件里：清单是管家数据，
 *    六只都没下载时也要能列出来、能显示名字、能判断选中。
 *
 * 🚨 id 是**存档键**，不是文案 —— 改 id 等于把老用户的形象选择重置回小熊。
 *    具体地说：
 *      · starkid 不叫 star：`star` 原本被 ⭐ 经典图标占着，重名会「后注册覆盖
 *        前者」把 ⭐ 整个顶掉。2026-10-25 ⭐ 随经典图标系列撤掉了，但这条 id
 *        仍然不能改 —— localStorage.ai_fab_style 里存的就是 starkid。
 *      · 显示名改是安全的：小星星 2026-10-25 从「星星人」改名，名字与 id
 *        不同步可以接受。
 */
const CATALOG = [
  {
    id: 'bear', label: '小熊', kind: 'mascot',
    description: '圆鼓鼓肚子的小熊，会轻轻呼吸、摇耳朵',
    load: () => import('../mascots/bear.js'),
  },
  {
    id: 'starkid', label: '小星星', kind: 'mascot',
    description: '一颗会眨眼、轻轻晃的五角星',
    load: () => import('../mascots/starkid.js'),
  },
  {
    id: 'starbaby', label: '星星娃', kind: 'mascot',
    description: '穿星星连帽衣的小娃娃，会歪头、举手、抛爱心',
    load: () => import('../mascots/starbaby.js'),
  },
  {
    id: 'totoro', label: '龙猫', kind: 'mascot',
    description: '灰绒大肚子，会抖耳朵、打个滚儿',
    load: () => import('../mascots/totoro.js'),
  },
  {
    id: 'witch', label: '魔女', kind: 'mascot',
    description: '跨着扫帚飞的魔女，帽子会晃、头发会飘',
    load: () => import('../mascots/witch.js'),
  },
  {
    id: 'soot', label: '煤炭精灵', kind: 'mascot',
    description: '一顶草帽的黑毛球，会轻轻晃',
    load: () => import('../mascots/soot.js'),
  },
];

const catalogById = new Map(CATALOG.map(c => [c.id, c]));

/* 已加载的形象：id → 注册项（含 render / build / full / face）。
   🚨 与 `appearances` 数组**是两份**：数组里也有外部 registerAppearance() 进来的
   形象（没有加载器、不需要懒加载），这一份只装 CATALOG 懒加载来的。
   查 `getAppearance(id)` 时两份都要看。 */
const entries = new Map();
/* 正在加载的 Promise（并发去重：两个调用点同时要同一只，只 import 一次）。 */
const pending = new Map();

const appearances = [];

/** 注册一个形象。重复 id 后注册的覆盖前者（方便测试 / 插件替换）。 */
export function registerAppearance(a) {
  const i = appearances.findIndex(x => x.id === a.id);
  if (i >= 0) appearances[i] = a; else appearances.push(a);
}

/**
 * 加载一只形象的代码并注册。
 *
 * 已是已加载 / 正在加载 / 加载失败过（null 结果不缓存，可重试）都处理好，
 * 重复调用是廉价的。返回注册项，找不到 id 或加载失败时返回 **null**（不抛）
 * —— 调用方（渲染器）本来就要处理「没有这只形象」的回退。
 */
export function loadAppearance(id) {
  const c = catalogById.get(id);
  if (!c) return Promise.resolve(null);
  const done = entries.get(id);
  if (done) return Promise.resolve(done);
  const inflight = pending.get(id);
  if (inflight) return inflight;
  const p = c.load().then((mod) => {
    const e = makeEntry(mod.appearance);
    entries.set(e.id, e);
    pending.delete(e.id);
    return e;
  }).catch((err) => {
    /* 加载失败**不缓存失败状态**：网络抖一下就永久少一只形象太亏了。 */
    pending.delete(c.id);
    console.warn('[mascots] 形象加载失败：' + c.id, err);
    return null;
  });
  pending.set(c.id, p);
  return p;
}

/** 全部形象的代码（打开选择器前调它）。 */
export function loadAllAppearances() {
  return Promise.all(CATALOG.map(c => loadAppearance(c.id)));
}

/**
 * 启动时预热**当前选中的那只**。
 *
 * 🚨 必须在建悬浮球之前 await —— 否则 `renderAppearance(id, …, {compact/flat})`
 *    拿到的是未加载状态，只能给空串 / 占位，用户会先看到一个空球。
 */
export function primeActiveAppearance() {
  return loadAppearance(getActiveAppearanceId());
}

/** 该形象的代码是否已就位（未加载的只能给占位 / 空串）。 */
export function isLoaded(id) {
  return entries.has(id);
}

/** 全部形象，mascot 排前、icon 排后（选择器里吉祥物优先展示）。 */
export function getAppearances() {
  const list = CATALOG.map(c => entries.get(c.id) || stubOf(c)).concat(appearances);
  return list.sort((a, b) =>
    (a.kind === 'mascot' ? 0 : 1) - (b.kind === 'mascot' ? 0 : 1));
}

export function getAppearance(id) {
  return entries.get(id) || appearances.find(a => a.id === id) || null;
}

/** 清单里有没有这只（CATALOG 的 + 外部 registerAppearance 进来的）。
 *  🚨 判存在**不能**用 getAppearance()：懒加载之后它在加载前恒为 null，
 *    那样每次读档都会「查不到」而回落默认小熊 —— 用户选的魔女会变回熊。 */
function hasAppearance(id) {
  return catalogById.has(id) || appearances.some(a => a.id === id);
}

export function getActiveAppearanceId() {
  try {
    const id = localStorage.getItem(STORAGE_KEY);
    if (id && hasAppearance(id)) return id;
  } catch {}
  return DEFAULT_ID;
}

export function getActiveAppearance() {
  return getAppearance(getActiveAppearanceId()) || getAppearance(DEFAULT_ID);
}

export function setActiveAppearance(id) {
  if (!hasAppearance(id)) return;
  try { localStorage.setItem(STORAGE_KEY, id); } catch {}
}

export function isMascot(id) {
  const c = catalogById.get(id);
  if (c) return c.kind === 'mascot';
  const a = appearances.find(x => x.id === id);
  return !!a && a.kind === 'mascot';
}

/* ------------------------------------------------------------
 * 助手大小（悬浮球尺寸，2026-10-25 → 同日晚改为滑轨）
 * ------------------------------------------------------------
 * 与形象 / 悬浮球位置同一类：**全局 UI 偏好**，存 localStorage。
 *
 * 值就是**悬浮球盒子的像素**（44~200，步进 2，默认 64）。
 * 第一版存的是档位 id（s/m/l/xl = 51/64/80/96），滑轨化时保留了一段兼容映射：
 * 老值读出来照样对得上，用户不会看到「球突然跳回 64」。
 *（原来「经典图标形态圆底按 56 算、白图标按 26 算」那一档随图标系列一起撤掉 ——
 *  现在只有吉祥物一种，「盒子多大 = 图形多大」，不存在两种基准错位的问题。）
 *
 * 🚨 只缩放**悬浮球**。消息头像（26px）、欢迎页图标、面板内图标都不跟 ——
 *    它们由版式决定，跟着放大只会把聊天区顶乱。
 * ------------------------------------------------------------ */
const SIZE_KEY = 'ai_fab_size';
/* 滑轨区间（2026-10-25 晚：上限由 104 提到 200 —— 用户要更大的悬浮球）。
   下限 44 是「26px 的消息头像之上还得看得出是同一只」。
   🚨 上限一改，两处「按球尺寸算边界」的代码必须跟着走，不能留写死的 64：
      ai-assistant.js 的拖动 clamp 与 getSavedPos() 的视口校验 —— 否则调到
      200px 时会把球拖出视口（右下露一大截），或读回旧位置直接出界。 */
export const ASSISTANT_SIZE = { min: 44, max: 200, step: 2, def: 64 };
/* 第一版档位 id → 像素（只用于读旧值，不要再写新档位） */
const LEGACY_SIZE_PX = { s: 51, m: 64, l: 80, xl: 96 };

function clampSize(n) {
  const v = Math.round(n / ASSISTANT_SIZE.step) * ASSISTANT_SIZE.step;
  return Math.min(ASSISTANT_SIZE.max, Math.max(ASSISTANT_SIZE.min, v));
}

/** 当前悬浮球像素。坏值（NaN / 越界 / 空）一律回默认，不抛错。 */
export function getAssistantSizePx() {
  try {
    const raw = localStorage.getItem(SIZE_KEY);
    if (!raw) return ASSISTANT_SIZE.def;
    /* 用 hasOwnProperty 而不是 `!== undefined`：`LEGACY_SIZE_PX['constructor']`
       会从原型上取到函数，一旦误判成合法值就会把悬浮球尺寸算成 NaN。 */
    const n = Object.prototype.hasOwnProperty.call(LEGACY_SIZE_PX, raw)
      ? LEGACY_SIZE_PX[raw] : parseInt(raw, 10);
    if (!Number.isFinite(n)) return ASSISTANT_SIZE.def;
    return clampSize(n);
  } catch {
    return ASSISTANT_SIZE.def;
  }
}

export function setAssistantSizePx(px) {
  if (!Number.isFinite(px)) return;
  try { localStorage.setItem(SIZE_KEY, String(clampSize(px))); } catch {}
}

/** 盒子像素 → 内部图形像素：吉祥物铺满整盒（1:1）。
 *  🚨 两处尺寸必须由同一个函数给，只改内容尺寸，拖到大像素时 svg / 画布会溢出圆底；
 *    只改盒子，图形会缩在中间留一圈白边。
 *  （原来非吉祥物按 26/56 等比缩的那一档随经典图标系列撤掉 —— 现在恒为 1:1。） */
export function fabInnerPx(boxPx) {
  return boxPx;
}

/** 只要 id 不要几何的 3D 画布占位串 —— 未加载时也画得出来。 */
function placeholder(id, size) {
  return '<canvas class="mascot3d-canvas" data-mascot="' + id
    + '" width="' + size + '" height="' + size + '" aria-hidden="true"></canvas>';
}

/** 未加载形象的替身：清单里要有名字可列、有卡可点，只是还没有几何。 */
function stubOf(c) {
  return {
    id: c.id, label: c.label, kind: c.kind, description: c.description,
    build: null, full: null, face: null,
    render: (size) => placeholder(c.id, size),
  };
}

/** 渲染形象为 HTML 字符串。找不到 id 时回退默认形象。 */
export function renderAppearance(id, size, ctx) {
  const e = entries.get(id) || appearances.find(a => a.id === id);
  if (e) return e.render(size || 24, ctx || {});
  if (!catalogById.has(id)) {
    /* 未知 id（老存档里存着被删掉的 robot / sparkles）：画默认小熊，绝不画空白。 */
    const d = entries.get(DEFAULT_ID);
    return d ? d.render(size || 24, ctx || {}) : '';
  }
  /* 已知但还没加载：起个加载（下一次渲染就能给真图），这次先给占位。 */
  loadAppearance(id);
  if (ctx && (ctx.compact || ctx.flat)) return '';   // 见顶部 🚨：这两种不许给画布
  return placeholder(id, size || 24);
}

/* ------------------------------------------------------------
 * 内置吉祥物：把懒加载来的形象装配成注册项
 * ------------------------------------------------------------
 * 🚨 六种形象的 render 长得**一模一样**，所以只写一遍（makeEntry），
 *    不再像旧版那样在每个注册块里手抄一遍 canvas 占位串。
 * ------------------------------------------------------------ */
function makeEntry(m) {
  return {
    id: m.id, label: m.label, kind: m.kind, description: m.description,
    /* 下面三个给 core/ai-mascot3d.js 用：建 3D 视图、WebGL 挂掉时的 2D 兜底图。
       旧版这层关系是一张手抄的 MODELS 表（加形象时要同步），现在自动派生。 */
    build: m.build, full: m.full, face: m.face,
    render(size, ctx) {
      /* 紧凑形态（消息头像）：用 2D SVG 只画头 —— 26px 整只 3D 看不清，且每条消息
         一个 WebGL 上下文会撑爆浏览器的上下文数上限。主展示位（悬浮球 / 欢迎页 /
         设置）才用 3D 画布。 */
      if (ctx && ctx.compact) return m.face(size);
      /* 静态整只：不建 WebGL 画布（设置页「助手大小」滑轨预览）。 */
      if (ctx && ctx.flat) return m.full(size);
      /* 3D 画布占位：ai-mascot3d.js 的 initMascot3D() 会按 data-mascot 换成对应的
         会动模型。Three.js 懒加载 + WebGL 不可用时回退到 2D SVG（m.full）。 */
      return placeholder(m.id, size);
    },
  };
}
