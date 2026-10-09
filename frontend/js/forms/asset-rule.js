/* ============================================================
 * 资产「流水关联规则」的两个弹窗：
 *   · `openAssetRules(itemId, { onApplied })` —— 规则列表（启停 / 编辑 / 删除 / 立即应用）
 *   · `openAssetRuleForm(itemId, rule, onSaved)` —— 单条规则的表单
 *
 * 规则是什么：条件命中的流水会被**自动关联**到这件资产（见后端
 * `modules/assets/services/rules.py`）。为什么需要它 —— 「哪几笔流水是这件资产
 * 来的」只有用户知道，所以第一条路一定是手动勾选；但同一件资产的流水往往同质
 * （车险那几笔都带「保险」标签、都是「交通」分类），手动勾过三次之后就没耐心了，
 * 资产页的流水列表于是永远缺着最近那几笔。规则把「我已勾过的那一类」写成条件。
 *
 * 🚨 2026-10-09 重做的**条件行模型**（原来是「标签 + 分类 + 关键词」三个固定框、
 *    硬编码 AND，用户连「不等于」都写不出来）：
 *
 *        主体（标签 / 标题 / 分类 / 交易对象）
 *      · 操作符（包含 / 等于 / 不等于 / 不包含）
 *      · 值（一个）
 *        行与行之间：同时满足（AND） / 满足一条（OR）
 *
 *    三条必须写进界面的语义（不写清用户就会以为功能坏了）：
 *      ① **一行只有一个值** —— 要「同时含 A 和 B」就写两行。行内多值会让
 *         「同时满足 / 满足一条」失去意义（分不清行里的「A 或 B」要不要跟别的
 *         条件一起 AND）。
 *      ② 「标题」= **列表里那行加粗的字**：有交易对象就用交易对象名，没有就用
 *         分类名。它**不含备注** —— 想按备注挑，现在没有对应的主体（旧版那个
 *         「关键词」才模糊匹配备注，见下面的 legacy 提示）。
 *      ③ 规则**只增不减** —— 手动解除过的流水不会再被自动加回来。
 *
 * ⚠️ 这里**不 import `views/`**：本模块被 `views/asset-detail.js` 用到，反过来再
 *    import 它就成一个环（README 的依赖方向：forms → ui → core）。需要「改完之后
 *    刷新资产页」时，由调用方（`actions/assets.js`）把回调传进来。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml } from '../core/dom.js';
import { openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { DB, META, tagById } from '../core/store.js';
import { catOptHTML } from '../ui/form-controls.js';

/** 主体 → 中文名。`title` 那句括号是**必须**的：不写清用户会以为它是备注。
 *  ⚠️ 只能这么长：下拉是定宽的，写全「交易对象名 / 分类名」会当场截断成
 *     「标题（交易对象名 / 分」—— 完整的口径写在值输入框的占位符里。 */
const FIELD_LBL = {
  tag: '标签',
  title: '标题（对象名 / 分类）',
  category: '分类',
  party: '交易对象',
};
/** 主体在**摘要**里的短名（下拉里要写全，一行摘要写不下）。 */
const FIELD_SHORT = { tag: '标签', title: '标题', category: '分类', party: '交易对象' };
const OP_LBL = { contains: '包含', eq: '等于', ne: '不等于', not_contains: '不包含' };
/** 下拉里的短标签（「不等于」占了三个字，加上主体名会换行）。 */
const OP_SHORT = { contains: '包含', eq: '等于', ne: '≠ 不等于', not_contains: '不含' };
const FIELDS = ['tag', 'title', 'category', 'party'];
const OPS = ['contains', 'eq', 'ne', 'not_contains'];

/** 值的显示名：标签 / 分类要翻成人看得懂的字，其余原样。 */
function valueLabel(c) {
  if (c.field === 'tag') {
    const tg = tagById(c.value);
    return tg ? tg.name : '（已删除的标签）';
  }
  if (c.field === 'category' && !isTextCategory(c)) {
    const all = [...(META.categories.expense || []), ...(META.categories.income || [])];
    const hit = all.find(x => x.v === c.value);
    return hit ? hit.lbl : c.value;
  }
  return c.value;
}

/** 分类这一栏是「选一个」（等于 / 不等于，值是科目 id）还是「打一段字」（包含，按名字）。 */
function isTextCategory(c) {
  return c.field === 'category' && (c.op === 'contains' || c.op === 'not_contains');
}

