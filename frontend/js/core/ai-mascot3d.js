/* ============================================================
 * AI 助手 3D 吉祥物**渲染器**（Three.js）
 * ------------------------------------------------------------
 * 本文件只管「怎么把模型画出来」：**不含任何建模代码**。
 *
 * 六只模型的几何都住在 `js/mascots/<id>.js`（与各自的 2D 画法同文件、同源），
 * 由 `core/ai-mascots.js` 的注册表把 build / full 喂给本文件：
 *   · bear 小熊 / starkid 小星星 / starbaby 星星娃
 *   · totoro 龙猫 / witch 魔女 / soot 煤炭精灵
 * 对外只暴露 initMascot3D(root)：按画布上的 data-mascot 选模型。
 * 🚨 加新形象**不用改本文件** —— 往 js/mascots/ 丢一个文件、注册进去即可。
 *
 * 🚨 形象文件是**懒加载**的（首屏只下载选中的那只，见 ai-mascots.js），
 *    所以本文件拿到画布时，那只形象的代码可能还在路上。处理方式是
 *    **等到它到齐**：initMascot3D 里先 `await loadAppearance(id)` 再建模，
 *    2D 回退同理（回退要用的 `full` 也是形象文件里的）。
 *    不这么等的症状是「画布全空、控制台一行错都没有」—— 因为
 *    `getAppearance(id)` 在未加载时返回 null，看着就像这个 id 不存在。
 *
 * 为什么是程序化建模而非加载 GLB：本环境无法可靠获取带动画的模型资源
 * （模型站要登录、装不了 GLB 工具链），程序化几何同样给出真 3D（透视 / 光照 /
 * 着色），且零外部资源。骨架把「画布占位」与「模型实现」解耦 —— 将来拿到 GLB，
 * 只需在某个形象文件里把 build 换成 GLTFLoader，调用点不用动。
 *
 * 「可爱」的几个硬指标（六个模型通用，**改任何一只前先读这四条**）：
 *   ① **头（主体）必须比身子大** —— 幼态比例比细节更决定「可爱」。
 *   ② **眼白 + 大瞳孔 + 双高光** —— 纯黑球 = 空洞。高光一大一小才有湿润感。
 *   ③ **嘴必须有** —— ω 形（中间朝上、两边下弯）最省笔画又最讨喜；星星娃用一道
 *      单弧的闭嘴微笑（原型就是那样，加 ω 反而不像）。
 *   ④ 平面贴脸的眼睛要**薄**（sz 很小）—— 在平脸上装一对凸球眼，会像两颗瘤。
 *      反过来，球面脸（熊 / 星星娃）要用「半埋的透镜」贴法，两种不能互换。
 *
 * 「生动」的动画（全部错相位，避免整体同步像在抽搐）：
 *   熊：呼吸 / 眨眼 / 瞳孔追指针 / 歪头 / 摇耳朵（枢轴在耳根）/ 每 7.5s 挥手。
 *   星：呼吸 / 眨眼 / 瞳孔追指针 / 轻晃转身 / 双手上下浮动 / 每 6.4s 抬手打招呼。
 *   娃：呼吸 / 眨眼 / 瞳孔追指针 / 歪头 / 帽尖星晃 / 每 6.8s 比 V / 爱心浮动搏动。
 *   猫：呼吸 / 眨眼 / 瞳孔追指针 / 抖耳朵 / 叶子两道频率摆 / 每 9s 原地打个滚儿。
 *   女：飞行起伏 + 俯仰侧倾 / 头发反相飘 / 帽尖点 / 手臂起伏 / 双腿轻晃。
 *   煤：绕帽尖摆（枢轴在帽尖）/ 横向鼓纵向压的呼吸 / 草帽慢半拍 / 四肢反相划动。
 *
 * 性能与降级：
 *   · Three.js **懒加载**（首次 initMascot3D 才 dynamic import），不阻塞首屏。
 *   · **每个模型一份 scene**，同一模型的多块画布共享同一份（动作天然同步）；
 *     每块画布一个 WebGLRenderer，单条 requestAnimationFrame 轮询渲染全部。
 *   · 画布脱离 DOM（isConnected=false）自动 dispose + 退出轮询。
 *   · prefers-reduced-motion：只渲染一帧、不起循环。
 *   · 无 WebGL / 加载失败 / 建模抛异常 → 回退该形象的 2D SVG。
 * ============================================================ */
