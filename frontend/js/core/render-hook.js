/* ============================================================
 * 渲染钩子：打破「底层需要触发重绘」的循环依赖。
 *
 * store / router 写完状态后要重绘，但 render 在 registry（更高层）。
 * 与其让 core 反向依赖 registry，不如让 app.js 在启动时把 render 注入进来，
 * 底层只认 `requestRender()` 这一个名字。这是回调，不是事件总线。
 * ============================================================ */
let renderer = async () => {};

/** app.js 启动时把真正的 render 注入进来。 */
export function setRenderer(fn) { renderer = fn; }

/* ------------------------------------------------------------
 * 重绘前的钩子（2026-10-21 加）
 * ------------------------------------------------------------
 * 有些东西活在外壳之外（固定定位的悬浮层），它们的显隐不该跟着 #view 一起被重绘，
 * 而该跟着「模块开关 / 账本切换」这类全局状态走。模块开关走的就是
 * refreshMeta() + reload()，而 reload 收尾正是 requestRender() ——
 * 所以这里是那种状态变化之后**唯一必经**的收口点。
 *
 * 🚨 用注入而不是 import：本文件存在的全部意义就是「不让 core 反向依赖上层」。
 *    直接 `import { syncAiAssistant } from './ai-assistant.js'` 会立刻造出一个环
 *    （render-hook → ai-assistant → router → render-hook），而环里的求值顺序
 *    一旦变化，就是「有时生效、有时不生效」这类最难查的问题。注入没有这个面。
 *    注册者：core/ai-assistant.js（它在模块加载时注册自己的 syncAiAssistant）。
 * ------------------------------------------------------------ */
const preRenderHooks = [];

/** 注册一个「每次重绘前跑一遍」的钩子；返回退订函数。钩子自身必须是幂等的。 */
export function addPreRenderHook(fn) {
  if (typeof fn !== 'function' || preRenderHooks.includes(fn)) return () => {};
  preRenderHooks.push(fn);
  return () => {
    const i = preRenderHooks.indexOf(fn);
    if (i >= 0) preRenderHooks.splice(i, 1);
  };
}

/** 重绘当前视图。底层模块只认这个名字。 */
export function requestRender() {
  preRenderHooks.forEach(fn => {
    try { fn(); } catch (err) { console.error('[ledger] 重绘前钩子异常', err); }
  });
  return renderer();
}
