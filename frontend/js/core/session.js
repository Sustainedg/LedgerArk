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
import { applyAccent, applyGainColor, applyIncomeExpenseColor, applyTheme, applyWallpaper, bindSystemThemeListener } from '../core/theme.js';

/**
 * 拉快照 → 应用主题/壁纸 → （由调用方）重绘。
 *
 * `themeReady` 是**给META 让路的**（可选，但启动流程必须传）：
 * 下面四个 apply* 会读 `META`（`theme.js` 的 applyWallpaper 直接访问
 * `META.wallpaperPresets`），META 还是 null 时会抛 TypeError、
 * 整屏渲染不出来。所以并发拉数可以，但**应用外观前必须等 META 就位** ——
 * 这两件事的顺序是硬约束，别为了"少一个 await"把它并掉。
 */
export async function loadState(themeReady) {
  /* state 与 ledgers 互不依赖，**并行发出**而不是顺序 await：
     串行写法在本地无感（一个 RTT 也就几毫秒），但部署到云服务器后
     每个 RTT 都是真实往返，N 个串行请求就是 N 倍首屏等待。
     ledgers 仍按原口径静默失败（单账本模式下接口可能不存在）。 */
  const [snapshot, ledgers] = await Promise.all([
    API.state(),
    API.ledgers().catch(() => null),
  ]);
  setDB(snapshot);
  setLEDGERS(ledgers?.ledgers || []);
  if (themeReady) await themeReady;
  applyTheme(); applyAccent(); applyGainColor(); applyIncomeExpenseColor(); applyWallpaper();
  bindSystemThemeListener();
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
  // 模块开关现在是 per-ledger，切账本后必须重取 META
  // （modules 状态随账本变化，不重取会导致菜单 / 路由 guard 用旧账本的状态）
  try { setMETA(await API.meta()); } catch { /* 保持旧目录 */ }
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
