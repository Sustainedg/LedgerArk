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

/** 重绘当前视图。底层模块只认这个名字。 */
export function requestRender() { return renderer(); }
