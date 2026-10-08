/* ============================================================
 * 会话加载：拉快照 → 应用主题 → 重绘。
 *
 * 单独成文件是为了破环 —— 它同时依赖 store 与 theme，
 * 塞进任何一边都会让两边互相 import。
 * ============================================================ */
import { API } from '../core/api.js';
import { getToken, setAuth } from '../core/auth.js';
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

/* ------------------------------------------------------------
 * 账本切换
 *
 * 界面上「当前是哪个账本」只有一个判据：localStorage 里
 * `user.defaultLedgerId`（顶栏下拉框的选中项、设置页的「当前」徽章都读它）。
 * `PUT /api/ledgers/default/{id}` 只改服务端的 `default_ledger_id`，
 * 不碰这份缓存 —— 只调它就会出现「数据换了、界面没换」的分裂，
 * 而且因为启动流程从不重取用户信息，刷新页面也纠正不过来。
 * 所以切换一律走下面这个入口，别再单独调 setDefaultLedger。
 * ------------------------------------------------------------ */

/** 拉最新用户信息回写缓存。启动时兜底同步一次（失败就沿用旧缓存，别挡启动）。 */
export async function syncAuthUser() {
  try { setAuth(getToken(), await API.me()); } catch { /* 保持旧缓存 */ }
}

/** 切换默认账本：改服务端 + 回写用户缓存，两件事必须成对出现。 */
export async function switchLedger(id) {
  await API.setDefaultLedger(id);
  setAuth(getToken(), await API.me());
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
