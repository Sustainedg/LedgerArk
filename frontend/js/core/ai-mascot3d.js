/* ============================================================
 * AI 助手 3D 小熊渲染器（Three.js 程序化建模）
 * ------------------------------------------------------------
 * 用 Three.js 球体拼出一只可爱的坐姿小熊：圆鼓鼓的肚子 + 耳朵 + 脸，
 * 配 hemisphere + 方向光、MeshToonMaterial 卡通着色，做呼吸 / 摇耳朵 /
 * 轻晃 / 缓缓转身（显出 3D）四组动画。
 *
 * 为什么是程序化建模而非加载 GLB：本环境无法可靠获取带动画的小熊 GLB
 * （无联网搜索、模型站要登录、装不了 GLB 工具链）。程序化球体同样给出
 * 真 3D（透视 / 光照 / 着色）的可爱小熊，且零外部资源。架构上把 3D 占位
 * <canvas> 与本渲染器解耦 —— 将来拿到 GLB，只需把 buildBear 换成 GLTFLoader
 * 加载即可，调用点不用动。
 *
 * 性能：
 *   · Three.js **懒加载**（首次 initBear3D 才 dynamic import），不阻塞首屏。
 *   · **一份共享 scene + camera + 动画**，每个画布一个 WebGLRenderer，
 *     单条 requestAnimationFrame 轮询渲染所有活跃画布。
 *   · 画布脱离 DOM（isConnected=false）自动 dispose + 退出轮询。
 *   · prefers-reduced-motion：只渲染一帧、不起循环。
 *   · WebGL 不可用 / Three.js 加载失败 → 回退 2D SVG（bearFull）。
 * ============================================================ */
import { bearFull } from './ai-mascots.js';

let THREE = null;
let threePromise = null;
function ensureThree() {
  if (THREE) return Promise.resolve(THREE);
  if (threePromise) return threePromise;
  threePromise = import('../../vendor/three.module.min.js').then(m => { THREE = m.default || m; return THREE; });
  return threePromise;
}

/* 共享场景（只建一次） */
let scene = null, bearGroup = null, bodyGroup = null, earL = null, earR = null, camera = null;

function buildBear(T) {
  /* toon 渐变贴图（3 级 cel 着色）—— MeshToonMaterial 的标准做法 */
  const tones = new Uint8Array([0, 128, 255]);
  const gradient = new T.DataTexture(tones, tones.length, 1, T.RedFormat);
  gradient.needsUpdate = true;
  const toon = (c) => new T.MeshToonMaterial({ color: c, gradientMap: gradient });
  const FUR = 0xB8895A, BELLY = 0xF0DECA, INNER = 0xE8C8A4, DARK = 0x4A3526, FURD = 0xA6784A, BLUSH = 0xF2A9A0;
  const ball = (r, mat, x, y, z) => {
    const m = new T.Mesh(new T.SphereGeometry(r, 28, 20), mat);
    m.position.set(x || 0, y || 0, z || 0);
    return m;
  };

  bearGroup = new T.Group();
  /* 身体（呼吸）—— 熊二式大胖熊：胖蛋形大身 + 奶油肚 + 短臂 + 大脚。
     头相对小（熊二头小身大），整只填满画面，不再留一圈空白。 */
  bodyGroup = new T.Group();
  const body = ball(1.2, toon(FUR), 0, -0.2, 0); body.scale.set(1.0, 1.2, 0.95); bodyGroup.add(body);
  bodyGroup.add(ball(0.95, toon(BELLY), 0, -0.25, 0.3));       // 奶油肚皮
  bodyGroup.add(ball(0.34, toon(FURD), -1.05, -0.15, 0.25));  // 左臂
  bodyGroup.add(ball(0.34, toon(FURD), 1.05, -0.15, 0.25));   // 右臂
  bodyGroup.add(ball(0.4, toon(FURD), -0.5, -1.35, 0.3));     // 左脚
  bodyGroup.add(ball(0.4, toon(FURD), 0.5, -1.35, 0.3));      // 右脚
  bearGroup.add(bodyGroup);
  /* 头：圆头 + 圆耳 + 大眼（带眼神光）+ 圆口鼻 + 腮红 —— 往可爱了做 */
  const head = new T.Group();
  head.add(ball(0.68, toon(FUR), 0, 1.15, 0));
  earL = ball(0.2, toon(FUR), -0.42, 1.6, 0);  earR = ball(0.2, toon(FUR), 0.42, 1.6, 0);
  head.add(earL); head.add(earR);
  head.add(ball(0.1, toon(INNER), -0.42, 1.6, 0.04));
  head.add(ball(0.1, toon(INNER), 0.42, 1.6, 0.04));
  head.add(ball(0.4, toon(BELLY), 0, 1.0, 0.5));              // 圆口鼻
  head.add(ball(0.15, toon(DARK), -0.24, 1.27, 0.58));        // 左眼
  head.add(ball(0.15, toon(DARK), 0.24, 1.27, 0.58));         // 右眼
  head.add(ball(0.05, toon(0xffffff), -0.2, 1.33, 0.67));     // 眼神光
  head.add(ball(0.05, toon(0xffffff), 0.28, 1.33, 0.67));
  head.add(ball(0.14, toon(DARK), 0, 1.0, 0.72));             // 鼻
  head.add(ball(0.2, toon(BLUSH), -0.4, 1.05, 0.5));          // 腮红
  head.add(ball(0.2, toon(BLUSH), 0.4, 1.05, 0.5));
  bearGroup.add(head);

  scene = new T.Scene();
  scene.add(bearGroup);
  scene.add(new T.HemisphereLight(0xfff5e6, 0xb8895a, 1.0));
  const key = new T.DirectionalLight(0xffffff, 1.4); key.position.set(3, 5, 4); scene.add(key);
  const fill = new T.DirectionalLight(0xffeedd, 0.5); fill.position.set(-3, 2, 2); scene.add(fill);

  /* 相机贴得近，让大熊填满画面（fov 40 / dist 4.9 → 竖向刚好容下耳尖到脚底）。 */
  camera = new T.PerspectiveCamera(40, 1, 0.1, 20);
  camera.position.set(0, 0.25, 4.9);
  camera.lookAt(0, 0.05, 0);
}

