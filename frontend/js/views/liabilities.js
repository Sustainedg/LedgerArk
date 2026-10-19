/* ============================================================
 * 视图：负债管理（个人账本）。
 * ------------------------------------------------------------
 * 「我欠谁多少钱」的专门页面。数据口径（与后端
 * modules/personal/domain/liabilities.py 同一套，前端不自己算钱）：
 *
 *   · 只统计**经过负债科目**（如「应付借款」）的往来转账 ——
 *     在「记一笔 → 转账」里选了 借款/还款/垫付/报销/收款/预付 类型、
 *     且两条腿之一落在负债科目上的流水才进来；
 *   · 方向由账户摆位决定：转出腿是负债科目 = 借入（欠款 +），
 *     转入腿是负债科目 = 还款（欠款 −）；
 *   · 按交易对象归组：借入合计 − 已还合计 = 当前欠款；
 *   · 借出 / 收回（应收方向）不进本页。
 *
 * 页面结构：顶部三个汇总数 → 每个交易对象一张卡（欠款降序，欠得最多的
 * 排最前）→ 点开一张卡懒加载该对象的逐笔往来明细。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, $$, escapeHtml, num } from '../core/dom.js';
import { fmtBase, fmtDate } from '../core/format.js';
import { handleError } from '../core/notify.js';
import { LIABPAGE, setLIABPAGE } from '../core/store.js';
import { transferTypeLabel } from '../ui/tx-common.js';
import { openTxForm } from '../forms/tx-form.js';

/* 展开状态是**模块级软状态**（与 clouddrive 的 currentUri 同一套做法）：
 * 不进地址栏（「哪张卡开着」不是可收藏的信息），切页再回来不保留 ——
 * 每次进页面都是收起的干净列表。 */
const expanded = new Set();

export function renderLiabilities(view) {
  const d = LIABPAGE || { totals: {}, items: [], liabilityAccounts: [] };
  const t = d.totals || {};
  const items = d.items || [];
  const accNames = (d.liabilityAccounts || []).map(a => a.name);

  view.innerHTML = `
    <div class="liab-head">
      <div class="liab-kpis">
        <div class="liab-kpi main"><div class="muted small">当前总欠款</div>
          <div class="amt exp" style="font-size:17px">${fmtBase(num(t.outstanding))}</div></div>
        <div class="liab-kpi"><div class="muted small">累计借入</div>
          <div style="font-size:15px">${fmtBase(num(t.borrowed))}</div></div>
        <div class="liab-kpi"><div class="muted small">累计已还</div>
          <div style="font-size:15px">${fmtBase(num(t.repaid))}</div></div>
        <div class="liab-kpi"><div class="muted small">往来对象</div>
          <div style="font-size:15px">${num(t.partyCount)} 人</div></div>
      </div>
      <button class="btn primary" id="liab-add">+ 记一笔往来</button>
    </div>
    <div class="muted small liab-scope">
      <span class="liab-scope-full">统计「记一笔 → 转账」里<b>经过负债科目</b>（${accNames.length ? `如「${escapeHtml(accNames[0])}」` : '如「应付借款」'}）的往来转账：
        转出腿挂在负债科目 = 借入（欠款增加），转入腿挂在负债科目 = 还款（欠款减少）。
        借出 / 收回（应收方向）不在此页。</span>
      <details class="liab-scope-brief"><summary><span class="liab-caret">▸</span>统计口径：经过负债科目的往来转账</summary>
        <div class="liab-scope-body">转出腿挂在负债科目（如「${escapeHtml(accNames[0] || '应付借款')}」）= 借入（欠款增加）；
          转入腿挂在负债科目 = 还款（欠款减少）。借出 / 收回（应收方向）不在此页。</div>
      </details>
    </div>
    <div class="card">
      <div class="card-h"><h3>各对象欠款</h3>
        <span class="muted small">按当前欠款降序 · 点开看逐笔明细</span></div>
      <div id="liab-list">${items.length ? items.map(liabRow).join('') : `
        <div class="empty">还没有经过负债科目的往来转账。<br>
          <span class="muted small">在「记一笔 → 转账」里选「借款」等往来类型、把一条腿放在负债科目（如「应付借款」）上，这里就会开始记账。</span></div>`}
      </div>
    </div>`;

  /* 记一笔往来：直接开表单并预选「转账」页签。方向 / 账户由用户在表单里摆，
     这里不做任何预填 —— 预填哪个账户都是替用户猜摆位，猜错就是一笔反方向的账。 */
  const addBtn = $('#liab-add');
  if (addBtn) addBtn.addEventListener('click', () => openTxForm(null, { type: 'transfer' }));

  $$('#liab-list [data-liab-toggle]').forEach(el => el.addEventListener('click', async () => {
    const pid = el.dataset.liabToggle;
    if (expanded.has(pid)) {
      expanded.delete(pid);
      /* 明细框是卡片的**兄弟节点**（插在卡片后面），不是子节点 ——
         从列表容器按 data 属性找，别去卡片里 querySelector。 */
      const box = view.querySelector(`[data-liab-detail="${pid}"]`);
      if (box) box.remove();
      el.textContent = '展开';
      return;
    }
    expanded.add(pid);
    el.textContent = '收起';
    const box = document.createElement('div');
    box.dataset.liabDetail = pid;
    box.innerHTML = '<div class="muted small" style="padding:6px 2px">明细加载中…</div>';
    el.closest('.liab-item').after(box);
    try {
      const det = await API.liabilitiesDetail(pid);
      /* 展开期间对象可能被删 / 数据可能变动：一律重画当前态 */
      box.innerHTML = detailHTML(det);
      bindDetail(box);
    } catch (err) {
      box.innerHTML = `<div class="muted small" style="padding:6px 2px;color:var(--exp)">明细加载失败：${escapeHtml(err.message || String(err))}</div>`;
    }
  }));
}

