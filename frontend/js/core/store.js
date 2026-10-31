/* ============================================================
 * 运行期状态仓库：所有来自后端的快照 + 派生读取。
 *
 * 前端不再有任何散落的模块级变量 —— 38 个可变全局与 8 个可变容器全部收在这里，
 * 谁改了什么一眼可查。**整体重新赋值**必须走 `setXxx()`：ESM 的 import 绑定是只读的，
 * 这层约束由语言本身保证，而不是靠约定。
 * （就地改属性不重新赋值则不走 setter，见 README「状态」一节 —— 如 `JR_FILTER.period = …`。）
 * ============================================================ */
import { num } from '../core/dom.js';

/* ============================================================
 * LedgerArk · 前端应用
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

export let TXPAGE = null;  // GET /api/transactions     当前页流水

export let FXPAGE = null;  // GET /api/fx-pnl           已实现汇兑损益（明细页）

export let LIABPAGE = null;  // GET /api/liabilities    负债管理（按对象归组的欠款读模型）

export let JR_FILTER = { period: 'all', q: '', sourceType: '', accountId: '', page: 0, pageSize: 20 };

export let JRPAGE = null;   // GET /api/journal/entries  凭证明细

export let JRTRIAL = null;  // GET /api/journal/trial-balance 试算平衡表

export let FS_FILTER = { period: 'all' };  // 财务报表 · 利润表区间筛选

export let FS_BALANCE_SHEET = null;  // GET /api/financial_statements/balance-sheet  资产负债表

export let FS_INCOME_STATEMENT = null;  // GET /api/financial_statements/income-statement  利润表

export let FS_CASH_FLOW = null;  // GET /api/financial_statements/cash-flow  现金流量表

export let FX_FILTER = { period: 'all' };

export let RECON_BOARD = null; // GET /api/accounts/{id}/recon-board  账户对账面板（当期汇总 + 逐笔清单）

export let ACCOUNT_OV = null;  // GET /api/accounts/{id}/overview    账户详情页（资产构成 + 本期账单 + 最近流水 + 对账记录）

export let RECONS = null;  // GET /api/reconciliations  当前账户的对账记录（含所属周期）

export let INSTS = null;   // GET /api/installments     含还款计划的分期列表

export let DEPRS = null;   // GET /api/depreciations    含计提计划的折旧列表

export let RECURRING = null; // GET /api/recurring       定期交易计划列表

/** GET /api/income-share —— **收入分摊**读模型（概览 + 计划列表 + 每期的
 *  执行状态 / 凭证编号）。
 *
 *  ⚠️ 页面只渲染它，所有金额与状态都由后端算好：前端的纪律是「不在视图里
 *  做业务计算」，而这个模块最容易犯的错就是自己数「已执行几期」——
 *  那个数必须与合同负债科目的余额一致，只有后端算得出这个一致性。 */
export let INCOMESHARES = null;

export let INVOICES = null; // GET /api/invoices  发票列表（企业账本专属）

export let TODO_TASKS = null; // GET /api/todo/tasks    待办任务列表
export let TODO_RULES = null; // GET /api/todo/rules    待办规则列表

/** GET /api/wardrobe —— **电子衣柜**读模型（衣物 + 标签 + 概览 + 类别/状态字典）。
 *
 *  🚨 它与账本数据**完全脱钩**：衣物不是资产、入手价不生成流水，关掉这个模块
 *  账本的余额 / 净资产 / 试算平衡一分钱都不会变。页面只做渲染 ——
 *  筛选、统计、标签文本全由后端算好下发。
 *  本模块关停时这个接口会 404，前端靠 `guard` 退回总览，不会渲染它。 */
export let WARDROBE = null;

/** GET /api/assets —— **资产管理**读模型（资产 + 分类 + 概览 + 状态字典）。
 *
 *  🚨 与电子衣柜同款：它与账本数据**完全脱钩** —— 资产不是科目、购入价不生成流水，
 *  关掉这个模块账本的余额 / 净资产 / 试算平衡一分钱都不会变。页面只做渲染 ——
 *  筛选、统计、分类文本与图标全由后端算好下发。
 *  本模块关停时这个接口会 404，前端靠 `guard` 退回总览，不会渲染它。 */
