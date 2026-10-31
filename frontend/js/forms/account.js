/* ============================================================
 * 模态表单：科目（「账户」与「分类」在这里是同一张表 —— 账上都是科目）。
 *
 * 第一问永远是**性质**：五个 tab（资产 / 负债 / 权益 / 收入 / 支出）就是五棵树的
 * 入口，选了哪棵树，表单剩下的部分跟着换：
 *   - 资产 / 负债 → **资金账户**：账户类型、分组、币种多选、按币种期初、账单周期；
 *   - 权益 / 收入 / 支出 → **分类科目**：只有名称 / 图标 / 排序 / 备注。
 * 性质的名字与顺序都来自后端 ``META.natures``，前端不自己维护第二份中文名 ——
 * 那种平行映射加一个要素就要改五处，迟早漏一处。
 *
 * 一个「真实世界账户」在界面上是一张卡，在账上却是 **N 条科目**：
 *   招商银行（母账户，不装钱）
 *      ├─ 招商银行 · 人民币（CNY，记流水）
 *      └─ 招商银行 · 美元   （USD，记流水）
 *
 * 之所以必须拆开：不同币种没法直接相加，中间必须过汇率 ——
 * **一个币种就是一条科目**，整户余额 = Σ(各币种余额 × 汇率)。
 *
 * 「父科目」不出现在这个表单里：**资产 / 负债账户的父永远是对应的根科目**
 * （钱包的层级是固定的两层），让用户再选一次等于让他回答后端已经知道答案的
 * 问题；分类科目同理挂在它那棵树的根下 —— 要往深一层挂时用 ``preset.parentId``
 * 指定，底部提示会显示落点。
 * ============================================================ */
import { API } from '../core/api.js';
import { escapeHtml, num } from '../core/dom.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { DB, META, accById, isWalletAcc } from '../core/store.js';
import { accountSubtree, optAccountTypesFor, optGroups } from '../ui/form-controls.js';

/** 挂着真金白银的两棵树（资金账户所在的树）。 */

const isFundingNature = n => n === 'asset' || n === 'liability';

/** 某棵树的根科目 id（由下发的数据说话，不硬编码五个根 id）。 */

const rootIdOf = nature => (accountSubtree(nature).find(r => !r.depth) || {}).id || '';

/** 性质的元数据（中文名 / 颜色 / 副标题），tab 的标签与 tooltip 都用它。 */