import { getAppearance, loadAppearance, DEFAULT_ID } from './ai-mascots.js';

let THREE = null;
let threePromise = null;
function ensureThree() {
  if (THREE) return Promise.resolve(THREE);
  if (threePromise) return threePromise;
  threePromise = import('../../vendor/three.module.min.js').then(m => { THREE = m.default || m; return THREE; });
  return threePromise;
}

/* WebGL 可用性探测（结果缓存，只探一次）。
   🚨 为什么必须**先探再 new**：在没有 WebGL 的环境（无头 Chrome、关掉硬件加速的
   浏览器、部分 WebView）里，`new THREE.WebGLRenderer()` 会先 console.error 一串
   「A WebGL context could not be created」再抛异常。我们虽然 catch 住了并回退 2D，
   但那串 ERROR 已经落进控制台 —— 用户看到红字以为页面坏了，e2e 的「首屏无 JS 异常」
   断言也会直接红。先探一次还有个附带好处：确定不可用时连 Three.js 都不必下载。 */
let webglProbe = null;
function hasWebGL() {
  if (webglProbe !== null) return webglProbe;
  try {
    const c = document.createElement('canvas');
    const gl = (window.WebGLRenderingContext
      && (c.getContext('webgl2') || c.getContext('webgl') || c.getContext('experimental-webgl')));
    webglProbe = !!gl;
    /* 探完立刻把这次探测占用的 context 释放掉 —— 浏览器的 WebGL context 有硬上限
       （通常 8~16 个），白占一个可能让真正的画布建不出来。 */
    const lose = gl && gl.getExtension && gl.getExtension('WEBGL_lose_context');
    if (lose) lose.loseContext();
  } catch { webglProbe = false; }
  return webglProbe;
}

/* id → view（null = 建模失败，已判死刑不再重试）。
   同一模型的多块画布共享一份 scene：动作天然同步，三角面也只算一次。 */
const viewCache = new Map();

function getView(T, id) {
  if (viewCache.has(id)) return viewCache.get(id);
  let view = null;
  const a = getAppearance(id) || getAppearance(DEFAULT_ID);
  if (a && a.build) { try { view = a.build(T); } catch { view = null; } }
  viewCache.set(id, view);
  return view;
}

const renderers = [];
let rafId = null, clock = null, lastT = 0;
const reducedMotion = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

/* 瞳孔追指针：目标是全窗口归一化坐标 (-1..1)，cur 是缓动后的当前值。
   两个模型共用同一个指针状态（用户只有一个鼠标），但各自的 update 里
   用不同的幅度去解读它。 */
let ptrX = 0, ptrY = 0, curX = 0, curY = 0;

if (window.addEventListener) {
  window.addEventListener('pointermove', (e) => {
    ptrX = (e.clientX / Math.max(window.innerWidth, 1)) * 2 - 1;
    ptrY = (e.clientY / Math.max(window.innerHeight, 1)) * 2 - 1;
  }, { passive: true });
}

function renderFrame() {
  const t = clock ? clock.getElapsedTime() : 0;
  const dt = Math.min(Math.max(t - lastT, 0), 0.1);
  lastT = t;
  curX += (ptrX - curX) * Math.min(dt * 8, 1);
  curY += (ptrY - curY) * Math.min(dt * 8, 1);

  /* 同一份 view 每帧只 update 一次：多块画布共享一个模型时，重复 update 会让
     眨眼/挥手的状态机被推进 N 次（帧率一涨，眨眼就变成抽搐）。 */
  const touched = new Set();
  for (let i = renderers.length - 1; i >= 0; i--) {
    const r = renderers[i];
    if (!r.canvas.isConnected) { r.renderer.dispose(); renderers.splice(i, 1); continue; }
    if (!touched.has(r.view)) { r.view.update(t, dt, curX, curY); touched.add(r.view); }
    r.renderer.render(r.view.scene, r.view.camera);
  }
  if (renderers.length === 0 && rafId) { cancelAnimationFrame(rafId); rafId = null; }
}

