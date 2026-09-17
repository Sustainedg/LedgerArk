/* ============================================================
 * 视图：投资（外壳）—— 7 个子标签的标签栏、引导态与分派。
 *
 * 这一页**取代**了原来的「持仓」页。差别不只是改名：
 *   · 有**范围** —— 只有设置里选中的分组、以及经由这些账户买入的标的进来；
 *   · 有**引导态** —— 一个分组都没选时不给空页面，而是告诉用户去哪选；
 *   · 有**关停** —— 模块关掉时这一整页都不存在（由 registry 的 guard 挡在外面）。
 *
 * 七个子标签各占一个文件，这里只负责「画标签栏 + 分派」。
 * 数据全部来自 `GET /api/investment` 一次下发的快照，本目录不重新算任何数字。
 * ============================================================ */
import { INVESTMENT_TABS, investTabLabel } from '../../core/catalog.js';
import { $, escapeHtml } from '../../core/dom.js';
import { investTabHref } from '../../core/router.js';
import { DB, INVEST_TAB, INVESTMENT } from '../../core/store.js';
import { renderInvestAnalysis } from './analysis.js';
import { renderInvestAnnual } from './annual.js';
import { renderInvestCash } from './cash.js';
import { renderInvestPositions } from './positions.js';
import { renderInvestRealized } from './realized.js';
import { renderInvestReturns } from './returns.js';
import { renderInvestUnrealized } from './unrealized.js';

/** 子标签 → 渲染函数。加一个标签 = 这里加一行 + `catalog.js` 加一项。 */
const RENDERERS = {
  positions: renderInvestPositions,
  cash: renderInvestCash,
  analysis: renderInvestAnalysis,
  returns: renderInvestReturns,
  annual: renderInvestAnnual,
  realized: renderInvestRealized,
  unrealized: renderInvestUnrealized,
};

export function renderInvestment(view) {
  const d = INVESTMENT || {};

  view.innerHTML = `
    <div class="tabs" id="inv-tabs">
      ${INVESTMENT_TABS.map(x => `<a href="${investTabHref(x.t)}" data-inv-tab="${x.t}"
        class="${x.t === INVEST_TAB ? 'active' : ''}">${escapeHtml(x.lbl)}</a>`).join('')}
    </div>
    <div id="inv-body"></div>`;

  const body = $('#inv-body', view) || $('#inv-body');
  if (!d.configured) {
    body.innerHTML = guidanceHTML(d);
    return;
  }
  (RENDERERS[INVEST_TAB] || renderInvestPositions)(body);
}

/* ------------------------------------------------------------
 * 引导态：一个分组都没选
 * ------------------------------------------------------------
 * 这是**最容易做错的一处**。后端对「未配置」返回的是 `configured=false` + 空数组，
 * 而不是 404 / 500 / 报错。若前端不做区分，用户看到的就是一个干干净净的空页面 ——
 * 他会以为「我的持仓没了」，而不是「我还没选分组」。
 *
 * 所以这里必须：① 说清楚发生了什么；② 给**一键**去设置的出口；
 * ③ 把「当前账本里其实有 N 只标的在范围外」说出来（否则他连该选哪个分组都不知道）。
 * ------------------------------------------------------------ */

function guidanceHTML(d) {
  const excluded = (d.scope && d.scope.excludedHoldings) || [];
  const stale = (d.scope && d.scope.staleGroupIds) || [];
  const groups = DB.groups || [];
  return `
    <div class="card" style="max-width:640px;margin:24px auto;text-align:center">
      <div style="font-size:34px;line-height:1">🧭</div>
      <div style="font-weight:700;font-size:16px;margin:10px 0 6px">先选择纳入「投资」的账户分组</div>
      <div class="muted small" style="margin-bottom:16px">
        投资页只统计<b>设置里选中的分组</b>下的账户，以及经由这些账户买入的标的。
        选好之后，持仓、现金、收益率与损益会一并出现在这里。
      </div>
      <!-- 真链接而不是 data-act：设置页那个标签本来就有自己的 URL（#/settings/investment），
           点它等于导航过去，不需要任何 JS 处理函数，也就不必在动作表里占一项。 -->
      <a class="btn primary" href="#/settings/investment" id="invest-go-settings">去设置 · 选择分组</a>
      ${groups.length ? '' : `<div class="muted small" style="margin-top:12px">
        你还没有建过分组 —— 也可以直接到「账户」页给账户分组。</div>`}
    </div>

    ${stale.length ? `<div class="notice warn" style="max-width:640px;margin:0 auto 16px">
      设置里还留着 ${stale.length} 个<b>已经删掉的分组</b>（${stale.map(escapeHtml).join('、')}）。
      它们不会让范围变宽，只是占位 —— 到设置里重新选一次即可清掉。
    </div>` : ''}

    ${excluded.length ? `<div class="card" style="max-width:640px;margin:0 auto">
      <div style="font-weight:700;margin-bottom:10px">账本里已经有 ${excluded.length} 只标的</div>
      <div class="muted small" style="margin-bottom:10px">
        选好分组后，其中经由这些账户买入的会进投资页；其余的仍留在账户页与试算平衡表里，不会丢。
      </div>
      <div class="row" style="flex-wrap:wrap;gap:6px">
        ${excluded.slice(0, 20).map(e => `<span class="badge">${escapeHtml(e.code)}</span>`).join('')}
        ${excluded.length > 20 ? `<span class="badge">…等 ${excluded.length} 只</span>` : ''}
      </div>
    </div>` : ''}
  `;
}

/** 子标签当前标题（页面面包屑 / 调试用）。 */

export const currentInvestTabLabel = () => investTabLabel(INVEST_TAB);