export let ASSETS = null;

/** GET /api/investment —— **投资模块**读模型（范围 / 持仓 / 现金 / 分析 / 收益率 / 已实现 / 待实现）。
 *
 *  与旧的 `POSITIONS`（`GET /api/positions`，全账本持仓）是两件事：
 *  那一个是「所有持仓科目」的账务出口（账户详情页 / 试算平衡表仍在用），
 *  这一份是**按分组圈定范围**之后的投资视角，数字来源相同但口径更窄。
 *  本模块关停时这个接口会 404，前端靠 `guard` 退回总览，不会渲染它。 */
export let INVESTMENT = null;

export let TRASH = null;   // GET /api/transactions/trash  回收站列表

/** GET /api/db/info —— 数据库设定总览（当前/待生效驱动、可切换项、连通性）。 */

export let DBINFO = null;

/** GET /api/modules —— 可关停的功能模块清单（设置页「模块管理」标签）。
 *
 * 与 `META.modules` 的分工：那个只有 `{id: 布尔}`，是**判据**（菜单过滤、路由
 * `guard` 用它，全站唯一出口是 `moduleEnabled()`）；这里是**展示数据**
 * （名称、说明、关停后果、配置态 vs 运行态），只有设置页在渲染时读。
 * 两者都随「重取 meta + 重绘」一起刷新，切模块后不会各说各话。 */

export let MODULES = null;

/** GET /api/ledgers —— 当前用户可访问的账本列表（顶栏切换器 + 设置页账本管理）。
 *  每项含 { id, name, kind, role, baseCurrency, isArchived, ... }。
 *  与 DB 的关系：DB 是**当前账本**的全量快照；LEDGERS 是**账本列表**（跨账本）。 */
export let LEDGERS = null;

/** 批量删除用：勾选的流水 id。只作用于当前一页，换页 / 换筛选条件即清空。 */

export const TX_SEL = new Set();
/** 回收站里的勾选。 */

export const TRASH_SEL = new Set();
/** 对账页的勾选 = 「这笔已核对」；进入页面时按后端下发的核对标记回填。 */

export const RECON_SEL = new Set();
/** 当前已渲染页面的 id 列表 —— 「全选本页」与「是否全选」判断都靠它。 */

export const PAGE_IDS = { tx: [], trash: [], recon: [] };

/**
 * 资产详情页「关联流水」标签的两个**视图状态**（2026-10-09）。
 *
 * ⚠️ 为什么放 store 而不是 `views/asset-detail.js` 的模块级变量：
 *    「解除关联 / 关联新流水 / 切 tab」之后走的是 `loadAssetDetail()` +
 *    `requestRender()` **整页重绘**，模块级变量会被重新初始化 —— 用户刚输到
 *    一半的搜索词、刚展开的那个月会当场消失。
 *    两者都是**就地 mutate** 的对象 / 容器，按本文件规矩不需要 setter（同 `TX_SEL`）。
 */

/** 关联流水列表的搜索词。**纯前端过滤**：数据已经整份在 `ASSET_DETAIL` 里了。 */
export const ASSET_TX_SEARCH = { q: '' };
/** 按月折叠：**展开**的月份键（`YYYY-MM`；缺失流水的那些归到 `MISSING` 组），空 = 全折叠。 */
export const ASSET_MONTH_OPEN = new Set();
/** 「流水已删除」那几行没有日期，单独成组时用的分组键。 */
export const ASSET_MONTH_MISSING = 'deleted';

/**
 * 对账页的上下文：看哪个账户、锚在哪个日期（后端据此推算周期）。
 * `on` 为空表示「本期」——不用前端自己算周期，翻期也由后端回的锚点驱动。
 */

export let RECON_CTX = { accountId: '', on: '' };

/**
 * 账户详情页的上下文：看哪个账户。与 :data:`RECON_CTX` 同款（都属于「某账户的子页面」），
 * 但**不合并**：对账页有自己的锚点日期，详情页没有 —— 挤进一个对象只会让两个页面
 * 互相写对方的字段。
 */

export let ACCOUNT_CTX = { accountId: '' };