/** 规则的条件摘要（列表里一眼看懂「这条规则在挑什么」）。 */
function conditionSummary(rule) {
  const conds = rule.conditions || [];
  if (!conds.length) return '未设置条件';
  const join = rule.logic === 'any' ? ' 或 ' : ' 且 ';
  return conds
    .map(c => `${FIELD_SHORT[c.field] || c.field} ${OP_LBL[c.op] || c.op} ${valueLabel(c)}`)
    .join(join);
}

/* ------------------------------------------------------------
 * 值控件：**按主体 + 操作符**决定形态
 * ------------------------------------------------------------
 * 同一个「分类」主体，选「等于」时给下拉（值是科目 id），选「包含」时给文本框
 * （按分类名匹配）—— 这是这次设计里唯一需要解释一句的地方：**值域跟着操作符走**，
 * 所以换操作符会重画值控件。换主体/操作符时值一律清掉（两种控件的值不通用，
 * 留着会是一个看着有值、实际匹配不上的坑），只有「文本 → 文本」保留。
 */
function valueControlHTML(c, { withList = true } = {}) {
  const v = escapeHtml(c.value || '');
  if (c.field === 'tag') {
    const tags = DB.tags || [];
    if (!tags.length) {
      return `<span class="muted small rc-tip">还没有标签，可去「设置 → 标签」先建一个</span>`;
    }
    const exists = tags.some(t => t.id === c.value);
    return `<select class="select rc-v" data-v>
      <option value="">选择标签…</option>
      ${tags.map(t => `<option value="${escapeHtml(t.id)}"${c.value === t.id ? ' selected' : ''}>${escapeHtml(t.name)}</option>`).join('')}
      ${c.value && !exists ? `<option value="${v}" selected>（已删除的标签）</option>` : ''}
    </select>`;
  }
  if (c.field === 'category' && !isTextCategory(c)) {
    return `<select class="select rc-v" data-v>
      <option value="">选择分类…</option>
      ${(META.categories.expense || []).map(x => catOptHTML(x, '', c.value)).join('')}
      ${(META.categories.income || []).map(x => catOptHTML(x, '（收入）', c.value)).join('')}
    </select>`;
  }
  if (c.field === 'category') {
    return `<input class="input rc-v" data-v maxlength="60" placeholder="分类名包含…" value="${v}">`;
  }
  if (c.field === 'party') {
    /* 交易对象是**自由填 + 联想**（和历史值一致性优先）：datalist 只做候选，
       库里没有的名字也允许 —— 匹配走名字，不需要先建档。 */
    const items = (DB.parties || []).map(p => p.name).filter(Boolean);
    return `<input class="input rc-v" data-v maxlength="60" placeholder="交易对象名…" value="${v}"
      ${items.length ? 'list="rc-parties"' : ''}>${withList && items.length ? `<datalist id="rc-parties">
        ${items.slice(0, 200).map(n => `<option value="${escapeHtml(n)}"></option>`).join('')}
      </datalist>` : ''}`;
  }
  return `<input class="input rc-v" data-v maxlength="60" placeholder="标题包含…（交易对象名，没有则分类名）" value="${v}">`;
}

/** 一行条件。 */
function rowHTML(c, i) {
  return `<div class="rc-row" data-i="${i}">
    <select class="select rc-f" data-f>
      ${FIELDS.map(f => `<option value="${f}"${c.field === f ? ' selected' : ''}>${FIELD_LBL[f]}</option>`).join('')}
    </select>
    <select class="select rc-op" data-op>
      ${OPS.map(o => `<option value="${o}"${c.op === o ? ' selected' : ''}>${OP_SHORT[o]}</option>`).join('')}
    </select>
    <span class="rc-val" data-val>${valueControlHTML(c)}</span>
    <button type="button" class="rc-x" data-del title="删掉这条条件">✕</button>
  </div>`;
}

/**
 * 打开规则列表。
 * @param {string} itemId
 * @param {object} [o]
 * @param {() => Promise<void>|void} [o.onApplied] 规则改动 / 应用之后刷新资产页
 */
