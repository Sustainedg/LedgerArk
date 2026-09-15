/* ============================================================
 * 运行期状态仓库：所有来自后端的快照 + 派生读取。
 *
 * 前端不再有任何散落的模块级变量 —— 22 个可变全局与 7 个集合全部收在这里，
 * 谁改了什么一眼可查。写入必须走 `setXxx()`：ESM 的 import 绑定是只读的，
 * 这层约束由语言本身保证，而不是靠约定。
 * ============================================================ */
import { API } from '../core/api.js';
import { num } from '../core/dom.js';
import { applyAccent, applyTheme, applyWallpaper } from '../core/theme.js';
import { render } from '../registry.js';
import { instrumentKindLabel } from '../ui/form-controls.js';

/* ============================================================
 * 个人记账工作台 · 前端应用
 * ------------------------------------------------------------
 * 前后端分离后，前端职责收敛为：
 *   ✔ 渲染（HTML / SVG 图表）与交互
 *   ✔ 表单的基础必填校验（业务规则以服务端为准）
 *   ✔ 展示层格式化（千分位、日期、图标映射）
 *
 * 前端**不再**承担：
 *   ✘ 余额计算、账单周期推算、分期计划推算
 *   ✘ 统计聚合（趋势 / 分类 / 排行 / 结构 / 币种分布）
 *   ✘ 数据持久化（原 localStorage 已由后端数据库取代）
 *
 * 数据流：API.state() -> DB（内存快照）-> 渲染函数读 DB
 *         任何写操作 -> API.xxx() -> reload() 重新拉快照并重绘
 * ============================================================ */
'use strict';

/* ============================================================
 * 一、运行期缓存（全部来自后端）
 * ============================================================ */
export let DB = null;      // GET /api/state            全量快照（含服务端算好的余额、周期）

export let META = null;    // GET /api/meta             静态目录（账户类型 / 分类 / 预设）

export let DASH = null;    // GET /api/dashboard        总览聚合

export let STATS = null;   // GET /api/stats            统计聚合

export let TXPAGE = null;  // GET /api/transactions     当前页流水

export let FXPAGE = null;  // GET /api/fx-pnl           已实现汇兑损益（明细页）

export let JR_FILTER = { period: 'all' };

export let JRPAGE = null;   // GET /api/journal/entries  凭证明细

export let JRTRIAL = null;  // GET /api/journal/trial-balance 试算平衡表

export let FX_FILTER = { period: 'all' };
/** 汇兑损益明细默认收起（统计页的那张卡片）。 */

export let fxExpanded = false;

export let RECON_BOARD = null; // GET /api/accounts/{id}/recon-board  账户对账面板（当期汇总 + 逐笔清单）

export let RECONS = null;  // GET /api/reconciliations  当前账户的对账记录（含所属周期）

export let INSTS = null;   // GET /api/installments     含还款计划的分期列表

export let POSITIONS = null; // GET /api/positions      按标的聚合的持仓表（持仓科目唯一的展示出口）

export let TRASH = null;   // GET /api/transactions/trash  回收站列表

export let CLOSINGS = null; // GET /api/closings         月末结账计划（每期损益 + 封存状态）
/** GET /api/db/info —— 数据库设定总览（当前/待生效驱动、可切换项、连通性）。 */

export let DBINFO = null;

/** 批量删除用：勾选的流水 id。只作用于当前一页，换页 / 换筛选条件即清空。 */

export const TX_SEL = new Set();
/** 回收站里的勾选。 */

export const TRASH_SEL = new Set();
/** 对账页的勾选 = 「这笔已核对」；进入页面时按后端下发的核对标记回填。 */

export const RECON_SEL = new Set();
/** 当前已渲染页面的 id 列表 —— 「全选本页」与「是否全选」判断都靠它。 */

export const PAGE_IDS = { tx: [], trash: [], recon: [] };

/**
 * 对账页的上下文：看哪个账户、锚在哪个日期（后端据此推算周期）。
 * `on` 为空表示「本期」——不用前端自己算周期，翻期也由后端回的锚点驱动。
 */

export let RECON_CTX = { accountId: '', on: '' };

/** 设置页当前标签。设置里每块互不相干的功能各占一个标签，
 *  免得为了改一个汇率把整页从头滚到尾。 */

export let SET_TAB = 'appearance';

/* ============================================================
 * 三、展示层数据访问（全部读自后端快照）
 * ============================================================ */
export const accById = id => DB.accounts.find(a => a.id === id);

export const tagById = id => DB.tags.find(t => t.id === id);

export const partyById = id => DB.parties.find(p => p.id === id);

export const groupById = id => DB.groups.find(g => g.id === id);

export const curByCode = c => DB.currencies.find(x => x.code === c) || { code: c, symbol: c, rate: 1, name: c };

export const accountType = a => META.accountTypes.find(x => x.v === (a && a.type));
/** 负债判据统一走后端下发的 `nature`：`Account.nature` 由 type 推导，是唯一真相源。
 *  老口径靠前端 `META.accountTypes.liab` 再推一遍，等于和后端的 LIABILITY_TYPES
 *  平行维护第二套映射；只有老数据缺 nature 时才退回 type 推导。 */

export const isLiability = a => !!(a && (a.nature
  ? a.nature === 'liability'
  : accountType(a) && accountType(a).liab));
/** 系统自动科目（汇兑损益 / 期初权益 / 结转损益）只参与分录演算，
 *  不作为用户可选的账户出现在下拉框里。 */

export const isSystemAcc = a => !!(a && a.isSystem);
/** 计入净资产的两种性质：资产 / 负债（权益根科目同样不是资金账户）。 */

