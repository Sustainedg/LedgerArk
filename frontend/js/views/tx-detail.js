/* ============================================================
 * 流水详情弹窗：把一笔流水的**全部字段**摊开看，并就地编辑。
 *
 * 为什么需要一个「详情」而不是直接弹编辑表单
 * ------------------------------------------
 * 从资产页点一笔关联流水，用户想先确认「是不是这一笔」—— 日期、账户、分类、
 * 对象、标签、备注、金额。直接弹「编辑」把只读的确认动作也变成了改数据的入口，
 * 点错一下就是误改。所以先给一张只读的详情，**编辑按钮在它上面**，两步分开。
 *
 * 🚨 「编辑」复用流水页那套 `forms/tx-form.js::openTxForm()`，不另写一个表单 ——
 *    两处各写一个的结果是「资产页改完少了个字段」这种静默偏差。
 *    `openModal` 会重写 `#modal-root`，所以直接开表单就把详情弹窗替换掉了，
 *    不必先 `closeModal()`（先关再开会让遮罩动画重放一次、页面闪一下）。
 *
 * ⚠️ 数据取 `DB.transactions`（`/api/state` 的**全量**快照，不是分页那一页），
 *    所以「这笔在快照里」与 `openTxForm` 能不能找到它是**同一个前提** ——
 *    找不到就明确说「刷新一下」，绝不退化成「记一笔」（那会凭空多一笔流水）。
 * ============================================================ */
import { $, escapeHtml } from '../core/dom.js';
import { fmtDate, fmtMoney, fmtBase, fmtQty, fmtPrice } from '../core/format.js';
import { openModal } from '../core/modal.js';
import { toast } from '../core/notify.js';
import { DB, META, accById, partyById, tagById, toBase } from '../core/store.js';
import { openTxForm } from '../forms/tx-form.js';
import { openVoucherForm } from '../forms/voucher-form.js';
import { isCounterpartyTx, transferTypeLabel, txActorName, txAmountHTML, txBadges, txMetaText, txTitle } from '../ui/tx-common.js';

const TYPE_LABELS = {
  expense: '支出', income: '收入', transfer: '转账',
  exchange: '兑币', buy: '买入', sell: '卖出',
  // 收入分摊三型（系统生成，用户不能手工创建）。少了这三项，详情弹窗里
  // 「类型」一行会显示裸的英文 share_receipt —— 凭证摘要认得它、流水页
  // 认得它，唯独这个弹窗不认。
  share_receipt: '收款挂账', share_release: '摊销确认收入', share_refund: '提前终止退款',
};

/** 分类中文名：与 `tx-common.js::txTitle` 同一口径（后端的科目字典）。
 *
 *  🚨 **两棵树都要查，不能按 type 挑一棵。** 早先按 `t.type === 'expense' ? 支出 : 收入`
 *  二选一，而**转账 / 兑币 / 买卖 / 收入分摊**这几种流水的 `category` 落的是
 *  「支出树里那个『其他』叶子」（表单不给它们选分类，后端 `default_category` 兜的
 *  就是它）⇒ 拿支出科目去收入树里查，永远查不到 ⇒ 这一格渲染成**裸的科目 id**
 *  `exp_other__u_xxx`。两棵树合起来查就与 `txTitle` 真正同口径了。
 *
 *  最后再兜一层 `accById`：收入分摊三型（`share_*`）的 `category` 存的是**科目 id**
 *  而不是收支分类（是后端分录那条腿的科目，见 `income_share/services/shared.py`），
 *  它不在 `META.categories` 里 —— 不兜就会把那些行也渲染成裸 id。 */
function categoryLabel(t) {
  const cats = META.categories || {};
  const all = [...(cats.expense || []), ...(cats.income || [])];
  const hit = all.find(c => c.v === t.category);
  const acc = accById(t.category);
  return (hit && hit.lbl) || (acc && acc.name) || t.category || '—';
}

/**
 * 打开一笔流水的详情弹窗。
 * @param {string} txId
 * @param {object} [o]
 * @param {() => Promise<void>|void} [o.onSaved] 在详情里编辑并保存成功之后回调
 *        （资产页用它重新拉一次 `loadAssetDetail`，否则页面上的金额 / 备注还是旧的）
 * @returns {boolean} 是否打开成功（找不到这笔流水时返回 false）
 */
