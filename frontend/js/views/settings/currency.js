/* ============================================================
 * 设置 · 币种与汇率
 * ============================================================ */
import { API } from '../../core/api.js';
import { $, $$, escapeHtml, num } from '../../core/dom.js';
import { handleError, toast } from '../../core/notify.js';
import { reload } from '../../core/session.js';
import { DB, META } from '../../core/store.js';
import { instrumentKindLabel, kindBadge, optFiatCurrencies } from '../../ui/form-controls.js';

export function mountSetCurrency(body) {
  const methods = (META && META.costMethods) || [];
  const costMethod = DB.settings.costMethod || (META && META.defaultCostMethod) || 'wavg';
  body.innerHTML = `
    <div class="card" style="margin-bottom:14px">
      <div class="card-h"><h3>基准币种</h3></div>
      <div class="field">
        <label>所有净资产与图表都将按该币种折算显示</label>
        <select class="select" id="set-base">${optFiatCurrencies(DB.settings.baseCurrency)}</select>
      </div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div class="card-h"><h3>持仓成本结转</h3></div>
      <div class="field">
        <label>卖出时按哪种成本价结转 —— 决定已实现损益，也决定试算平衡表里证券科目的成本口径</label>
        <select class="select" id="set-cost-method">
          ${methods.map(m => `<option value="${m.v}" ${m.v === costMethod ? 'selected' : ''}>${m.lbl}</option>`).join('')}
        </select>
      </div>
      <div class="muted small" style="margin-top:8px" id="set-cost-desc">
        ${escapeHtml((methods.find(m => m.v === costMethod) || {}).desc || '')}
      </div>
      <div class="muted small" style="margin-top:6px">改动会重建全部会计分录，历史卖出的结转成本随之重算。</div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div class="card-h"><h3>标的类型</h3><button class="btn sm" data-act="add-kind">+ 添加类型</button></div>
      <div class="muted small" style="margin-bottom:8px">「记一笔」买入 / 卖出时的类型下拉，以及新增标的时的可选类型，都来自这份目录。改名称或排序不会影响历史流水（流水里存的是类型代码）。<b>单位</b>只用在措辞上：凭证摘要写「买入 1000 股 贵州茅台」、分录副行写「1000 股 · 均价 1500」，留空就不提单位。</div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>代码</th><th>名称</th><th>单位</th><th>排序</th><th>使用中标的</th><th></th></tr></thead>
        <tbody>${(DB.instrumentKinds || []).slice().sort((a, b) => (a.sort - b.sort) || String(a.code).localeCompare(String(b.code))).map(k => {
      const used = (DB.currencies || []).filter(c => c.kind === k.code).length;
      return `<tr>
          <td><strong>${escapeHtml(k.code)}</strong></td>
          <td>${escapeHtml(k.name)}</td>
          <td>${k.unit ? escapeHtml(k.unit) : '<span class="muted">—</span>'}</td>
          <td>${k.sort}</td>
          <td>${used || '—'}</td>
          <td><button class="iconbtn" data-act="edit-kind" data-code="${k.code}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button> <button class="iconbtn" data-act="del-kind" data-code="${k.code}" ${used ? 'disabled title="还有标的在用这个类型，先改掉那些标的的类型"' : 'title="删除"'}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button></td>
        </tr>`;
    }).join('')}</tbody>
      </table></div>
    </div>

    <div class="card">
      <div class="card-h"><h3>标的与汇率管理</h3><button class="btn sm" data-act="add-instrument">+ 添加标的</button></div>
      <div class="muted small" style="margin-bottom:8px">货币标的的汇率相对基准币种；证券标的的「汇率」即单价（1 份 = N 元）。</div>
      <div class="table-wrap"><table class="table" id="cur-table">
        <thead><tr><th>代码</th><th>名称</th><th>符号</th><th>类型</th><th>汇率/单价 (→${DB.settings.baseCurrency})</th><th></th></tr></thead>
        <tbody>${DB.currencies.map(c => `<tr>
          <td><strong>${c.code}</strong></td>
          <td>${escapeHtml(c.name)}</td>
          <td>${c.symbol}</td>
          <td><span class="badge ${kindBadge(c.kind)}">${escapeHtml(instrumentKindLabel(c.kind))}</span></td>
          <td><input class="input num" type="number" step="0.0001" data-cur-rate="${c.code}" value="${c.rate}" ${c.code === DB.settings.baseCurrency ? 'disabled' : ''}></td>
          <td>${c.code === DB.settings.baseCurrency
      ? '<span class="badge accent">基准</span>'
      : `<button class="iconbtn" data-act="del-cur" data-code="${c.code}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>`}</td>
        </tr>`).join('')}</tbody>
      </table></div>
    </div>
  `;

  $('#set-base').addEventListener('change', async e => {
    try {
      await API.updateSettings({ baseCurrency: e.target.value });
      toast('基准币种已更新', 'success');
      await reload();
    } catch (err) { handleError(err); }
  });

  $('#set-cost-method').addEventListener('change', async e => {
    try {
      await API.updateSettings({ costMethod: e.target.value });
      const desc = $('#set-cost-desc');
      if (desc) desc.textContent = (methods.find(m => m.v === e.target.value) || {}).desc || '';
      toast('成本结转方法已更新，分录已重建', 'success');
      await reload();
    } catch (err) { handleError(err); }
  });

  $$('#cur-table [data-cur-rate]').forEach(inp => {
    inp.addEventListener('change', async e => {
      try { await API.updateCurrency(e.target.dataset.curRate, { rate: num(e.target.value) || 1 }); await reload(); }
      catch (err) { handleError(err); }
    });
  });
}

/* ------------------------------------------------------------
 * 标签：分类与标签（标签 / 交易对象；账户分组 2026-10-14 搬去账户页）
 * ------------------------------------------------------------ */
