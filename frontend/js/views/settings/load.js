/* ============================================================
 * 设置页各标签的数据预取（回收站 / 凭证 / 数据库信息）。
 * ============================================================ */
import { API } from '../../core/api.js';
import {
    DBINFO,
    JR_FILTER,
    SET_TAB,
    setCLOSINGS,
    setDBINFO,
    setJRPAGE,
    setJRTRIAL,
    setTRASH,
  } from '../../core/store.js';

export async function loadSettingsTabData() {
  if (SET_TAB === 'trash') {
    setTRASH(await API.trash({}));
  } else if (SET_TAB === 'journal') {
    setJRPAGE(await API.journalEntries(JR_FILTER));
    setJRTRIAL(await API.trialBalance({}));
  } else if (SET_TAB === 'closing') {
    setCLOSINGS(await API.closings());
  } else if (SET_TAB === 'database') {
    // 每次进标签都重取：用户可能在服务运行期间手改了 config.yaml，
    // 「待生效驱动 / 需要重启」必须反映磁盘现状，不能吃缓存。
    setDBINFO(await API.dbInfo());
  }
}

/** 数据库设定：拿不到就现取一份（「数据管理」标签也要用它的 driver 字段）。 */

export async function ensureDbInfo() {
  if (!DBINFO) setDBINFO(await API.dbInfo());
  return DBINFO;
}