function startLoop() {
  if (rafId || reducedMotion || !THREE) return;
  clock = new THREE.Clock();
  lastT = 0;
  const tick = () => { rafId = requestAnimationFrame(tick); renderFrame(); };
  tick();
}

/** 把 root 下所有未初始化的 .mascot3d-canvas 换成对应的会动 3D 吉祥物。
 *  模型由画布的 data-mascot 决定（缺省 bear），2D 兜底图由注册表给。
 *
 *  🚨 这里**必须异步**（对外仍是即发即忘的 void 函数，调用点全是同步的）：
 *     形象文件是懒加载的，建模前得先等它到齐，否则 `getAppearance()` 恒为 null。 */
export function initMascot3D(root) {
  if (!root) return;
  const canvases = Array.from(root.querySelectorAll('.mascot3d-canvas:not([data-m3d])'));
  if (!canvases.length) return;
  canvases.forEach(c => c.setAttribute('data-m3d', '1'));
  const ids = uniqIds(canvases);
  void (async () => {
    /* 没有 WebGL 就直接走 2D 回退：不建 renderer（控制台不留 ERROR）、不下载 Three.js。
       回退要用形象文件里的 `full`，所以**先等加载**再画。 */
    if (!hasWebGL()) { await ensureIds(ids); canvases.forEach(fallback2d); return; }
    let T = null;
    try {
      /* Three.js 与形象文件**一起等**：两者都是懒加载的，分两次 await 会白白串行。 */
      [T] = await Promise.all([ensureThree(), ...ids.map(loadAppearance)]);
    } catch {
      await ensureIds(ids);
      canvases.forEach(fallback2d);
      return;
    }
    let mounted = 0;
    canvases.forEach(c => {
      const view = getView(T, c.dataset.mascot || DEFAULT_ID);
      if (!view) { fallback2d(c); return; }
      if (initOne(T, c, view)) mounted++;
    });
    if (!mounted) return;
    if (reducedMotion) renderFrame(); else startLoop();
  })();
}

/** 画布上出现的形象 id 去重（同一模型的多块画布只加载一次）。 */
function uniqIds(canvases) {
  const set = [];
  for (const c of canvases) {
    const id = c.dataset.mascot || DEFAULT_ID;
    if (!set.includes(id)) set.push(id);
  }
  return set;
}

/** 等这些形象就位。默认小熊也一起等 —— 某只加载失败时回退要用它。 */
function ensureIds(ids) {
  const all = ids.includes(DEFAULT_ID) ? ids : ids.concat(DEFAULT_ID);
  return Promise.all(all.map(loadAppearance));
}

function initOne(T, canvas, view) {
  try {
    const size = parseInt(canvas.getAttribute('width')) || 56;
    const renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: 'low-power' });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(size, size);
    renderer.setClearColor(0x000000, 0);
    renderer.render(view.scene, view.camera);
    renderers.push({ renderer, canvas, view });
    return true;
  } catch { fallback2d(canvas); return false; }
}

/** WebGL 不可用 / Three.js 加载失败 / 建模失败时，把画布换回该形象的 2D SVG。 */
function fallback2d(canvas) {
  const size = parseInt(canvas.getAttribute('width')) || 56;
  const parent = canvas.parentElement;
  if (!parent) return;
  /* 找不到该形象（存档里是被删掉的旧 id 之类）时用默认小熊，绝不画空白。 */
  const a = getAppearance(canvas.dataset.mascot) || getAppearance(DEFAULT_ID);
  const draw = a && a.full;
  if (!draw) return;
  const wrap = document.createElement('span');
  wrap.innerHTML = draw(size);
  const svg = wrap.firstChild;
  if (svg) { svg.style.display = 'block'; parent.replaceChild(svg, canvas); }
}

/* 标签页隐藏时暂停循环，省 CPU。 */
document.addEventListener('visibilitychange', () => {
  if (document.hidden && rafId) { cancelAnimationFrame(rafId); rafId = null; }
  else if (!document.hidden && !rafId && renderers.length && !reducedMotion && THREE) startLoop();
});
