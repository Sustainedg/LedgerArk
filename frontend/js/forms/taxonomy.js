/* ============================================================
 * 模态表单：分组 / 标签 / 对象。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { bindColorRow, closeModal, colorRow, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import {
    DB,
    META,
    groupById,
    partyById,
    tagById,
  } from '../core/store.js';

export function openGroupForm(id) {
  const g = id ? groupById(id) : null;
  const data = g ? { ...g } : { name: '', color: '#4f6ef7', sort: (DB.groups.length || 0) + 1 };
  openModal({
    title: g ? '编辑分组' : '新增分组',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label><input class="input" id="gp-name" value="${escapeHtml(data.name)}"></div>
        <div class="field"><label>排序</label><input class="input num" type="number" id="gp-sort" value="${data.sort}"></div>
        <div class="field" style="grid-column:1/-1"><label>颜色</label>${colorRow('gp-color', data.color)}</div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="gp-save">保存</button>`,
    onMount(modal) {
      const getColor = bindColorRow(modal, 'gp-color', data.color);
      $('#gp-save').addEventListener('click', async () => {
        const v = { name: $('#gp-name').value.trim(), sort: num($('#gp-sort').value) || 1, color: getColor() };
        if (!v.name) return toast('请填写名称', 'error');
        try {
          if (g) await API.updateGroup(g.id, v);
          else await API.createGroup(v);
          closeModal();
          await reload();
          toast(g ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

export function openTagForm(id) {
  const t = id ? tagById(id) : null;
  const data = t ? { ...t } : { name: '', color: META.tagColors[Math.floor(Math.random() * META.tagColors.length)] };
  openModal({
    title: t ? '编辑标签' : '新增标签',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label><input class="input" id="tg-name" value="${escapeHtml(data.name)}"></div>
        <div class="field" style="grid-column:1/-1"><label>颜色</label>${colorRow('tg-color', data.color)}</div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="tg-save">保存</button>`,
    onMount(modal) {
      const getColor = bindColorRow(modal, 'tg-color', data.color);
      $('#tg-save').addEventListener('click', async () => {
        const v = { name: $('#tg-name').value.trim(), color: getColor() };
        if (!v.name) return toast('请填写标签名', 'error');
        try {
          if (t) await API.updateTag(t.id, v);
          else await API.createTag(v);
          closeModal();
          await reload();
          toast(t ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

export function openPartyForm(id) {
  const p = id ? partyById(id) : null;
  const data = p ? { ...p } : { name: '', kind: '商户', tagIds: [] };
  openModal({
    title: p ? '编辑交易对象' : '新增交易对象',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label><input class="input" id="pt-name" value="${escapeHtml(data.name)}"></div>
        <div class="field"><label>类型</label>
          <select class="select" id="pt-kind">
            ${['商户', '个人', '公司', '其他'].map(k => `<option value="${k}" ${k === data.kind ? 'selected' : ''}>${k}</option>`).join('')}
          </select>
        </div>
        <div class="field" style="grid-column:1/-1">
          <label>默认标签（可多选）</label>
          <div class="pill-row" id="pt-tags">
            ${DB.tags.map(tg => `<span class="pill ${((data.tagIds || []).includes(tg.id)) ? 'active' : ''}" data-tag="${tg.id}"><span class="swatch" style="background:${tg.color}"></span>${escapeHtml(tg.name)}</span>`).join('')}
          </div>
        </div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="pt-save">保存</button>`,
    onMount(modal) {
      const wrap = modal.querySelector('#pt-tags');
      wrap.addEventListener('click', e => {
        const el = e.target.closest('.pill'); if (!el) return;
        el.classList.toggle('active');
      });
      $('#pt-save').addEventListener('click', async () => {
        const v = {
          name: $('#pt-name').value.trim(),
          kind: $('#pt-kind').value,
          tagIds: Array.from(wrap.querySelectorAll('.pill.active')).map(x => x.dataset.tag),
        };
        if (!v.name) return toast('请填写名称', 'error');
        try {
          if (p) await API.updateParty(p.id, v);
          else await API.createParty(v);
          closeModal();
          await reload();
          toast(p ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/**
 * 进入某个账户的对账页。
 * `on` 留空 = 看「本期」，由后端按账户的账单周期推算 —— 前端不算周期。
 * 账户 id 会落进子路径（#/recon/acc_xxx），因此对账页也可以被收藏 / 分享。
 */
