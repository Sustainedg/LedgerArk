/* ============================================================
 * 视图外壳：收入分摊（概览 / 计划列表）。
 *
 * 只做三件事：画外壳、把当前期数弹窗交给detail、给空态一句「为什么空 +
 * 下一步去哪」。所有金额与状态都读后端下发的快照（INCOMESHARES），
 * 视图里不做任何业务计算 —— 这个模块最容易犯的错就是自己数「已执行几期」，
 * 而那个数必须与合同负债科目的余额一致，只有后端算得出这个一致性。
 * ============================================================ */
import { $ } from '../../core/dom.js';
import { INCOMESHARES } from '../../core/store.js';
import { openShareDetail } from './detail.js';
import { renderSharePlans } from './plans.js';

export function renderIncomeShare(view) {
  const plans = (INCOMESHARES && INCOMESHARES.plans) || [];

  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">
        一次性收取的年费先挂成合同负债，之后按期分摊确认为收入。
        收款凭证在建立计划时立即生成，摊销凭证由系统按期自动生成，也可手动立即执行。
      </div>
      <button class="btn primary" data-act="new-share">新建分摊计划</button>
    </div>
    <div id="share-body"></div>
  `;

  const body = $('#share-body');
  if (!plans.length) {
    body.innerHTML = `<div class="empty">
      还没有收入分摊计划。<br />
      「客户一次付清一年服务费，但收入要按月确认」这类合同建在这里：
      系统会自动生成收款挂账凭证，并按期生成摊销凭证。
      <div style="margin-top:10px"><a data-act="new-share" style="cursor:pointer">立即新建</a></div>
    </div>`;
    return;
  }
  renderSharePlans(body);
}

/** 期数明细弹窗。计划卡上的「查看期数明细」调它。 */
export function openIncomeShareDetail(planId) {
  return openShareDetail(planId);
}
