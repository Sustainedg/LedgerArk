/* ============================================================
 * 会话加载：拉快照 → 应用主题 → 重绘。
 *
 * 单独成文件是为了破环 —— 它同时依赖 store 与 theme，
 * 塞进任何一边都会让两边互相 import。
 * ============================================================ */
import { API } from '../core/api.js';
import { requestRender } from '../core/render-hook.js';
import { setDB, setMETA, setLEDGERS } from '../core/store.js';
import { applyAccent, applyGainColor, applyTheme, applyWallpaper } from '../core/theme.js';

export async function loadState() {
  setDB(await API.state());
  try { setLEDGERS((await API.ledgers()).ledgers || []); } catch { /* 单账本模式：接口可能不存在 */ }
  applyTheme(); applyAccent(); applyGainColor(); applyWallpaper();
}

/** 写操作统一出口：请求 -> 重新拉快照 -> 重绘 */

export async function reload() {
  await loadState();
  await requestRender();
}

/**
 * 重取静态目录（`GET /api/meta`）。
 *
 * META 只在启动时拉一次 —— 对账户类型、成本结转方法这类「装好就不动」的目录
 * 足够；但**标的类型是可增删改的目录**（设置页「标的类型」卡片），
 * 改完不重取，记一笔表单的类型下拉和 `instrumentKindLabel` 就还是旧的一批。
 * 重取失败时保持旧目录，不要因为一次刷新失败把整页表单打空。
 */

export async function refreshMeta() {
  try { setMETA(await API.meta()); } catch { /* 保持旧目录 */ }
}
