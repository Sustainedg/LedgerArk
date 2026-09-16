/* ============================================================
 * 模态表单：账户 / 钱包（多币种账户）。
 *
 * 一个「真实世界账户」在界面上是一张卡，在账上却是 **N 条科目**：
 *   招商银行（母账户，不装钱）
 *      ├─ 招商银行 · 人民币（CNY，记流水）
 *      └─ 招商银行 · 美元   （USD，记流水）
 *
 * 之所以必须拆开：不同币种没法直接相加，中间必须过汇率 ——
 * **一个币种就是一条科目**，整户余额 = Σ(各币种余额 × 汇率)。
 *
 * 表单因此有两副面孔：
 *   - **账户模式**（默认）：名称写「招商银行」= 母账户名，币种可多选、可就地
 *     新建，每个选中的币种一行期初。后端一次建成「母 + N 子」。
 *   - **分类模式**（``preset.nature`` 指向收支树）：仍然是一张表、一棵树，
 *     但没有币种与资金字段。
 *
 * 「父科目」不出现在这个表单里：**资产 / 负债账户的父永远是对应的根科目**
 * （钱包的层级是固定的两层），让用户再选一次等于让他回答后端已经知道答案的
 * 问题；分类要走深一层时用 ``preset.parentId`` 指定，底部提示会显示落点。
 * ============================================================ */
import { API } from '../core/api.js';
import { escapeHtml, num } from '../core/dom.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { DB, META, accById, isWalletAcc } from '../core/store.js';
import {
    accountSubtree,
    optAccountTypes,
    optGroups,
  } from '../ui/form-controls.js';

/** 挂着真金白银的两棵树（资金账户所在的树）。 */

const isFundingNature = n => n === 'asset' || n === 'liability';

/** 某棵树的根科目 id（由下发的数据说话，不硬编码五个根 id）。 */

const rootIdOf = nature => (accountSubtree(nature).find(r => !r.depth) || {}).id || '';

/** 业务子类型反过来决定它属于哪棵树：信用卡 ⇒ 负债。 */

function defaultTypeFor(nature) {
  const types = META.accountTypes || [];
  const wantLiab = nature === 'liability';
  return (types.find(t => !!t.liab === wantLiab) || types[0] || {}).v || 'debit';
}

/** **可以给账户用的币种**：只有现金类。

 *  🚨 标的（股票 / 基金）同样住在 ``currencies`` 表里 —— 它们的「价格」是行情、
 *  不是汇率，被建成资金科目只会出现一个余额单位不明的账户。判据是 ``kind``，
 *  别用「代码长度 / 认得这个名字」这类猜法。
 *  */
const walletCurrencies = () =>
  DB.currencies.filter(c => (c.kind || 'currency') === 'currency');

/** 币种代码 → 中文名（子账户名与 chips 标签都用它）。 */

const currencyLabel = code => {
  const c = DB.currencies.find(x => x.code === code);
  return c ? (c.name || code) : code;
};

