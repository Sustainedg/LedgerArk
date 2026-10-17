/* ============================================================
 * 设置页各标签的数据预取（系统设置 / 模块管理）。
 * ------------------------------------------------------------
 * 只有需要额外数据的标签才发请求；其余的目录数据都在启动时的 `/api/state`
 * 快照里。这里只负责取数，渲染见各标签自己的 mount 函数
 * （`views/settings/*.js`），由 `renderSettings` 在画完骨架后调用。
 *
 * 「回收站」「凭证明细」2026-10-17 从设置标签提升为一级菜单视图，
 * 它们的取数逻辑搬到 `registry.js` 的 `VIEW_RENDERERS.journal` / `.trash`。
 *
 * 曾经还有一个 `ensureDbInfo()`（「数据管理」标签用它补 driver 字段）——
 * 两个标签合并成「系统设置」之后，DBINFO 跟着标签一起取回来，
 * 渲染时已经拿得到，那个异步回填的辅助函数就没有存在意义了。
 * ============================================================ */
import { API } from '../../core/api.js';
import {
    SET_TAB,
    setDBINFO,
    setMODULES,
  } from '../../core/store.js';

export async function loadSettingsTabData() {
  if (SET_TAB === 'storage') {
    // 每次进标签都重取：用户可能在服务运行期间手改了 config.yaml，
    // 「待生效驱动 / 需要重启」必须反映磁盘现状，不能吃缓存。
    setDBINFO(await API.dbInfo());
  } else if (SET_TAB === 'modules') {
    // 同理：模块的「配置态 vs 运行态」会被手改的配置文件改变，
    // 而那个「与配置文件不一致」提示的全部价值就在于它是磁盘真相。
    setMODULES(await API.modules());
  }
}