export const WORTH_NATURES = ['asset', 'liability'];
/** **标的持仓科目**：后端按标的代码自动维护、承载数量与成本的那一个
 *  （`meta_data.holding`，见后端 `services.ledger._resolve_instrument_account`）。
 *  它不出现在 `/api/state` 的 accounts 里，前端本来看不到；这里留一道兜底，
 *  免得某个接口（如 /api/accounts、导入后的中间态）漏出来时被当成用户账户。 */

export const isHoldingAcc = a => !!(a && (a.metaData || {}).holding);
/** 资金账户 —— 侧栏「账户 N」、账户下拉、账户卡片页的统一口径。
 *
 *  「分类 = 账户」之后 DB.accounts 里混进了收入 / 支出两棵科目树和 5 个根科目，
 *  所以除了排掉系统科目，还必须再卡两道：
 *  ① 只看 asset / liability 性质 —— 否则「餐饮」能被选成资金腿；
 *  ② 只看叶子 —— 「流动资产 / 信用负债」这类中间层只是聚合文件夹，
 *     算进来会让侧栏凭空多出好几个「账户」；
 *  ③ 排掉带 ``metaData.root`` 标记的根科目。**这一条不能靠 ② 兜住**：
 *     真实库里用户的账户是老数据、没有挂到树上，于是「资产 / 负债」两个根
 *     **没有子节点**，按 ② 反而是「叶子」——漏了这条侧栏就会多出两个假账户；
 *  ④ 排掉**标的持仓科目**（``metaData.holding``）—— 买卖只谈标的，不谈证券账户，
 *     这只科目是后端按标的自动维护的，不属于用户的资金账户。 */

export const isFundingAcc = a => !!(a && !a.isSystem
  && WORTH_NATURES.includes(a.nature) && !a.hasChildren
  && !(a.metaData || {}).root && !isHoldingAcc(a));

/** 账户余额：后端算好随快照下发，前端只读取。 */

export const accountBalance = id => num((DB.balances || {})[id]);
/** 账户当前账单周期：同样由后端下发。 */

export const accountCycle = a => (DB.cycles || {})[a.id] || null;
/* 折算一律用后端下发的权威汇率（DB.rates，优先当日中间价）；
   币种表里那条 rate 只作兜底，避免前端自己算出一套与净资产不一致的数。 */

export const toBase = (amt, code) => {
  const rate = num((DB.rates || {})[code]);
  return num(amt) * (rate || num(curByCode(code).rate));
};

export async function loadState() {
  setDB(await API.state());
  applyTheme(); applyAccent(); applyWallpaper();
}

/** 写操作统一出口：请求 -> 重新拉快照 -> 重绘 */

export async function reload() {
  await loadState();
  await render();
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
  try { META = await API.meta(); } catch { /* 保持旧目录 */ }
}

/* ============================================================
 * 五、渲染核心
 * ============================================================ */
export let currentView = 'dashboard';

export let ROUTE_HASH = '';

/** 写地址栏：push=true 新增一条历史（导航），false 原地改写（视图内状态）。 */

/* ============================================================
 * 九·二、视图：持仓（全部数据来自 GET /api/positions）
 * ------------------------------------------------------------
 * 为什么独立成页：买入 / 卖出时用户只选「资金账户 + 标的」，承载数量与成本的
 * 那条腿是**后端按标的自动维护的持仓科目**，它既不在账户页、也不在账户下拉里。
 * 没有一个独立出口，用户买完就无处可看 —— 这个页面就是那个出口。
 *
 * 页面只做渲染：数量 / 成本 / 市值 / 未实现 / 已实现全部由后端算好。
 * 「成本」与「市值」并列展示是刻意的：试算平衡表按成本口径、这里按当前价，
 * 两者之差正是未实现损益，界面必须让它看得见。
 * ============================================================ */
export const POS_KIND_FILTER = { kind: '' };

/* ============================================================
 * 十、视图：流水（筛选与分页均由后端完成）
 * ============================================================ */
export const TX_FILTER = { type: '', accountId: '', tagIds: [], partyId: '', currency: '', category: '', q: '', from: '', to: '', page: 0 };

/* ============================================================
 * 十三、视图：统计（全部数据来自 GET /api/stats）
 * ============================================================ */
export const STAT_FILTER = { period: '3m' };

/* ------------------------------------------------------------
 * 写入口：ESM 的 import 绑定是只读的，改状态必须走这里。
 * ------------------------------------------------------------ */
export function setDB(v) { DB = v; }
export function setMETA(v) { META = v; }
export function setDASH(v) { DASH = v; }
export function setSTATS(v) { STATS = v; }
export function setTXPAGE(v) { TXPAGE = v; }
export function setFXPAGE(v) { FXPAGE = v; }
export function setJRPAGE(v) { JRPAGE = v; }
export function setJRTRIAL(v) { JRTRIAL = v; }
export function setFxExpanded(v) { fxExpanded = v; }
export function setRECON_BOARD(v) { RECON_BOARD = v; }
export function setRECONS(v) { RECONS = v; }
export function setINSTS(v) { INSTS = v; }
export function setPOSITIONS(v) { POSITIONS = v; }
export function setTRASH(v) { TRASH = v; }
export function setCLOSINGS(v) { CLOSINGS = v; }
export function setDBINFO(v) { DBINFO = v; }
export function setRECON_CTX(v) { RECON_CTX = v; }
export function setSET_TAB(v) { SET_TAB = v; }
export function setCurrentView(v) { currentView = v; }
export function setROUTE_HASH(v) { ROUTE_HASH = v; }