export function openTxDetail(txId, { onSaved } = {}) {
  const t = (DB.transactions || []).find(x => x.id === txId);
  if (!t) {
    toast('这笔流水不在当前数据里，请刷新页面后重试', 'error');
    return false;
  }

  const rows = [
    ['日期', escapeHtml(fmtDate(t.date)) + (t.time ? ` <span class="muted small">${escapeHtml(t.time)}</span>` : '')],
    ['类型', escapeHtml(TYPE_LABELS[t.type] || t.type)
      /* 往来转账把子类型一并摊开：详情页的职责就是把字段摊全，
         「借款 / 还款」这层语义只在转账下存在，其余类型不追加。 */
      + (isCounterpartyTx(t)
        ? ` <span class="badge liab">${escapeHtml(transferTypeLabel(t.transferType))}</span>` : '')],
    /* 折算口径与 `ui/tx-common.js::txAmountHTML` 一致（先信后端的 baseAmount，
       没有才按当前汇率折算），否则同一笔流水在两个地方会显示两个数。 */
    ['金额', escapeHtml(fmtMoney(t.amount, t.currency))
      + (t.currency !== DB.settings.baseCurrency
        ? ` <span class="muted small">≈ ${escapeHtml(fmtBase(Number(t.baseAmount) || toBase(Number(t.amount) || 0, t.currency)))}</span>`
        : '')],
    ['账户', escapeHtml((accById(t.fundAccountId || t.accountId) || {}).name || '—')
      + (t.toAccountId ? ` <span class="muted small">→ ${escapeHtml((accById(t.toAccountId) || {}).name || '—')}</span>` : '')],
    ['分类', escapeHtml(categoryLabel(t))],
    ['交易对象', t.partyId ? escapeHtml((partyById(t.partyId) || {}).name || '—') : '<span class="muted">—</span>'],
    /* 记账人：多用户共用账本时「这笔是谁记的」。**详情页永远显示** ——
       它的职责就是把全部字段摊开，一屏只有一个弹窗，不存在「太吵」的问题。
       （列表行上只在多成员账本 / 非本人记录时显示，见 `tx-common.js::txActorLabel`。）
       `userId` 为空的是**系统生成**的流水（定时任务 / 收入分摊 / 折旧计提），
       显示「系统」而不是空白 —— 空白会被读成「数据缺了」。 */
    ['记账人', escapeHtml(txActorName(t) || '系统')],
  ];
  /* 买卖：数量与单价是这笔流水的核心信息，单独两行，不与金额混在一起。 */
  if (t.type === 'buy' || t.type === 'sell') {
    rows.push(['标的', escapeHtml(t.instrument || '—')]);
    rows.push(['数量 / 单价', `${escapeHtml(fmtQty(t.qty))} 份 @ ${escapeHtml(fmtPrice(t.price))}`]);
  }
  if (t.installmentId) rows.push(['分期', `第 ${(t.periodIndex ?? 0) + 1} 期`]);
  const tags = (t.tagIds || []).map(id => tagById(id)).filter(Boolean);
  rows.push(['标签', tags.length
    ? tags.map(tg => `<span class="chip"><span class="dot" style="background:${tg.color}"></span>${escapeHtml(tg.name)}</span>`).join(' ')
    : '<span class="muted">—</span>']);
  rows.push(['核对', t.reconciledAt
    ? `<span class="badge success">已核对</span> <span class="muted small">${escapeHtml(fmtDate(t.reconciledAt))}</span>`
    : '<span class="muted">未核对</span>']);

  openModal({
    title: '流水详情',
    body: `
      <div class="tx-detail">
        <div class="tx-detail-top">
          <div style="min-width:0">
            <div class="tx-detail-title">
              <strong>${escapeHtml(txTitle(t))}</strong>${txBadges(t)}
            </div>
            <div class="muted small" style="margin-top:2px">${txMetaText(t)}</div>
          </div>
          ${txAmountHTML(t)}
        </div>
        <div class="tx-detail-grid">
          ${rows.map(([k, v]) => `<div class="tx-detail-row">
            <span class="k">${k}</span><span class="v">${v}</span>
          </div>`).join('')}
        </div>
        ${t.note ? `<div class="tx-detail-note">
          <span class="k">备注</span>
          <div class="v">${escapeHtml(t.note)}</div>
        </div>` : ''}
      </div>`,
    footer: `<span style="flex:1"></span>
      <button class="btn" data-close>关闭</button>
      <button class="btn primary" id="tx-detail-edit">编辑这笔流水</button>`,
    onMount(modal) {
      const btn = $('#tx-detail-edit', modal);
      if (!btn) return;
      btn.addEventListener('click', () => {
        /* 直接开表单 = 替换掉这个弹窗（openModal 重写 #modal-root）。
           保存成功后再回调 —— 让资产页把「这笔流水」的新金额 / 新备注取回来。
           voucher 流水（借贷凭证）走凭证表单 —— 与流水页 edit-tx 同一分派。 */
        const t = DB.transactions.find(x => x.id === txId);
        if (t && t.type === 'voucher') openVoucherForm(txId);
        else openTxForm(txId, {}, onSaved);
      });
    },
  });
  return true;
}