/** 资产视图的路由上下文。`#/assets/<seg>` 的第二段有两种含义，靠这两个键区分：
 *  · `assetId` —— 在看哪一件资产（`#/assets/as_xxx`）
 *  · `sub`     —— 站在哪个**子页**上：`''` = 列表 / `'settings'` = 资产管理设置
 *                （`#/assets/settings`，分类管理与资产回收站在那儿）
 *  ⚠️ `sub` 不能省成「把 settings 当 assetId 传」：那样它会被当成一件资产去查，
 *  查不到就命中 registry 那条「该资产已被删除」的兜底，弹一个莫名其妙的 toast。
 *  与 `ACCOUNT_CTX` 同一套做法 —— 路径参数解码进这里，视图渲染时现取。 */
export let ASSET_CTX = { assetId: '', sub: '' };
/** `ASSET_CTX.sub` 的唯一取值（此刻只有这一个子页）—— 路由与视图共用同一份字面量，
 *  别在两处各写一遍 `'settings'`（改一处漏一处，表现是「点进去落在列表上」）。 */
export const ASSET_SUB_SETTINGS = 'settings';
/** 资产详情页的当前标签：attachments（附件）/ tx（关联流水）。 */
export let ASSET_DETAIL_TAB = 'attachments';
/** 资产管理设置子页（`#/assets/settings`）的当前标签：categories（分类设置）/ trash（资产回收站）。
 *  两块内容的体量差得很远（分类常年三五项，回收站可能空、也可能几十行），
 *  上下堆在一起时**点开回收站要先滚过整片分类** —— 所以拆成标签，各占一屏。
 *  与 `ASSET_DETAIL_TAB` 同一套做法：模块级状态 + setter，由路由 encode/decode 落进地址栏。 */
export let ASSET_ADMIN_TAB = 'categories';
/** 资产详情页「自定义信息」小节是否展开。全局一个布尔就够：详情页一次只看一件资产，
 *  折叠是「这一屏想清爽点」的临时动作，不值得按资产记忆。 */
export let ASSET_FIELDS_OPEN = true;
/** 详情页数据（`{ item, albums, links }`），单独一个可变全局。 */
export let ASSET_DETAIL = null;
/** 资产回收站（已软删除的资产）。 */
export let ASSET_TRASH = null;

/** 设置页当前标签。设置里每块互不相干的功能各占一个标签，
 *  免得为了改一个汇率把整页从头滚到尾。 */

export let SET_TAB = 'appearance';

/* ============================================================
 * 三、展示层数据访问（全部读自后端快照）
 * ============================================================ */
export const accById = id => DB.accounts.find(a => a.id === id);

export const tagById = id => DB.tags.find(t => t.id === id);

export const partyById = id => DB.parties.find(p => p.id === id);

/** 当前账本成员：`userId` → `{userId, username, displayName, role}`（无则 undefined）。
 *
 *  名单由 `GET /api/state` 的 `members` 下发（后端 `services/state.py::members_of`），
 *  用途只有「把流水上的 `userId`（记账人）翻成能读的名字」。
 *
 *  ⚠️ 它只覆盖**当前账本**。操作日志页跨账本（`scope=mine` / `all`）时，
 *  行上的操作人**不走这里** —— 直接用后端挂在每行上的 `actor`
 *  （见 `AUDIT_PAGE` 的说明）。 */
export const memberById = id => ((DB && DB.members) || []).find(m => m.userId === id);

/** 记账人显示名。查不到时**返回空串**，由调用方决定「整段不渲染」还是「显示原始 id」。
 *
 *  为什么不是返回「未知用户」：单用户账本里 `userId` 永远能查到，一旦返回
 *  占位名，界面上每条流水都会多出一行无信息量的「未知用户」——
 *  那会把「多人共用账本」这个信号淹没在噪音里。 */
export const memberLabel = id => (id ? (memberById(id) || {}).displayName || '' : '');

/** 资产状态的中文名（「在用 / 闲置 / 已处置」）。
 *
 *  字典由 `GET /api/assets` 的 `statuses` 下发（后端 `domain/catalog.py` 是唯一真相）。
 *  认不出的值**原样返回 id** —— 界面上显示 `in_use` 很难看，但比显示空白好：
 *  空白会让人以为「这件资产没有状态」。
 *  列表卡片、详情页头部、表单下拉三处都用它，别各写一份（改字典时只改一处）。
 */