export async function openAssetRules(itemId, { onApplied } = {}) {
  if (!itemId) return;
  let rules = [];
  try {
    rules = (await API.assetLinkRules(itemId)) || [];
  } catch (err) { handleError(err); return; }

  /** 重画列表内部（容器与委托监听都不换）。 */
  const paint = () => {
    const box = $('#ar-list');
    if (!box) return;
    box.innerHTML = rules.length
      ? rules.map(r => `
          <div class="ar-row${r.enabled ? '' : ' off'}" data-id="${r.id}">
            <label class="chk" title="停用后不再参与应用">
              <input type="checkbox" data-ar-toggle${r.enabled ? ' checked' : ''}>
            </label>
            <div class="ar-main">
              <div class="ar-cond">
                ${(r.conditions || []).length > 1 ? `<span class="ar-logic">${r.logic === 'any' ? '满足一条' : '同时满足'}</span>` : ''}
                ${escapeHtml(conditionSummary(r))}
              </div>
              <div class="muted small">命中即自动关联${r.enabled ? '' : ' · 已停用'}${r.legacy ? ' · 旧版规则，编辑保存后按新条件匹配' : ''}</div>
            </div>
            <div class="row" style="gap:4px">
              <button class="btn sm" data-ar-edit>编辑</button>
              <button class="btn sm danger" data-ar-del>删除</button>
            </div>
          </div>`).join('')
      : `<div class="empty" style="border:0;background:transparent">
           还没有规则。加一条之后，符合条件的流水会自动关联到这件资产。</div>`;
  };

  openModal({
    title: '流水关联规则',
    large: true,
    body: `
      <div class="muted small" style="margin-bottom:12px;line-height:1.9">
        命中的流水会<b>自动关联</b>到这件资产，省掉每次手动勾选。<br>
        · 一条规则可以写<b>多条条件</b>，行与行之间选「同时满足」或「满足一条」；<br>
        · 规则<b>只增不减</b>：你手动解除过的流水不会再被自动加回来。
      </div>
      <div id="ar-list"></div>`,
    footer: `<button class="btn" id="ar-apply">立即应用</button>
      <span style="flex:1"></span>
      <button class="btn" data-close>关闭</button>
      <button class="btn primary" id="ar-new">+ 新增规则</button>`,
    onMount(modal) {
      paint();

      /**
       * 规则变了之后的统一收尾：（可选）应用一次 → **重开规则列表** → 刷新资产页。
       *
       * 🚨 「重开列表」这一步不能省，也不能改成「就地重画列表」：表单弹窗打开时
       *    `openModal` 已经把 `#modal-root` 换成表单了，`#ar-list` 早就不在文档里 ——
       *    就地重画等于什么都没画，用户会看到那个表单杵在原地（实测如此）。
       *    重开不是「关掉再开」（不会重放遮罩动画），只是再 `openModal` 一次换内容。
       */
      const refreshAndReopen = async (alsoApply = true) => {
        if (alsoApply) {
          /* 规则刚改完就应用一次：用户是冲着「以后自动补」来的，
             「改完还得再点一次立即应用」是最容易被忘掉的一步。 */
          try {
            const r = await API.applyAssetLinkRules(itemId);
            if (r.added) toast(`已自动关联 ${r.added} 笔流水`, 'success');
          } catch (err) { handleError(err); }
        }
        await openAssetRules(itemId, { onApplied });
        if (onApplied) { try { await onApplied(); } catch (e) { /* 不阻断 */ } }
      };

      $('#ar-new', modal).addEventListener('click', () => openAssetRuleForm(itemId, null, refreshAndReopen));
      $('#ar-apply', modal).addEventListener('click', async () => {
        try {
          const r = await API.applyAssetLinkRules(itemId);
          if (!r.added) toast('没有新的可关联流水（已关联的不会重复加）', 'info');
          else toast(`自动关联了 ${r.added} 笔流水${r.truncated ? '（已达单次上限，可再点一次继续）' : ''}`, 'success');
          if (onApplied) { try { await onApplied(); } catch (e) { /* 不阻断 */ } }
        } catch (err) { handleError(err); }
      });

      /* 列表交互走**事件委托**：`paint()` 换掉的是 `#ar-list` 的内部，
         监听挂在容器上，所以怎么重画都不会失灵。 */
      const list = $('#ar-list', modal);
      list.addEventListener('click', async e => {
        const row = e.target.closest('.ar-row');
        if (!row) return;
        const rule = rules.find(r => r.id === row.dataset.id);
        if (!rule) return;
        if (e.target.closest('[data-ar-edit]')) {
          return openAssetRuleForm(itemId, rule, refreshAndReopen);
        }
        if (e.target.closest('[data-ar-del]')) {
          if (!confirm('删除这条规则？\n\n已经自动关联上的流水**不会**被解除 —— 规则只管「以后自动补哪些」。')) return;
          try {
            await API.deleteAssetLinkRule(itemId, rule.id);
            await refreshAndReopen(false);
          } catch (err) { handleError(err); }
        }
      });
      list.addEventListener('change', async e => {
        const box = e.target.closest('[data-ar-toggle]');
        if (!box) return;
        const row = box.closest('.ar-row');
        try {
          await API.updateAssetLinkRule(itemId, row.dataset.id, { enabled: box.checked });
          /* 只在**启用**时应用：停用一条规则不该顺手跑一轮扫描
             （用户此刻的意图是「别再自动加了」）。 */
          await refreshAndReopen(box.checked);
        } catch (err) { handleError(err); paint(); }
      });
    },
  });
}

