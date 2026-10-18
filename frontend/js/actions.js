/* ============================================================
 * 动作派发：`data-act` 的统一入口。
 *
 * 全站只有一个 click 委托，所有按钮都走 `data-act` + `data-id`。
 *
 * 本文件**只做三件事**：挂委托、组装本次点击的上下文、把各分片的动作表合并。
 * 132 个动作本身按域拆在 `actions/<域>.js`（见 buildActions 里的清单）：
 *
 *   流水与回收站 12 · 账户与分类树 14 · 分期/折旧/定期 17 · 对账 9
 *   收入分摊 8 ·
 *   待办 14 · 基础目录 14 · 存储与云盘 18 · 外观与模块 7 · 投资分组 3
 *   电子衣柜 12 · 资产管理 12
 *
 * 以前是一条约 350 行的 `if (a === 'xxx')` 链 —— 加一个动作要往中间插一段，
 * 且没法阻止两个视图注册同名 action；再往前是 700 行的单张大对象字面量，
 * 改一个存储动作要在一个文件里翻 700 行、还得担心撞上别人的键。现在：
 *   - 加动作 = 去对应域的文件加一行，不用读完整条链
 *   - 域之间拼不出重名 —— 每个分片是独立模块，同名键会各自生效而不会互相覆盖，
 *     真要防重复就靠 `assertNoDup`（下面合并时直接抛）
 *   - `data-act` 的完整性由 e2e_test.py §0 静态校验兜底
 *     （模板里用到但表里没有的 action 会直接报错）
 *
 * 每次点击重建这张表只是几百个闭包，代价可以忽略；换来的是 handler 里
 * 能直接闭包捕获 id / guard / wallpaperPatch，不必给每个 handler 传参。
 * ============================================================ */
import { num } from './core/dom.js';
import { handleError } from './core/notify.js';
import { navTo } from './core/router.js';
import { DB } from './core/store.js';

import { buildAccountActions } from './actions/account.js';
import { buildAppearanceActions, makeWallpaperPatch } from './actions/appearance.js';
import { buildAssetsActions } from './actions/assets.js';
import { buildIncomeShareActions } from './actions/income_share.js';
import { buildInvestmentActions } from './actions/investment.js';
import { buildPlanActions } from './actions/plan.js';
import { buildReconActions } from './actions/recon.js';
import { buildStorageActions } from './actions/storage.js';
import { buildTaxonomyActions } from './actions/taxonomy.js';
import { buildTodoActions } from './actions/todo.js';
import { buildTxActions } from './actions/tx.js';
import { buildWardrobeActions } from './actions/wardrobe.js';
import { handleDriveAction } from './views/clouddrive.js';
import { openInstDetail } from './views/installments.js';
import { openDeprDetail } from './views/depreciations.js';
import { openRecDetail } from './views/recurring.js';

/**
 * 合并各域的动作表。
 *
 * 🚨 `Object.assign` 的**后写覆盖**语义在这里是优点而不是隐患：万一两个域
 * 注册了同名 action，后合并的那个会赢，问题会立刻暴露成「某个按钮行为不对」，
 * 而不会被静默吞掉。所以这里只加一条启动期断言，把「谁撞了谁」直接报出来。
 */
const assertNoDup = (merged, ownerOf) => {
  const dupes = [...merged].filter(k => ownerOf.filter(o => Object.hasOwn(o, k)).length > 1);
  if (dupes.length) throw new Error(`动作表有重名键：${dupes.join(', ')}`);
};

function buildActions(ctx) {
  const slices = [
    buildTxActions(ctx),
    buildAccountActions(ctx),
    buildPlanActions(ctx),
    buildIncomeShareActions(ctx),
    buildReconActions(ctx),
    buildTodoActions(ctx),
    buildTaxonomyActions(ctx),
    buildInvestmentActions(ctx),
    buildStorageActions(ctx),
    buildAppearanceActions(ctx),
    buildWardrobeActions(ctx),
    buildAssetsActions(ctx),
  ];
  assertNoDup(slices.flatMap(Object.keys), slices);
  return Object.assign({}, ...slices);
}

