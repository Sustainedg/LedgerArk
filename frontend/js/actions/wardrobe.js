/* ============================================================
 * 动作分片 · 电子衣柜（衣物 / 标签）。
 *
 * 🚨 这里**只打 `/api/wardrobe*` 与通用附件接口**，不碰任何账务端点 ——
 *    衣物的增删改不会产生流水、不影响余额 / 净资产。用户要把它记成一笔支出，
 *    得自己去流水页记：两件事刻意不联动（用户原话「数据不要和账户数据混在一起」）。
 *
 * 取数一律走视图导出的 `refreshWardrobe()`（带当前筛选条件、只重画内容区），
 * **不用 `reload()`** —— `reload()` 会重取整份账本快照（state + ledgers + 主题），
 * 对「改了一件衣服」这种纯衣柜操作是几十倍的浪费，而且会把筛选条重建一遍。
 * ============================================================ */
import { API } from '../core/api.js';
import { $ } from '../core/dom.js';
import { toast } from '../core/notify.js';
import { closeModal } from '../core/modal.js';
import { requestRender } from '../core/render-hook.js';
import { WARDROBE_FILTER, refreshWardrobe, setWardrobeTab } from '../views/wardrobe.js';
import { openWardrobeItemForm, openWardrobeTagForm } from '../forms/wardrobe.js';

export function buildWardrobeActions({ id, guard }) {
  return {
    /* ---------- 标签页切换 ---------- */
    'wardrobe-tab-items': async () => { setWardrobeTab('items'); requestRender(); },
    'wardrobe-tab-tags': async () => { setWardrobeTab('tags'); requestRender(); },

    /* ---------- 筛选 ---------- */
    'wardrobe-filter-category': async () => {
      // 再点一次已选中的类别 = 取消该筛选（药丸上的「全部」是同类操作的显式入口）
      WARDROBE_FILTER.category = WARDROBE_FILTER.category === id ? '' : (id || '');
      return refreshWardrobe();
    },
    'wardrobe-search': async () => {
      const box = $('#wardrobe-search');
      WARDROBE_FILTER.keyword = box ? box.value.trim() : '';
      return refreshWardrobe();
    },
    'wardrobe-reset': async () => {
      WARDROBE_FILTER.category = '';
      WARDROBE_FILTER.status = '';
      WARDROBE_FILTER.tagId = '';
      WARDROBE_FILTER.keyword = '';
      return refreshWardrobe();
    },

    /* ---------- 衣物 ---------- */
    'new-wardrobe-item': async () => openWardrobeItemForm(),
    'edit-wardrobe-item': async () => openWardrobeItemForm(id),
    'del-wardrobe-item': async () => {
      if (!confirm('确定删除这件衣物？（照片会保留在云盘的「电子衣柜」目录里）')) return;
      return guard(async () => {
        await API.deleteWardrobeItem(id);
        await refreshWardrobe();
        toast('已删除', 'success');
      });
    },
    /* 照片点开放大：`/api/attachments/{id}/view` 要鉴权，必须新窗口带上
       localStorage 里的 token（前端路由跳转带不了），所以走 window.open。 */
    'wardrobe-view-att': async () => { window.open(API.attachmentViewUrl(id), '_blank'); },

    /* ---------- 标签 ---------- */
    'new-wardrobe-tag': async () => openWardrobeTagForm(),
    'edit-wardrobe-tag': async () => openWardrobeTagForm(id),
    'del-wardrobe-tag': async () => {
      if (!confirm('确定删除该标签？衣物不会跟着被删，只是不再带这个标签。')) return;
      return guard(async () => {
        const res = await API.deleteWardrobeTag(id);
        // 标签可能同时挂在几件衣物上 —— 把「摘掉了几个」明确告诉用户，
        // 否则批量解除关联是静默的，用户只会觉得「衣服上的标签莫名其妙没了」。
        const n = res && res.detached;
        // 删标签只能从标签卡片上发起，此时可能开着它的编辑弹窗（同一张卡的两个按钮）
        // —— 关掉，否则那个弹窗里的「保存」会打到一个已经删掉的 id 上。
        closeModal();
        await refreshWardrobe();
        toast(n ? `已删除，并从 ${n} 件衣物上摘掉` : '已删除', 'success');
      });
    },
  };
}