/* 活跃渲染器列表 + 单循环 */
const renderers = [];
let rafId = null, clock = null;
const reducedMotion = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

function animateAndRender(T) {
  const t = clock ? clock.getElapsedTime() : 0;
  if (bodyGroup) bodyGroup.scale.setScalar(1 + 0.06 * Math.sin(t * 2.4));
  if (earL) earL.rotation.z = 0.1 * Math.sin(t * 3.0);
  if (earR) earR.rotation.z = -0.1 * Math.sin(t * 3.0 + 0.5);
  if (bearGroup) {
    bearGroup.position.y = 0.06 * Math.sin(t * 1.8);
    bearGroup.rotation.y = 0.4 * Math.sin(t * 0.6);
    bearGroup.rotation.z = 0.04 * Math.sin(t * 1.2);
  }
  for (let i = renderers.length - 1; i >= 0; i--) {
    const r = renderers[i];
    if (!r.canvas.isConnected) { r.renderer.dispose(); renderers.splice(i, 1); continue; }
    r.renderer.render(scene, camera);
  }
  if (renderers.length === 0 && rafId) { cancelAnimationFrame(rafId); rafId = null; }
}

function startLoop(T) {
  if (rafId || reducedMotion) return;
  clock = new T.Clock();
  const tick = () => { rafId = requestAnimationFrame(tick); animateAndRender(T); };
  tick();
}

/** 把 root 下所有未初始化的 .bear3d-canvas 换成会动的 3D 小熊。 */
export function initBear3D(root) {
  if (!root) return;
  const canvases = Array.from(root.querySelectorAll('.bear3d-canvas:not([data-bear3d])'));
  if (!canvases.length) return;
  canvases.forEach(c => c.setAttribute('data-bear3d', '1'));
  ensureThree().then(T => {
    if (!scene) {
      try { buildBear(T); } catch { canvases.forEach(fallback2d); return; }
    }
    canvases.forEach(c => initOne(T, c));
    if (reducedMotion) animateAndRender(T); else startLoop(T);
  }).catch(() => { canvases.forEach(fallback2d); });
}

function initOne(T, canvas) {
  try {
    const size = parseInt(canvas.getAttribute('width')) || 56;
    const renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: 'low-power' });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(size, size);
    renderer.setClearColor(0x000000, 0);
    renderers.push({ renderer, canvas });
  } catch { fallback2d(canvas); }
}

/** WebGL 不可用 / Three.js 加载失败时，把画布换回 2D SVG 小熊。 */
function fallback2d(canvas) {
  const size = parseInt(canvas.getAttribute('width')) || 56;
  const parent = canvas.parentElement;
  if (!parent) return;
  const wrap = document.createElement('span');
  wrap.innerHTML = bearFull(size);
  const svg = wrap.firstChild;
  if (svg) { svg.style.display = 'block'; parent.replaceChild(svg, canvas); }
}

/* 标签页隐藏时暂停循环，省 CPU。 */
document.addEventListener('visibilitychange', () => {
  if (document.hidden && rafId) { cancelAnimationFrame(rafId); rafId = null; }
  else if (!document.hidden && !rafId && renderers.length && !reducedMotion && THREE) startLoop(THREE);
});
