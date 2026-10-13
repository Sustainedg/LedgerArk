/* ============================================================
 * 「关联流水」选择弹窗：在一批流水里勾选，回调返回选中的 id 列表。
 *
 * 为什么不用现成的 `ui/selection.js`
 * ---------------------------------
 * 那个是**给流水页的批量操作条**用的（批量删除 / 分类 / 打标签），它假设「当前
 * 已经在流水页、筛选条件是页面自己的」。这里是**从资产页跳过来选**，没有页面
 * 筛选上下文，要自己带搜索与分页，所以独立写一个。
 *
 * 三条克制：
 *  · 只列**最近 100 笔**并支持搜索 —— 不是要做流水浏览器，用户只是来点几笔
 *    「和这件资产有关」的。找不到就说明用搜索，而不是把几千笔倒出来。
 *  · 已经关联过的那几笔**照常列出但标记出来**：用户可能想确认「我关联过哪些」，
 *    勾上重复的会被后端幂等忽略（不会插重复行），但界面要让他知道。
 *  · 行内信息**复用流水页那三个纯函数**（`ui/tx-common.js`）：标题 / 副信息 /
 *    金额。这里自己拼一遍的结果是「分类」显示成 `exp_food_lunch__l_xxxxxxxxx` 这种
 *    内部 id、金额不带币种也没有收支颜色 —— 同一笔流水在两个页面长得不一样。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml } from '../core/dom.js';
import { closeModal, openModal } from '../core/modal.js';
import { toast } from '../core/notify.js';
import { txAmountHTML, txMetaText, txTitle } from '../ui/tx-common.js';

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
      onMount(bg) {
        const listEl = $('#tk-list', bg);
        const foot = $('#tk-foot', bg);

        /* ⚠️ 关闭这个弹窗的**每一条路径**都必须 resolve，否则调用方
           （`actions/assets.js` 的 `asset-link-tx`）会永远 await 在这里：
           弹窗关了、关联没发生、也没有任何提示 —— 用户以为是自己操作错了。
           背景点击原来漏了（`openModal` 的 onMount 传进来的**就是** `.modal-bg`
           本身，里面再 `querySelector('.modal-bg')` 恒为 null），Esc 那条由
           `core/modal.js` 的全局兜底关闭，所以这里也要自己收一次。
           ⚠️ `done()` 里**必须**摘掉 Esc 监听：否则确定关联之后这个监听一直挂着，
           下次随便按一次 Esc 就会 `closeModal()` 掉当时打开的**另一个**弹窗。
           两个都写成函数声明（会提升），否则 `done` 与 `onKey` 互相引用会踩 TDZ。 */
        function done(ids) {
          document.removeEventListener('keydown', onKey);
          closeModal();
          resolve(ids || []);
        }
        function onKey(e) {
          if (e.key === 'Escape') done([]);
        }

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
                  <span class="tk-title">${escapeHtml(txTitle(r))}</span>
                  <span class="muted small">${txMetaText(r)}</span>
                </span>
                ${linked && linked.has(r.id) ? '<span class="tk-tag">已关联</span>' : ''}
                ${txAmountHTML(r)}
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

        const q = $('#tk-q', bg);
        q.addEventListener('input', () => { keyword = q.value; paint(); });

        $('#tk-ok', bg).addEventListener('click', () => {
          if (!picked.size) return toast('请至少勾选一笔流水', 'error');
          done([...picked]);
        });

        /* 取消 / × / 点背景 / Esc —— 四条路径都走 `done()`。 */
        bg.addEventListener('click', e => {
          if (e.target.closest('[data-close]') || e.target === bg) done([]);
        });
        document.addEventListener('keydown', onKey);

        API.transactions({ page: 0, size: PAGE })
          .then(res => { rows = (res && res.items) || []; paint(); })
          .catch(() => { rows = []; paint(); });
      },
    });
  });
}