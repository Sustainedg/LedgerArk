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
    footer: `${g ? '<button class="btn danger" id="gp-del">删除分组</button>' : ''}<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="gp-save">保存</button>`,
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
      /* 删除入口从分组行上的独立图标收进编辑弹窗：移动端一行只留一个按钮，
         避免和编辑按钮并排挤在一起。只有编辑既有分组时才出现。 */
      if (g) {
        $('#gp-del')?.addEventListener('click', async () => {
          if (!confirm('确定删除该分组？组内账户将变为未分组。')) return;
          try {
            await API.deleteGroup(g.id);
            closeModal();
            await reload();
            toast('已删除', 'success');
          } catch (err) { handleError(err); }
        });
      }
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

/**
 * 交易对象表单。
 *
 * ⚠️ 2026-10-14 去掉了「默认标签（可多选）」这一栏：交易对象身上的 `tagIds`
 * 在整条链路上**没有任何消费者** —— 交易自己的标签由「记一笔」表单独立给，
 * 不会从交易对象身上继承。留着一个填了也不起作用的字段，只会让人以为
 * 「给商户配了标签，以后记它的账就会自动打标」。
 * 因此也**不再提交** `tagIds`（PATCH 语义下不传即不动，既有数据不会丢）。
 */
export function openPartyForm(id) {
  const p = id ? partyById(id) : null;
  const data = p ? { ...p } : { name: '', kind: '商户' };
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
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="pt-save">保存</button>`,
    onMount() {
      $('#pt-save').addEventListener('click', async () => {
        const v = {
          name: $('#pt-name').value.trim(),
          kind: $('#pt-kind').value,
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