export const assetStatusLabel = v => ((ASSETS.statuses || []).find(s => s.value === v) || {}).label || v || '';

/** 状态徽标的配色（`badge` 的修饰类）。
 *  `disposed`（已处置）刻意用**默认灰** —— 它是「退场」，给个彩色反而像是还在用。
 *  与 `assetStatusLabel` 成对：列表卡片和详情页头部都用这一份，别各写一份。 */
export const ASSET_STATUS_CLASS = { in_use: 'info', idle: 'warn', disposed: '' };

export const groupById = id => DB.groups.find(g => g.id === id);

export const curByCode = c => DB.currencies.find(x => x.code === c) || { code: c, symbol: c, rate: 1, name: c };

export const accountType = a => META.accountTypes.find(x => x.v === (a && a.type));

/**
 * 交易类型目录（**由后端下发**，见 `GET /api/meta` 的 `transactionTypes`）。
 *
 * 🚨 存在的理由：这份目录原先在前端**硬编码了两处** ——
 *   · `views/tx.js` 的流水页类型筛选下拉（逐条列 6 个 `<option>`）；
 *   · `forms/tx-form.js` 的 `TX_TABS`（记账表单的 5 个页签）。
 * 后端的个人侧 `TRANSACTION_TYPES` 与 `TxType` 契约才是权威，前端抄一份的后果是
 * **加类型时它不会自己长出来**（`docs/架构/后端架构.md` §场景 D 把它列为第 10/11 条
 * 必改落点）。现在改成读 `META.transactionTypes`，前端不再持有类型清单。
 *
 * `TX_TYPE_FALLBACK`：META 还没到（首屏竞态）或老后端没下发这个键时，用**最小可用
 * 的一份**顶上而不是渲染空下拉 —— 空下拉会让用户以为「类型筛选坏了」。
 * 它与后端契约同源（`schemas.TxType`），只在拿不到权威目录时才用。
 */
const TX_TYPE_FALLBACK = [
  { v: 'expense', lbl: '支出' }, { v: 'income', lbl: '收入' },
  { v: 'transfer', lbl: '转账' }, { v: 'exchange', lbl: '兑币' },
];

export const txTypeOptions = () => {
  const list = (META && Array.isArray(META.transactionTypes) && META.transactionTypes.length)
    ? META.transactionTypes : TX_TYPE_FALLBACK;
  return list.map(t => ({ v: t.v, lbl: t.lbl }));
};

/** 某个交易类型的显示名（找不到时回退成原值，别渲染成 undefined）。 */
export const txTypeLabel = v => {
  const hit = txTypeOptions().find(t => t.v === v);
  return hit ? hit.lbl : v;
};

/**
 * 功能模块是否开启（后端 `GET /api/meta` 下发的 `modules` 段）。
 *
 * 缺省 **`true`** 是刻意的：老后端 / 缓存的旧 META 没有这个字段时，模块照常显示。
 * 写成缺省 `false` 的后果是「一次接口字段缺失 ⇒ 整个功能凭空消失」，
 * 而用户只会以为数据被删了。
 *
 * 关停要**四道闸同时落**（菜单 / 路由 guard / 设置标签 / 后端不注册路由），
 * 这个函数只负责前两道中的「判据」，别在别处自己写 `META.modules?.x === true`。
 */
