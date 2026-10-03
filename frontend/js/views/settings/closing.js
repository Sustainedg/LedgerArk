/* ============================================================
 * 设置 · 月末结账 —— 辅助工具
 * ============================================================
 * 月末结账的 UI 已迁至核心路由 `routers/settings_stats.py::closing_router`
 * （`/api/closings`），设置页不再有独立的「结账」标签。
 * 本文件只保留 `sheetRow`（被 `storage.js` 复用的行渲染工具）。 */

export const sheetRow = (k, v, cls = '') =>
  `<div class="sheet-row"><span class="k">${k}</span><span class="v ${cls}">${v}</span></div>`;