document.addEventListener('click', async e => {
  // 导航项 / 标签页都是 <a href="#/...">：中键、⌘+点击一律交还浏览器（新标签页打开），
  // 左键才拦下来走前端路由（这样右键复制到的子链接与地址栏一致）。
  const plain = e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey;

  const nav = e.target.closest('[data-nav]');
  if (nav) {
    if (!plain) return;
    e.preventDefault();
    await navTo(nav.dataset.nav);
    return;
  }

  // 设置页的标签切换：改状态后整页重来一遍，由 requestRender() 按标签决定要不要补取数
  const tab = e.target.closest('[data-set-tab]');
  if (tab) {
    if (!plain) return;
    e.preventDefault();
    await navTo('settings', { tab: tab.dataset.setTab });
    return;
  }

  // 整张账户卡可点进详情页。判据里的 `!closest('[data-act]')` 不能省：
  // 卡内按钮（记一笔 / 对账 / 编辑…）都带 `data-act`，点它们只该走下面那条分支，
  // 否则「点编辑」会同时打开编辑弹窗与详情页。
  const card = e.target.closest('[data-acc-open]');
  if (card && !e.target.closest('[data-act]')) {
    if (!plain) return;
    e.preventDefault();
    await navTo('account', { account: { accountId: card.dataset.accOpen } });
    return;
  }

  // 资产卡整卡可点进详情（`#/assets/<id>`）。同样用 `!closest('[data-act]')` 排除
  // 卡内的编辑 / 删除按钮 —— 那两个是 `data-act`，会被上面的分支先接走。
  const aCard = e.target.closest('[data-asset-open]');
  if (aCard && !e.target.closest('[data-act]')) {
    if (!plain) return;
    e.preventDefault();
    await navTo('assets', { asset: { assetId: aCard.dataset.assetOpen } });
    return;
  }

  // 分期列表行可点开详情弹窗。同样用 `!closest('[data-act]')` 排除行内编辑/删除按钮。
  const instRow = e.target.closest('[data-inst-open]');
  if (instRow && !e.target.closest('[data-act]')) {
    if (!plain) return;
    e.preventDefault();
    openInstDetail(instRow.dataset.instOpen);
    return;
  }

  // 折旧列表行可点开详情弹窗（同分期模式）。
  const deprRow = e.target.closest('[data-depr-open]');
  if (deprRow && !e.target.closest('[data-act]')) {
    if (!plain) return;
    e.preventDefault();
    openDeprDetail(deprRow.dataset.deprOpen);
    return;
  }

  // 定期交易列表行可点开详情弹窗（同分期 / 折旧模式）。
  const recRow = e.target.closest('[data-rec-open]');
  if (recRow && !e.target.closest('[data-act]')) {
    if (!plain) return;
    e.preventDefault();
    openRecDetail(recRow.dataset.recOpen);
    return;
  }

  const act = e.target.closest('[data-act]');
  if (!act) return;
  const a = act.dataset.act, id = act.dataset.id;

  const guard = async fn => { try { await fn(); } catch (err) { handleError(err); } };
  const wallpaperPatch = makeWallpaperPatch();

  const handler = buildActions({ act, id, a, guard, wallpaperPatch })[a];
  if (handler) return await handler();
});
/* 文件选择框的 change 事件不走 click 委托 —— 用户选完文件后才触发，
   此时 input.files 有值，交给 handleDriveAction 处理上传。 */
document.addEventListener('change', async e => {
  const act = e.target.closest('[data-act]');
  if (!act) return;
  const a = act.dataset.act;
  if (a !== 'drive-upload-input') return;
  try { await handleDriveAction(act, act.dataset.id); } catch (err) { handleError(err); }
});