export const moduleEnabled = name => !!(META && META.modules ? META.modules[name] : true);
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
/** **备抵科目**（累计折旧 / 累计摊销）：资产的减项，不是资金账户也不是转账对手方。 */
export const isContraAcc = a => !!(a && (a.metaData || {}).contra);
/** **非资金资产子类型**：预付费用 / 固定资产 / 无形资产是科目不是钱包。 */
export const NON_FUNDING_ASSET_TYPES = ['prepaid', 'fixed', 'intangible'];
/** 资金账户 —— 侧栏「账户 N」、账户下拉、账户卡片页的统一口径。
 *
 *  「分类 = 账户」之后 DB.accounts 里混进了收入 / 支出两棵科目树和 5 个根科目，
 *  所以除了排掉系统科目，还必须再卡几道：
 *  ① 只看 asset / liability 性质 —— 否则「餐饮」能被选成资金腿；
 *  ② 只看叶子 —— 「流动资产 / 信用负债」这类中间层只是聚合文件夹，
 *     算进来会让侧栏凭空多出好几个「账户」；
 *  ③ 排掉带 ``metaData.root`` 标记的根科目。**这一条不能靠 ② 兜住**：
 *     真实库里用户的账户是老数据、没有挂到树上，于是「资产 / 负债」两个根
 *     **没有子节点**，按 ② 反而是「叶子」——漏了这条侧栏就会多出两个假账户；
 *  ④ 排掉**标的持仓科目**（``metaData.holding``）—— 买卖只谈标的，不谈证券账户，
 *     这只科目是后端按标的自动维护的，不属于用户的资金账户；
 *  ⑤ 排掉**备抵科目**（``metaData.contra``）—— 累计折旧是资产的减项，不是钱包；
 *  ⑥ 排掉**非资金资产科目**（type 为 prepaid/fixed/intangible）—— 它们是科目不是钱包。 */

export const isFundingAcc = a => !!(a && !a.isSystem
  && WORTH_NATURES.includes(a.nature) && !a.hasChildren
  && !(a.metaData || {}).root && !isHoldingAcc(a)
  && !isContraAcc(a) && !NON_FUNDING_ASSET_TYPES.includes(a.type));

/** 转账对手方 —— 比 isFundingAcc 宽松：非资金资产科目放行（钱换成设备是资产内部重分类）；
 *  比它严格：备抵科目不做转账目标。 */
export const isTransferAcc = a => !!(a && !a.isSystem
  && WORTH_NATURES.includes(a.nature) && !a.hasChildren
  && !(a.metaData || {}).root && !isHoldingAcc(a) && !isContraAcc(a));

/* ============================================================
 * 四之二、钱包：一个真实世界账户 = 母账户 + 每个币种一个叶子
 *
 * 「招行同时有人民币和美元」在复式记账里只能是**两个科目**（不同币种没法直接
 * 相加，必须过汇率），但用户在心里认它是一个账户。于是中间插一层不装钱的
 * 母账户做聚合：底层分立、界面聚合。判据只看后端打的标记，与持仓科目同款。
 * ============================================================ */
export const isWalletAcc = a => !!(a && (a.metaData || {}).wallet);

/** 某个母账户下的币种科目（叶子）。 */

export const walletChildrenOf = walletId =>
  DB.accounts.filter(a => a.parentId === walletId && !isWalletAcc(a));

/** 这个 id 背后真正该被当作「一个账户」的那层壳（传叶子也能回来它的母）。 */

export const walletOf = id => {
  const a = accById(id);
  if (!a) return null;
  if (isWalletAcc(a)) return a;
  const parent = a.parentId ? accById(a.parentId) : null;
  return isWalletAcc(parent) ? parent : null;
};

/** 整户合计（折本位币）：各币种**各自折算后再相加**，不能先加原币。 */

export const walletTotal = walletId =>
  walletChildrenOf(walletId).reduce((s, c) => s + toBase(accountBalance(c.id), c.currency), 0);

/** 卡片行的合计：钱包走整户合计，散落的单账户走它自己的余额。 */

export const rowBaseTotal = a => isWalletAcc(a) ? walletTotal(a.id) : toBase(accountBalance(a.id), a.currency);

/** 卡片上**不再**有「当前看哪个币种」这个状态：多币种账户本来就只有两三个币种，
 *  一张卡一次把所有币种各列一行，比「左侧药丸切换、其余藏起来」更好读。
 *  随之删掉的是 `walletPick` / `pickWalletCurrency` / `pickedWalletChild`。 */

/** **账户页 / 分组统计里的一「行」** = 一个钱包，或一个还没升层的老账户。

 *  判据收在这里是因为「不能重复计数」这件事很要命：多币种账户已经是 N 条科目，
 *  侧栏 / 分组若按叶子数就会把一张卡数成四五个账户。
 *  */

export const isAccountRow = a => !!a && !a.isSystem
  && WORTH_NATURES.includes(a.nature) && !isHoldingAcc(a) && !(a.metaData || {}).root
  && (isWalletAcc(a) || !walletOf(a.id));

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

/* ============================================================
 * 五、渲染核心
 * ============================================================ */