export function openAccountForm(id, preset = {}) {
  /* 编辑一个币种科目时，真正该打开的是它那个母账户 —— 用户点的是「招行」这张卡，
     弹窗里要能改名字、加币种、改类型；只拿出来「人民币」这条腿没法回答这些。 */
  const target = id ? accById(id) : null;
  const shell = target ? (isWalletAcc(target) ? target : accById(target.parentId)) : null;
  const editingShell = shell && isWalletAcc(shell) ? shell : null;
  const a = editingShell || (target && !isWalletAcc(target) ? target : null);

  const kids = editingShell
    ? DB.accounts.filter(x => x.parentId === editingShell.id)
    : (a ? [] : []);
  /* 分类模式：性质已经在收入 / 支出两棵树上（由调用方指定或编辑对象决定）。
     其余一律是「新增一个（可能多币种的）资金账户」。 */
  const initialNature = preset.nature
    || (target && target.nature)
    || 'asset';
  const isCategory = !isFundingNature(initialNature);
  const nature = isCategory ? initialNature : 'asset';

  const curCodes = editingShell
    ? kids.map(k => k.currency)
    : [DB.settings.baseCurrency || 'CNY'];
  const selected = curCodes.slice();
  const initVals = {};
  kids.forEach(k => { initVals[k.currency] = num(k.initialBalance); });

  const data = a ? { ...a } : {
    name: '', type: defaultTypeFor('asset'), groupId: DB.groups[0]?.id || '',
    icon: '', note: '', archived: false, cycleStartDay: 1, cycleEndDay: 31, sort: 0,
  };

  const catNatures = (META.natures || []).filter(n => ['income', 'expense'].includes(n.v));

  openModal({
    title: a ? (isCategory ? '编辑分类' : '编辑账户') : (isCategory ? '新增分类' : '新增账户'),
    large: true,
    body: `
      ${isCategory ? `
      <div class="field" style="margin-bottom:12px">
        <label>科目性质</label>
        <div class="pill-row" id="ac-natures">
          ${catNatures.map(n => `<span class="pill ${n.v === nature ? 'active' : ''}" data-nature="${n.v}">${n.lbl}</span>`).join('')}
        </div>
      </div>` : ''}

      <div class="grid grid-2">
        <div class="field"><label>${isCategory ? '分类名称' : '账户名称'}</label>
          <input class="input" id="ac-name" value="${escapeHtml(data.name)}"
            placeholder="${isCategory ? '例如：外卖' : '例如：招商银行'}"></div>
        ${isCategory ? `
        <div class="field"><label>图标（emoji 或文字）</label><input class="input" id="ac-icon" value="${escapeHtml(data.icon || '')}" maxlength="2"></div>
        <div class="field"><label>同级排序</label><input class="input num" type="number" id="ac-sort" value="${data.sort || 0}"></div>
        ` : `
        <div class="field" id="ac-type-wrap"><label>账户类型</label><select class="select" id="ac-type">${optAccountTypes(data.type)}</select></div>
        <div class="field" id="ac-grp-wrap"><label>所属分组</label>
          <select class="select" id="ac-grp"><option value="">— 未分组 —</option>${optGroups(data.groupId)}</select></div>
        `}
      </div>

      ${isCategory ? `
        <div class="field"><label>备注</label><input class="input" id="ac-note" value="${escapeHtml(data.note || '')}"></div>
      ` : `
        <div class="field" id="ac-cur-wrap" style="margin-top:12px">
          <label>币种（可多选 —— 一个币种就是一条科目，底层分立、界面聚合）</label>
          <div class="row" style="gap:6px;flex-wrap:wrap" id="ac-cur-chips"></div>
          <div class="row" style="gap:6px;margin-top:6px;flex-wrap:wrap;align-items:center">
            <button type="button" class="btn sm" id="ac-cur-toggle">+ 新建币种</button>
            <span class="muted small">没有想要的币种时在这里直接建，不用先去汇率设置页</span>
          </div>
          <div id="ac-cur-new" style="display:none;margin-top:8px;padding:10px 12px;border:1px solid var(--line);border-radius:8px">
            <div class="grid grid-2">
              <div class="field"><label>代码</label><input class="input" id="nc-code" placeholder="USD" maxlength="24"></div>
              <div class="field"><label>名称</label><input class="input" id="nc-name" placeholder="美元"></div>
              <div class="field"><label>符号</label><input class="input" id="nc-symbol" placeholder="$" maxlength="8"></div>
              <div class="field"><label>汇率（1 单位 → ${DB.settings.baseCurrency}）</label>
                <input class="input num" type="number" step="0.0001" id="nc-rate" value="1"></div>
            </div>
            <button type="button" class="btn sm primary" id="nc-save">添加并选中</button>
          </div>
        </div>

        <div class="field" id="ac-init-wrap" style="margin-top:12px">
          <label id="ac-init-lbl">期初余额 / 初始欠款（按币种）</label>
          <div id="ac-init-rows" class="grid grid-2"></div>
        </div>

        <div class="grid grid-2" style="margin-top:12px">
          <div class="field"><label>图标（emoji 或文字）</label><input class="input" id="ac-icon" value="${escapeHtml(data.icon || '')}" maxlength="2"></div>
          <div class="field"><label>同级排序</label><input class="input num" type="number" id="ac-sort" value="${data.sort || 0}"></div>
        </div>

        <div class="field" id="ac-cycle-wrap" style="margin-top:12px">
          <label>账单周期</label>
          <div class="row" style="gap:8px;flex-wrap:wrap;align-items:center">
            <span class="muted small">从每月</span>
            <input class="input num" type="number" min="1" max="28" id="ac-cycle-s" value="${data.cycleStartDay ?? 1}" style="width:80px">
            <span class="muted small">日到</span>
            <input class="input num" type="number" min="1" max="31" id="ac-cycle-e" value="${data.cycleEndDay ?? 31}" style="width:80px">
            <span class="muted small">日（含）。结束日 &lt; 开始日 表示跨月（如信用卡 5 号 → 次月 4 号）</span>
          </div>
        </div>

        <div class="field" style="margin-top:12px"><label>备注</label><input class="input" id="ac-note" value="${escapeHtml(data.note || '')}"></div>
      `}

      <div class="field"><label class="row" style="gap:6px;cursor:pointer"><span class="switch"><input type="checkbox" id="ac-arch" ${data.archived ? 'checked' : ''}><span></span></span> 归档（不计入总览，但仍保留历史）</label></div>
      <div id="ac-hint" class="muted small" style="margin-top:10px;line-height:1.7;background:var(--panel-2);border-radius:8px;padding:10px 12px"></div>
    `,
    footer: `
      <span style="flex:1"></span>
      <button class="btn" data-close>取消</button>
      <button class="btn primary" id="ac-save">保存</button>
    `,
    onMount(modal) {
      const $ = sel => modal.querySelector(sel);
      let curNature = nature;

      const renderChips = () => {
        $('#ac-cur-chips').innerHTML = walletCurrencies().map(c => `
          <span class="pill ${selected.includes(c.code) ? 'active' : ''}" data-code="${c.code}"
            title="${escapeHtml(c.name || c.code)}">${escapeHtml(c.symbol || '')} ${c.code} · ${escapeHtml(c.name || c.code)}</span>`).join('');
      };
      const renderInitials = () => {
        $('#ac-init-rows').innerHTML = selected.map(code => `
          <div class="field"><label>${escapeHtml(code)} ${escapeHtml(currencyLabel(code))}</label>
            <input class="input num" type="number" step="0.01" data-init="${code}" value="${num(initVals[code])}"></div>`).join('')
          || '<div class="muted small">至少选一个币种</div>';
      };
      const sync = () => {
        const name = $('#ac-name').value.trim() || '（未命名）';
        const where = META.natures && META.natures.find(n => n.v === curNature);
        if (isCategory) {
          $('#ac-hint').innerHTML = `落点：<strong>${escapeHtml(where ? where.lbl : curNature)} › ${escapeHtml(name)}</strong>`;
          return;
        }
        const kid = selected.map(c => `${escapeHtml(name)} · ${escapeHtml(currencyLabel(c))}`).join(' / ');
        const t = (META.accountTypes || []).find(x => x.v === $('#ac-type').value);
        $('#ac-hint').innerHTML = [
          `账户：<strong>${escapeHtml(name)}</strong>（${t && t.liab ? '负债' : '资产'}树 · ${escapeHtml(t ? t.lbl : '')}）`,
          a
            ? '母账户自身不装钱，改类型会把整户连同它的币种科目一起换到对应的树上。'
            : '底层会建成「母账户 + 每个币种一条科目」，界面上聚合成这一张卡。',
          kid ? `币种科目：${kid}` : '<span class="warn">还没选币种</span>',
        ].join('<br>');
      };

      if (!isCategory) {
        renderChips();
        renderInitials();
        $('#ac-cur-chips').addEventListener('click', e => {
          const pill = e.target.closest('.pill');
          if (!pill) return;
          const code = pill.dataset.code;
          const at = selected.indexOf(code);
          if (at >= 0) {
            if (selected.length === 1) return toast('至少保留一个币种', 'error');
            selected.splice(at, 1);
          } else {
            selected.push(code);
          }
          renderChips();
          renderInitials();
          sync();
        });
        $('#ac-cur-toggle').addEventListener('click', () => {
          const box = $('#ac-cur-new');
          box.style.display = box.style.display === 'none' ? '' : 'none';
        });
        $('#nc-save').addEventListener('click', async () => {
          const code = $('#nc-code').value.trim().toUpperCase();
          if (!code) return toast('请填写币种代码', 'error');
          try {
            await API.createCurrency({
              code,
              name: $('#nc-name').value.trim() || code,
              symbol: $('#nc-symbol').value.trim() || code,
              rate: num($('#nc-rate').value) || 1,
            });
            await reload();                       // 刷新快照，新增币种才进得来下拉
            if (!selected.includes(code)) selected.push(code);
            renderChips();
            renderInitials();
            $('#ac-cur-new').style.display = 'none';
            toast(`已添加币种 ${code}`, 'success');
            sync();
          } catch (err) { handleError(err); }
        });
        $('#ac-name').addEventListener('input', sync);
        $('#ac-type').addEventListener('change', sync);
      } else {
        $('#ac-name').addEventListener('input', sync);
        $('#ac-natures').addEventListener('click', e => {
          const pill = e.target.closest('.pill');
          if (!pill) return;
          curNature = pill.dataset.nature;
          modal.querySelectorAll('#ac-natures .pill').forEach(p => p.classList.toggle('active', p === pill));
          sync();
        });
      }
      sync();

      $('#ac-save').addEventListener('click', async () => {
        const v = {
          name: $('#ac-name').value.trim(),
          icon: $('#ac-icon').value.trim(),
          note: $('#ac-note').value,
          archived: $('#ac-arch').checked,
          sort: num($('#ac-sort').value) || 0,
        };
        if (!v.name) return toast('请填写名称', 'error');

        if (isCategory) {
          Object.assign(v, {
            nature: curNature,
            // 编辑老分类时守住它原来的位置：没有这一步，改一次名字就会把
            // 「餐饮 › 午餐」这种二级分类悄悄提成一级。
            parentId: (a && a.parentId) || preset.parentId || rootIdOf(curNature) || null,
            type: 'none',
          });
        } else {
          if (!selected.length) return toast('至少选一个币种', 'error');
          const initials = {};
          selected.forEach(code => {
            const el = modal.querySelector(`[data-init="${code}"]`);
            initials[code] = num(el && el.value);
          });
          Object.assign(v, {
            type: $('#ac-type').value,
            currencies: selected,
            initialBalances: initials,
            groupId: $('#ac-grp').value || null,
            cycleStartDay: Math.min(28, Math.max(1, num($('#ac-cycle-s').value) || 1)),
            cycleEndDay: Math.min(31, Math.max(1, num($('#ac-cycle-e').value) || 31)),
          });
        }

        try {
          if (a) await API.updateAccount(a.id, v);
          else await API.createAccount(v);
          closeModal();
          await reload();
          toast(a ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}