const natureMeta = v => (META.natures || []).find(n => n.v === v) || { v, lbl: v, clr: '', desc: '' };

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
    : [];

  /* 性质是这张表单的**第一问**：调用方（新建分类那条动线）可以指定，
     否则沿用被编辑对象自己的性质，再否则默认落地在资产树。 */
  const wanted = preset.nature || (target && target.nature) || 'asset';
  /* 调用方可以收口弹窗能选的性质（如账户页只放 资产/负债/权益，把收入/支出
     让给「设置·分类与标签」里的树形管理）。restrictTo 为空表示不限制。 */
  const allowedNatures = (preset.restrictTo && preset.restrictTo.length)
    ? (META.natures || []).filter(n => preset.restrictTo.includes(n.v)).map(n => n.v)
    : null;
  let curNature = (META.natures || []).some(n => n.v === wanted) ? wanted : 'asset';
  if (allowedNatures && !allowedNatures.includes(curNature)) curNature = allowedNatures[0] || 'asset';
  if (editingShell && !isFundingNature(curNature)) curNature = 'asset';

  /** 已经有币种子科目的户只能在资产 / 负债之间搬：整户塞进收支树，会让那些
   *  币种叶子变成「工资 · 美元」这种没有意义的科目（后端也解释不了它的性质）。 */
  const lockedNature = v => !!editingShell && !isFundingNature(v);

  /** 币种集合由谁说了算：新增（要开多币种户）与编辑钱包（差额同步）才有得改。
   *  编辑一个已存在的单币种科目时，币种是它历史流水的计价单位，不在这里换。 */
  const managesCurrencies = !a || !!editingShell;
  const selected = editingShell ? kids.map(k => k.currency)
    : managesCurrencies ? [DB.settings.baseCurrency || 'CNY']
      : [(a && a.currency) || DB.settings.baseCurrency || 'CNY'];
  const initVals = {};
  kids.forEach(k => { initVals[k.currency] = num(k.initialBalance); });

  const data = a ? { ...a } : {
    name: '', code: '', type: defaultTypeFor('asset'), groupId: DB.groups[0]?.id || '',
    icon: '', note: '', archived: false, cycleStartDay: 1, cycleEndDay: 31, sort: 0,
  };

  /* 真正要渲染的性质 tab：被 restrictTo 收口时只留那几个；单一性质时整行隐藏
     （例如设置页的「加子分类」弹窗，性质早已由上下文定死，再给一个 tab 纯属干扰）。 */
  const naturesToShow = allowedNatures
    ? (META.natures || []).filter(n => allowedNatures.includes(n.v))
    : (META.natures || []);

  openModal({
    title: a ? (isFundingNature(curNature) ? '编辑账户' : '编辑分类')
      : (isFundingNature(curNature) ? '新增账户' : '新增分类'),
    large: true,
    body: `
      ${naturesToShow.length > 1 ? `
      <div class="field" style="margin-bottom:12px">
        <label>科目性质 —— 决定这个科目挂在哪棵树上</label>
        <div class="pill-row" id="ac-natures">
          ${naturesToShow.map(n => {
            const meta = natureMeta(n.v);
            const locked = lockedNature(n.v);
            const tip = `${meta.lbl}：${meta.desc || ''}${locked ? '（该账户已有币种子科目，不能再改成分类）' : ''}`;
            const dot = `<span class="swatch" style="background:${meta.clr || 'transparent'}"></span>`;
            return `<span class="pill ${n.v === curNature ? 'active' : ''}" data-nature="${n.v}" title="${escapeHtml(tip)}"${locked ? ' style="opacity:.45;cursor:not-allowed"' : ''}>${dot}${escapeHtml(meta.lbl)}</span>`;
          }).join('')}
        </div>
      </div>` : ''}

      <div class="grid grid-2">
        <div class="field"><label id="ac-name-lbl">账户名称</label>
          <input class="input" id="ac-name" value="${escapeHtml(data.name)}"
            placeholder="例如：招商银行"></div>
        <div class="field" id="ac-code-wrap"><label>科目编码</label>
          <input class="input" id="ac-code" value="${escapeHtml(data.code || '')}"
            placeholder="如：1001（同一账本内唯一）" maxlength="32"></div>
        <div class="field" id="ac-type-wrap"><label>账户类型</label><select class="select" id="ac-type"></select></div>
        <div class="field" id="ac-grp-wrap"><label>所属分组</label>
          <select class="select" id="ac-grp"><option value="">— 未分组 —</option>${optGroups(data.groupId)}</select></div>
        <div class="field"><label>图标（emoji 或文字）</label><input class="input" id="ac-icon" value="${escapeHtml(data.icon || '')}" maxlength="2"></div>
        <div class="field"><label>同级排序</label><input class="input num" type="number" id="ac-sort" value="${data.sort || 0}"></div>
      </div>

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
        <label id="ac-init-lbl">期初余额（按币种）</label>
        <div id="ac-init-rows" class="grid grid-2"></div>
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
      const heading = modal.querySelector('.modal-h h3');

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

      /* 「账户类型」是**第三层**（储蓄卡 / 信用卡 …），只在资产 / 负债树上才有意义，
         而且必须跟着树走：负债树只给负债类，「资产 + 信用卡」这种自相矛盾的
         组合从源头就选不出来。 */
      const setTypeOptions = () => {
        const sel = $('#ac-type');
        const want = (META.accountTypes || []).some(
          t => t.v === data.type && !!t.liab === (curNature === 'liability'))
          ? data.type : defaultTypeFor(curNature);
        sel.innerHTML = optAccountTypesFor(curNature, want);
        if (!sel.value) sel.value = defaultTypeFor(curNature);
      };

      /* 换树 = 换表单：资金字段与分类字段互斥，标题、名称标签、期初措辞都跟着换。 */
      const isEnterprise = META && (META.ledgerKind === 'enterprise' || META.ledgerKind === 'team');
      const applyMode = () => {
        const funding = isFundingNature(curNature);
        const show = (sel, on) => { const el = $(sel); if (el) el.style.display = on ? '' : 'none'; };
        show('#ac-code-wrap', isEnterprise);
        show('#ac-type-wrap', funding);
        show('#ac-grp-wrap', funding);
        show('#ac-cur-wrap', funding && managesCurrencies);
        show('#ac-init-wrap', funding && managesCurrencies);
        show('#ac-cycle-wrap', funding);
        $('#ac-name-lbl').textContent = funding ? '账户名称' : '分类名称';
        $('#ac-name').placeholder = funding ? '例如：招商银行' : '例如：外卖';
        $('#ac-init-lbl').textContent = curNature === 'liability' ? '初始欠款（按币种）' : '期初余额（按币种）';
        if (heading) heading.textContent = (a ? '编辑' : '新增') + (funding ? '账户' : '分类');
      };

      const sync = () => {
        const name = $('#ac-name').value.trim() || '（未命名）';
        const meta = natureMeta(curNature);
        if (!isFundingNature(curNature)) {
          const moved = a && a.parentId && a.parentId !== rootIdOf(curNature);
          $('#ac-hint').innerHTML = `落点：<strong>${escapeHtml(meta.lbl)} › ${escapeHtml(name)}</strong>`
            + (moved ? '<br>编辑不改动它原来的层级（不会因为改个名字被提成一级）。' : '');
          return;
        }
        const t = (META.accountTypes || []).find(x => x.v === $('#ac-type').value);
        const kid = selected.map(c => `${escapeHtml(name)} · ${escapeHtml(currencyLabel(c))}`).join(' / ');
        $('#ac-hint').innerHTML = [
          `落点：<strong>${escapeHtml(meta.lbl)} › ${escapeHtml(name)}</strong>（${t && t.liab ? '负债' : '资产'}树 · ${escapeHtml(t ? t.lbl : '')}）`,
          a
            ? '母账户自身不装钱，改类型 / 换树会把整户连同它的币种科目一起搬过去。'
            : '底层会建成「母账户 + 每个币种一条科目」，界面上聚合成这一张卡。',
          managesCurrencies
            ? (kid ? `币种科目：${kid}` : '<span class="warn">还没选币种</span>')
            : `单币种科目：币种固定为 ${escapeHtml((a && a.currency) || '')}（要多币种账户请用「新增账户」）`,
        ].join('<br>');
      };

      if (managesCurrencies) {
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
      }

      /* 第一问：点 tab 换树。选中的那一颗既是「挂哪棵树」，也是保存时上报的 nature
         —— 不靠「类型反推性质」那条兜底路径（它只认识资金类科目）。 */
      const natsRow = $('#ac-natures');
      if (natsRow) natsRow.addEventListener('click', e => {
        const pill = e.target.closest('.pill');
        if (!pill) return;
        const v = pill.dataset.nature;
        if (v === curNature) return;
        if (lockedNature(v)) return toast('该账户已有币种子科目，不能再改成分类', 'error');
        curNature = v;
        modal.querySelectorAll('#ac-natures .pill').forEach(p => p.classList.toggle('active', p === pill));
        setTypeOptions();
        applyMode();
        sync();
      });

      $('#ac-name').addEventListener('input', sync);
      $('#ac-type').addEventListener('change', sync);
      setTypeOptions();
      applyMode();
      sync();

      $('#ac-save').addEventListener('click', async () => {
        const v = {
          name: $('#ac-name').value.trim(),
          code: ($('#ac-code') ? $('#ac-code').value.trim() : '') || (a && a.code) || '',
          icon: $('#ac-icon').value.trim(),
          note: $('#ac-note').value,
          archived: $('#ac-arch').checked,
          sort: num($('#ac-sort').value) || 0,
        };
        if (!v.name) return toast('请填写名称', 'error');

        if (!isFundingNature(curNature)) {
          Object.assign(v, {
            nature: curNature,
            // 编辑老分类时守住它原来的位置：没有这一步，改一次名字就会把
            // 「餐饮 › 午餐」这种二级分类悄悄提成一级。
            parentId: (a && a.parentId) || preset.parentId || rootIdOf(curNature) || null,
            type: 'none',
          });
        } else {
          if (managesCurrencies) {
            if (!selected.length) return toast('至少选一个币种', 'error');
            const initials = {};
            selected.forEach(code => {
              const el = modal.querySelector(`[data-init="${code}"]`);
              initials[code] = num(el && el.value);
            });
            Object.assign(v, { currencies: selected, initialBalances: initials });
          }
          Object.assign(v, {
            // 性质由 tab 说了算：后端据此把父指针落到那棵树的根科目上
            nature: curNature,
            type: $('#ac-type').value,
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