export let currentView = 'dashboard';

export let ROUTE_HASH = '';

/** 写地址栏：push=true 新增一条历史（导航），false 原地改写（视图内状态）。 */

/* ============================================================
 * 九·二、视图：投资（全部数据来自 GET /api/investment）
 * ------------------------------------------------------------
 * 为什么必须有个落点：买入 / 卖出时用户只选「资金账户 + 标的」，承载数量与成本的
 * 那条腿是**后端按标的自动维护的持仓科目**，它既不在账户页、也不在账户下拉里。
 *
 * 与旧「持仓」页的两处关键差别：
 *   ① **有范围** —— 只有设置里选中的分组及其买入的标的进来（后端由流水派生归属）；
 *   ② **有引导态** —— 一个分组都没选时 `configured=false`，渲染「去选分组」的引导卡片，
 *      而不是一个空空如也、让人以为数据丢了的页面。
 *
 * 页面只做渲染：数量 / 成本 / 市值 / 未实现 / 已实现全部由后端算好。
 * 「成本」与「市值」并列展示是刻意的：试算平衡表按成本口径、这里按当前价，
 * 两者之差正是未实现损益，界面必须让它看得见。
 * ============================================================ */
export const INVEST_KIND_FILTER = { kind: '' };

/** 投资页当前子标签（7 个之一，见 catalog.js 的 `INVESTMENT_TABS`）。 */

export let INVEST_TAB = 'positions';

/* ============================================================
 * 十一·补：视图：投资 · 收益率明细表（粒度与分页均由后端完成）
 * ============================================================ */
/** `GET /api/investment/returns/series` 的**当前视图状态**：
 *  `{ grain, page, size, pages, total, start, end, items[] }`。
 *
 *  `grain`（day / month / year）与 `page` 是**请求参数**，翻页 / 切粒度时
 *  原地改（与 `TX_FILTER.page` 同一个做法：`RETURNS_TABLE.page--`），
 *  请求回来后**整体替换**走 `setRETURNS_TABLE()`。
 *
 *  切粒度必须把 `page` 归零：从「逐日第 30 页」切到「逐年」只剩 1 页，
 *  不归零的话后端只能夹取，用户看到的就是「点了按钮但页面没动」。
 *
 *  ⚠️ 它跟着 `INVESTMENT` 快照一起失效（见 `setINVESTMENT`）——
 *  明细表与页面顶部的 KPI 是同一份数据的两个出口，版本不一致就会出现
 *  「KPI 说累计收益 100，表里最后一行说 0」而两边都不报错。 */

export let RETURNS_TABLE = { grain: 'day', page: 0 };

/* ============================================================
 * 十、视图：流水（筛选与分页均由后端完成）
 * ============================================================ */
export const TX_FILTER = { type: '', accountId: '', tagIds: [], partyId: '', currency: '', category: '', userId: '', q: '', from: '', to: '', page: 0 };

/* ============================================================
 * 十·三、视图：操作日志（筛选与分页均由后端完成）
 * ------------------------------------------------------------
 * **没有 `scope`** —— 这一页只看「当前账本」，与流水 / 凭证同一套口径。
 * （后端接口仍支持 `scope=mine` / `all` 供 `?scope=` 直连排查，但页面
 *  一个 `scope` 参数都不发，详见 `views/audit.js` 抬头。）
 *
 * 与 `TX_FILTER` 同一套写法：**就地改属性**，不走 setter（它是容器，不是
 * 「整体替换」的全局）。新增字段时两处必须一起加 —— `router.js` 的
 * `resetAuditFilter()` 与 `AUDIT_FILTER` 的字面量各有一份键名清单，
 * 漏一处的表现是「筛选刷新后静默丢失」，不报错、不白屏。
 * ============================================================ */
export const AUDIT_FILTER = { action: '', targetType: '', userId: '', q: '', from: '', to: '', page: 0 };

/** `GET /api/audit/logs` —— 当前页日志。
 *  `{ items, total, page, pages, size, scope }`；每行自带 `actor`
 *  （操作人 `{userId, username, displayName}`，**由后端翻译**，见下）。
 *
 *  🚨 每行的操作人**不靠 `DB.members` 查** —— 那一份只覆盖**当前**成员，
 *  而日志里的操作人可能**已经不在账本里**（被移出的成员留下的记录），
 *  查不到就成了空白。后端 `services/audit.py::list_logs` 已经把 `actor`
 *  逐行挂在返回体上（查不到的按原始 id 降级），直接用，别自己再查一遍。 */