/**
 * 单条规则的表单（条件行编辑器）。`rule` 为 null 时是新增。
 * @param {string} itemId
 * @param {object|null} rule
 * @param {(alsoApply?: boolean) => Promise<void>} [onSaved] 保存成功后回调（列表弹窗把它当刷新用）
 */
export function openAssetRuleForm(itemId, rule = null, onSaved = null) {
  /* 行的本地状态。**只有一个真相**（这个数组），DOM 从它画出来、又写回它 ——
     不要在 DOM 与数组之间来回同步（换操作符要重画值控件，两边各存一份必错）。 */
  const rows = (rule && (rule.conditions || []).length)
    ? rule.conditions.map(c => ({ field: c.field, op: c.op, value: c.value }))
    /* 新增时先给一行「标题 包含」：这是最常见的一条（按流水名字挑），
       用户改动主体比从空开始敲省事。 */
    : [{ field: 'title', op: 'contains', value: '' }];
  let logic = rule && rule.logic === 'any' ? 'any' : 'all';

  openModal({
    title: rule ? '编辑规则' : '新增规则',
    large: true,
    body: `
      ${rule && rule.legacy ? `<div class="rc-legacy">
        ⚠️ 这是一条<b>旧版规则</b>：它的「关键词」原来会同时匹配备注 / 账户名 / 标签名，
        上面只能收窄成一条「标题 包含」。保存后按列出的条件匹配（不保存就仍按老口径跑）。
      </div>` : ''}
      <div class="muted small" style="margin-bottom:8px">
        流水<b>满足以下条件</b>时自动关联到这件资产。
      </div>
      <div id="rc-rows" class="rc-rows"></div>
      <button type="button" class="btn rc-add" id="rc-add">+ 新增条件</button>
      <div class="rc-foot">
        <div class="rc-foot-k">条件之间</div>
        <div class="seg" id="rc-logic">
          <button type="button" data-rc-logic="all">同时满足（全部）</button>
          <button type="button" data-rc-logic="any">满足一条（任一）</button>
        </div>
        <span class="muted small" id="rc-logic-tip"></span>
      </div>
      <label class="chk" style="margin-top:10px">
        <input type="checkbox" id="ar-enabled"${!rule || rule.enabled ? ' checked' : ''}> 启用这条规则
      </label>
      <div class="muted small" style="margin-top:10px;line-height:1.8">
        · 一行只填<b>一个值</b>：要「同时含 A 和 B」就写两行；<br>
        · 「标题」是流水列表里那行字（交易对象名，没有则分类名），<b>不含备注</b>；<br>
        · 至少要填一条 —— 一条条件都没有的规则会把**全部流水**关联进来。
      </div>`,
    footer: `<span style="flex:1"></span>
      <button class="btn" data-close>取消</button>
      <button class="btn primary" id="ar-save">保存</button>`,
    onMount(modal) {
      const box = $('#rc-rows', modal);

      /** 从 DOM 读回一行的值（只在需要时读，避免 input 事件与状态打架）。 */
      const readValue = el => {
        const v = $('[data-v]', el);
        return v ? String(v.value || '').trim() : '';
      };

      const paintRows = () => {
        box.innerHTML = rows.map((c, i) => rowHTML(c, i)).join('');
        paintLogic();
      };

      const paintLogic = () => {
        const seg = $('#rc-logic', modal);
        if (!seg) return;
        seg.querySelectorAll('[data-rc-logic]').forEach(b => {
          b.classList.toggle('active', b.dataset.rcLogic === logic);
        });
        /* 只有一条条件时「同时满足 / 满足一条」没有区别 —— 置灰而不是藏起来：
           藏起来用户会以为功能没做，还会在加第二条之后找不到它在哪。 */
        const single = rows.length < 2;
        seg.classList.toggle('is-disabled', single);
        seg.querySelectorAll('button').forEach(b => { b.disabled = single; });
        const tip = $('#rc-logic-tip', modal);
        if (tip) tip.textContent = single ? '（加第二条条件后可选）' : '';
      };

      paintRows();

      /* 主体 / 操作符换成另一类**取值域**时值必须清掉（见 valueControlHTML 注释）；
         只有「文本 → 文本」保留。 */
      const keepValue = (oldC, newC) => {
        const oldText = oldC.field === 'title' || oldC.field === 'party' || isTextCategory(oldC);
        const newText = newC.field === 'title' || newC.field === 'party' || isTextCategory(newC);
        return oldText && newText;
      };

      /** 重画**某一行**（保留其它行的 DOM：换一个下拉不该把别的行的输入焦点也弄丢）。 */
      const repaintRow = (i, keep) => {
        const el = $(`[data-i="${i}"]`, box);
        if (!el) return paintRows();
        const c = rows[i];
        const valSpan = $('[data-val]', el);
        const oldValue = keep ? c.value : '';
        c.value = oldValue;
        valSpan.innerHTML = valueControlHTML(c);
        paintLogic();
      };

      box.addEventListener('change', e => {
        const el = e.target.closest('.rc-row');
        if (!el) return;
        const i = Number(el.dataset.i);
        const c = rows[i];
        if (!c) return;
        if (e.target.matches('[data-f]')) {
          const next = { field: e.target.value, op: c.op, value: '' };
          const keep = keepValue(c, next);
          const prevValue = c.value;
          rows[i] = next;
          if (keep) next.value = prevValue;
          return repaintRow(i, keep);
        }
        if (e.target.matches('[data-op]')) {
          const next = { field: c.field, op: e.target.value, value: '' };
          const keep = keepValue(c, next);
          const prevValue = c.value;
          rows[i] = next;
          if (keep) next.value = prevValue;
          return repaintRow(i, keep);
        }
        if (e.target.matches('[data-v]')) {
          c.value = e.target.value;
        }
      });

      box.addEventListener('input', e => {
        const el = e.target.closest('.rc-row');
        if (!el || !e.target.matches('[data-v]')) return;
        const c = rows[Number(el.dataset.i)];
        if (c) c.value = e.target.value;      // 只同步状态，**不重画**（重画会丢焦点）
      });

      box.addEventListener('click', e => {
        const del = e.target.closest('[data-del]');
        if (!del) return;
        const el = del.closest('.rc-row');
        rows.splice(Number(el.dataset.i), 1);
        paintRows();
      });

      $('#rc-add', modal).addEventListener('click', () => {
        /* 新行跟着**上一行**的主体走：连着写「标题 包含 车」「标题 包含 保险」
           是常见动作，每次都要重选主体很烦。 */
        const last = rows[rows.length - 1];
        rows.push({ field: last ? last.field : 'title', op: 'contains', value: '' });
        paintRows();
        const inputs = box.querySelectorAll('.rc-row');
        const lastRow = inputs[inputs.length - 1];
        const v = lastRow && $('[data-v]', lastRow);
        if (v && v.focus) v.focus();
      });

      $('#rc-logic', modal).addEventListener('click', e => {
        const b = e.target.closest('[data-rc-logic]');
        if (!b || b.disabled) return;
        logic = b.dataset.rcLogic;
        paintLogic();
      });

      $('#ar-save', modal).addEventListener('click', async () => {
        /* 空行**丢掉**而不是报错：用户点了「+ 新增条件」没填是常态，
           为此弹一个「有行没填」的错只会让人以为哪里做坏了。
           但一条都不剩时必须拦住 —— 那种规则会把全部流水关联进来。
           ⚠️ 丢掉的时候要**说一声**：不说的话用户会以为自己填的第二条条件生效了
           （实测踩过：加了一行没填、保存后规则只剩一条，界面上没有任何痕迹）。 */
        const conditions = rows
          .filter(c => String(c.value || '').trim())
          .map(c => ({ field: c.field, op: c.op, value: String(c.value).trim() }));
        if (!conditions.length) {
          return toast('至少要填一条条件', 'error');
        }
        if (conditions.length < rows.length) {
          toast(`已忽略 ${rows.length - conditions.length} 条没填值的条件`, 'info');
        }
        const v = { conditions, logic, enabled: $('#ar-enabled', modal).checked };
        try {
          if (rule) await API.updateAssetLinkRule(itemId, rule.id, v);
          else await API.createAssetLinkRule(itemId, v);
          toast(rule ? '规则已更新' : '规则已新增', 'success');
          /* 先关掉本表单：`onSaved` 是列表弹窗的 `reload`，它会把列表弹窗重新
             挂上来（`openModal` 重写 `#modal-root`）—— 不关的话用户会看到两个
             弹窗叠着，且下面那个是旧的。 */
          if (onSaved) await onSaved();
        } catch (err) { handleError(err); }
      });
    },
  });
}
