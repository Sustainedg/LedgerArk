/* ============================================================
 * 视图：试算平衡表（独立一级菜单页面）。
 * ------------------------------------------------------------
 * 2026-10-17 从凭证明细页拆出为独立页面。试算平衡表是全账借贷合计的
 * 体检工具：借方合计 = 贷方合计 ⇒ 账务自洽。它不随凭证明细的区间筛选
 * 变化 —— 永远是全账口径，所以没有 period 选择器。
 *
 * 渲染辅助（trialBalancedBadge / trialBalanceRows）复用 journal.js 的，
 * 避免把同一套「科目 × 借方 × 贷方 × 余额」的画法写两份。
 * ============================================================ */
import { fmtBase } from '../core/format.js';
import { JRTRIAL } from '../core/store.js';
import { trialBalancedBadge, trialBalanceRows } from './journal.js';

export function renderTrialBalance(view) {
  const tb = JRTRIAL;
  const totals = (tb && tb.totals) || {};
  view.innerHTML = `
    <div class="muted small" style="margin-bottom:14px;max-width:620px">
      这里是<b>账务口径</b>的全账体检：每笔业务生成一张复式凭证，借贷必须相等；
      账户的期初余额也已入账（对方科目「期初权益」），因此全账借方合计恒等于贷方合计。
      月末结账会额外追加一张<b>「结转损益」</b>凭证，把当期损益结平到「结转损益」科目。
      若借贷不相等，说明分录生成有缺腿 —— 不平当场可见。
    </div>

    <div class="card tb-card">
      <div class="card-h">
        <h3>试算平衡</h3>
        <span class="muted small">借 ${fmtBase(totals.debit)} · 贷 ${fmtBase(totals.credit)} · ${trialBalancedBadge(tb)}</span>
      </div>
      <div class="list-card tb-table">
        <div class="row2" style="color:var(--muted);font-weight:500">
          <div class="meta">科目</div>
          <div style="min-width:96px;text-align:right">借方合计</div>
          <div style="min-width:96px;text-align:right">贷方合计</div>
          <div style="min-width:112px;text-align:right">余额</div>
        </div>
        ${trialBalanceRows(tb)}
      </div>
    </div>
  `;
}
