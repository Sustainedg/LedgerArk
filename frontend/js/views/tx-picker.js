/* ============================================================
 * 「关联流水」选择弹窗：在一批流水里勾选，回调返回选中的 id 列表。
 *
 * 为什么不用现成的 `ui/selection.js`
 * ---------------------------------
 * 那个是**给流水页的批量操作条**用的（批量删除 / 分类 / 打标签），它假设「当前
 * 已经在流水页、筛选条件是页面自己的」。这里是**从资产页跳过来选**，没有页���
 * 筛选上下文，要自己带搜索与分页，所以独立写一个。
 *
 * 两条克制：
 *  · 只列**最近 100 笔**并支持搜索 —— 不是要做流水浏览器，用户只是来点几笔
 *    「和这件资产有关」的。找不到就说明用搜索，而不是把几千笔倒出来。
 *  · 已经关联过的那几笔**照常列出但标记出来**：用户可能想确认「我关联过哪些」，
 *    勾上重复的会被后端幂等忽略（不会插重复行），但界面要让他知道。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml } from '../core/dom.js';
import { fmtDate } from '../core/format.js';
import { closeModal, openModal } from '../core/modal.js';
import { toast } from '../core/notify.js';

const PAGE = 50;

/**
 * 打开选择弹窗。
 * @param {object} o
 * @param {Set<string>} [o.linked] 已关联的流水 id（会被标记）
 * @returns {Promise<string[]>} 选中的 id；取消返回 []
 */
export function openTxPicker({ linked } = {}) {
  return new Promise(resolve => {
    let rows = [];
    let picked = new Set();
    let keyword = '';

    openModal({
      title: '选择要关联的流水',
      large: true,
      body: `
        <div class="field">
          <input class="input" id="tk-q" placeholder="搜索备注 / 分类 / 金额" autocomplete="off">
        </div>
        <div class="muted small" style="margin:8px 0 10px">
          勾选「这件资产是从哪几笔支出来的」。关联**不会改动流水本身**，也**不会生成**任何新流水。
        </div>
        <div id="tk-list"></div>
        <div class="muted small small" id="tk-foot" style="margin-top:10px"></div>`,
      footer: `<span style="flex:1"></span>
        <button class="btn" data-close>取消</button>
        <button class="btn primary" id="tk-ok">确定关联</button>`,
      onMount(modal) {
        const listEl = $('#tk-list', modal);
        const foot = $('#tk-foot', modal);

        const paint = () => {
          const k = keyword.trim().toLowerCase();
          const hit = k
            ? rows.filter(r => `${r.note || ''} ${r.category || ''} ${r.amount}`.toLowerCase().includes(k))
            : rows;
          if (!hit.length) {
            listEl.innerHTML = `<div class="empty">${rows.length ? '没有匹配的流水' : '还没有流水'}</div>`;
          } else {
            listEl.innerHTML = `<div class="tk-list">${hit.map(r => `
              <label class="tk-row${picked.has(r.id) ? ' on' : ''}${linked && linked.has(r.id) ? ' linked' : ''}">
                <input type="checkbox" data-tk-id="${r.id}"${picked.has(r.id) ? ' checked' : ''}>
                <span class="tk-main">
                  <span class="tk-title">${escapeHtml(r.note || r.category || '（无备注）')}</span>
                  <span class="muted small">${fmtDate(r.date)} · ${escapeHtml(r.category || '未分类')}</span>
                </span>
                <span class="tk-amt">¥${r.amount}</span>
                ${linked && linked.has(r.id) ? '<span class="tk-tag">已关联</span>' : ''}
              </label>`).join('')}</div>`;
          }
          const n = picked.size;
          foot.textContent = rows.length
            ? `列出最近 ${rows.length} 笔${n ? `　已选 ${n} 笔` : ''}${hit.length !== rows.length ? `　匹配 ${hit.length} 笔` : ''}`
            : '';
        };

        listEl.addEventListener('change', e => {
          const cb = e.target.closest('[data-tk-id]');
          if (!cb) return;
          cb.checked ? picked.add(cb.dataset.tkId) : picked.delete(cb.dataset.tkId);
          paint();
        });

        const q = $('#tk-q', modal);
        q.addEventListener('input', () => { keyword = q.value; paint(); });

        $('#tk-ok', modal).addEventListener('click', () => {
          if (!picked.size) return toast('请至少勾选一笔流水', 'error');
          closeModal();
          resolve([...picked]);
        });
        /* 取消 / 点背景 / Esc 都要 resolve，否则调用方 await 永远悬着。 */
        modal.addEventListener('click', e => {
          if (e.target.closest('[data-close]')) resolve([]);
        });
        modal.querySelector('.modal-bg')?.addEventListener('click', e => {
          if (e.target === modal.querySelector('.modal-bg')) resolve([]);
        });

        API.transactions({ page: 0, size: PAGE })
          .then(res => { rows = (res && res.items) || []; paint(); })
          .catch(() => { rows = []; paint(); });
      },
    });
  });
}