/** 一张对象卡的行 HTML。
 * 布局用 .liab-row 网格（CSS 里定义）：桌面一行五段
 * （名字徽标 | 副信息 | 欠款数字 | 展开钮）；移动端由 @media 重排成
 * 两行 —— 上行名字 + 欠款，下行借入/已还摘要 + 展开钮。金额数字
 * white-space:nowrap 不被压窄，「展开」按钮 flex:none 不换行。 */
function liabRow(it) {
  const out = num(it.outstanding);
  const cleared = out === 0;
  return `
    <div class="liab-item">
      <div class="liab-row">
        <div class="liab-who">
          <strong class="liab-name">${escapeHtml(it.partyName || '—')}</strong>
          ${it.partyKind ? `<span class="badge">${escapeHtml(it.partyKind)}</span>` : ''}
          ${cleared ? '<span class="badge success">已还清</span>' : ''}
        </div>
        <div class="liab-amt">
          <div class="amt ${cleared ? '' : 'exp'}">${cleared ? '0' : fmtBase(out)}</div>
          ${cleared ? '' : '<div class="muted small">当前欠款</div>'}
        </div>
        <div class="liab-sub muted small">
          累计借入 ${fmtBase(num(it.borrowed))} · 已还 ${fmtBase(num(it.repaid))}
          · ${num(it.txCount)} 笔${it.lastDate ? ` · 最近 ${fmtDate(it.lastDate)}` : ''}
        </div>
        <button class="btn sm liab-toggle" data-liab-toggle="${it.partyId}">展开</button>
      </div>
    </div>`;
}

/** 展开后的逐笔明细。 */
function detailHTML(det) {
  const items = det.items || [];
  if (!items.length) {
    return `<div class="muted small" style="padding:6px 2px">该对象没有经过负债科目的往来转账。</div>`;
  }
  const rows = items.map(it => `
    <div class="liab-drow">
      <div class="liab-dmain">
        <div class="liab-dtitle">
          <strong style="font-size:13px">${it.direction === 'borrow' ? '借入' : '还款'}</strong>
          <span class="badge liab">${escapeHtml(transferTypeLabel(it.transferType))}</span>
        </div>
        <div class="muted small liab-dsub">
          ${fmtDate(it.date)} · ${escapeHtml(it.accountName || '—')} → ${escapeHtml(it.toAccountName || '—')}
          ${it.note ? ' · ' + escapeHtml(it.note) : ''}
        </div>
      </div>
      <div class="amt ${it.direction === 'borrow' ? 'exp' : 'inc'} liab-damt">
        ${it.direction === 'borrow' ? '+' : '−'}${fmtBase(num(it.amount))}
      </div>
      <button class="iconbtn liab-dedit" data-liab-edit="${it.id}" title="编辑这笔流水">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg>
      </button>
    </div>`).join('');
  return `<div style="padding:4px 10px 8px">${rows}</div>`;
}

/** 明细里的「编辑」按钮：打开流水表单，保存后整页刷新（汇总与卡片都要重算）。 */
function bindDetail(box) {
  box.querySelectorAll('[data-liab-edit]').forEach(btn => btn.addEventListener('click', () => {
    openTxForm(btn.dataset.liabEdit, {}, async () => {
      /* onSaved 回调在 reload() 之后执行（见 openTxForm）：重取列表载荷并重渲。
         重渲走 registry 的 requestRender —— 保持与其它页面同一套刷新路径。 */
      try {
        setLIABPAGE(await API.liabilities());
        const { requestRender } = await import('../core/render-hook.js');
        await requestRender();
      } catch (err) { handleError(err); }
    });
  }));
}