export let AUDIT_PAGE = null;

/** `GET /api/audit/overview` —— 顶部汇总（总条数 / 今日 / 操作人榜 / 动作榜 / 资源榜）。
 *
 *  同时充当**筛选下拉的取值域**：`actions` / `targetTypes` 两项带 `present`
 *  标记（该动作/资源在本范围内**有没有出现过**），下拉只渲染 `present` 的，
 *  于是「选了个一条都没有的选项、列表空白」不会发生。 */
export let AUDIT_STATS = null;

/* ------------------------------------------------------------
 * 写入口：ESM 的 import 绑定是只读的，改状态必须走这里。
 * ------------------------------------------------------------ */
export function setDB(v) { DB = v; }
export function setMETA(v) { META = v; }
export function setDASH(v) { DASH = v; }
export function setTXPAGE(v) { TXPAGE = v; }
export function setFXPAGE(v) { FXPAGE = v; }
export function setLIABPAGE(v) { LIABPAGE = v; }
export function setJRPAGE(v) { JRPAGE = v; }
export function setJRTRIAL(v) { JRTRIAL = v; }
export function setFS_BALANCE_SHEET(v) { FS_BALANCE_SHEET = v; }
export function setFS_INCOME_STATEMENT(v) { FS_INCOME_STATEMENT = v; }
export function setFS_CASH_FLOW(v) { FS_CASH_FLOW = v; }
export function setRECON_BOARD(v) { RECON_BOARD = v; }
export function setACCOUNT_OV(v) { ACCOUNT_OV = v; }
export function setRECONS(v) { RECONS = v; }
export function setINSTS(v) { INSTS = v; }
export function setDEPRS(v) { DEPRS = v; }
export function setRECURRING(v) { RECURRING = v; }
export function setINCOMESHARES(v) { INCOMESHARES = v; }
export function setINVOICES(v) { INVOICES = v; }
export function setTODO_TASKS(v) { TODO_TASKS = v; }
export function setTODO_RULES(v) { TODO_RULES = v; }
export function setWARDROBE(v) { WARDROBE = v; }
export function setASSETS(v) { ASSETS = v; }
export function setINVESTMENT(v) {
  INVESTMENT = v;
  // 明细表是同一份数据的另一个出口（按页取），快照一换就必须重取 ——
  // 否则页面顶部的 KPI 与表里最后一行的数字会来自两个版本。
  // 保留用户选的粒度，页码归零（旧页码在新版本里可能已经不存在）。
  RETURNS_TABLE = { grain: RETURNS_TABLE.grain, page: 0 };
}
export function setINVEST_TAB(v) { INVEST_TAB = v; }
export function setRETURNS_TABLE(v) { RETURNS_TABLE = v; }
export function setAUDIT_PAGE(v) { AUDIT_PAGE = v; }
export function setAUDIT_STATS(v) { AUDIT_STATS = v; }
export function setTRASH(v) { TRASH = v; }
export function setDBINFO(v) { DBINFO = v; }
export function setMODULES(v) { MODULES = v; }
export function setLEDGERS(v) { LEDGERS = v; }
export function setRECON_CTX(v) { RECON_CTX = v; }
export function setACCOUNT_CTX(v) { ACCOUNT_CTX = v; }
export function setASSET_CTX(v) { ASSET_CTX = v; }
export function setASSET_DETAIL_TAB(v) { ASSET_DETAIL_TAB = v; }
export function setASSET_ADMIN_TAB(v) { ASSET_ADMIN_TAB = v; }
export function setASSET_FIELDS_OPEN(v) { ASSET_FIELDS_OPEN = v; }
export function setASSET_DETAIL(v) { ASSET_DETAIL = v; }
export function setASSET_TRASH(v) { ASSET_TRASH = v; }
export function setSET_TAB(v) { SET_TAB = v; }
export function setCurrentView(v) { currentView = v; }
export function setROUTE_HASH(v) { ROUTE_HASH = v; }

