/* ============================================================
 * 动作分片 · 资产管理（资产 / 分类）。
 *
 * 🚨 这里**只打 `/api/assets*` 与通用附件接口**，不碰任何账务端点 ——
 *    资产的增删改不会产生流水、不影响余额 / 净资产。用户要把它记成一笔支出，
 *    得自己去流水页记：两件事刻意不联动（同电子衣柜）。
 *
 * 取数一律走视图导出的 `refreshAssets()`（带当前筛选条件、只重画内容区），
 * **不用 `reload()`** —— `reload()` 会重取整份账本快照（state + ledgers + 主题），
 * 对「改了一件资产」这种纯资产操作是几十倍的浪费，而且会把筛选条重建一遍。
 * ============================================================ */
import { API } from '../core/api.js';
import { $ } from '../core/dom.js';
import { toast } from '../core/notify.js';
import { closeModal } from '../core/modal.js';
import { requestRender } from '../core/render-hook.js';
import { ASSETS_FILTER, refreshAssets, setAssetsTab } from '../views/assets.js';
import { openAssetCategoryForm, openAssetItemForm } from '../forms/assets.js';

export function buildAssetsActions({ id, guard }) {
  return {
    /* ---------- 标签页切换 ---------- */
    'assets-tab-items': async () => { setAssetsTab('items'); requestRender(); },
    'assets-tab-categories': async () => { setAssetsTab('categories'); requestRender(); },

    /* ---------- 筛选 ---------- */
    'assets-filter-category': async () => {
      // 再点一次已选中的分类 = 取消该筛选（药丸上的「全部」是同类操作的显式入口）
      ASSETS_FILTER.categoryId = ASSETS_FILTER.categoryId === id ? '' : (id || '');
      return refreshAssets();
    },
    'assets-search': async () => {
      const box = $('#assets-search');
      ASSETS_FILTER.keyword = box ? box.value.trim() : '';
      return refreshAssets();
    },
    'assets-reset': async () => {
      ASSETS_FILTER.categoryId = '';
      ASSETS_FILTER.status = '';
      ASSETS_FILTER.keyword = '';
      return refreshAssets();
    },

    /* ---------- 资产 ---------- */
    'new-asset-item': async () => openAssetItemForm(),
    'edit-asset-item': async () => openAssetItemForm(id),
    'del-asset-item': async () => {
      if (!confirm('确定删除这件资产？（附件会保留在云盘的「资产管理」目录里）')) return;
      return guard(async () => {
        await API.deleteAssetItem(id);
        await refreshAssets();
        toast('已删除', 'success');
      });
    },
    /* 附件点开：`/api/attachments/{id}/view` 要鉴权，必须新窗口带上
       localStorage 里的 token（前端路由跳转带不了），所以走 window.open。 */
    'asset-view-att': async () => { window.open(API.attachmentViewUrl(id), '_blank'); },

    /* ---------- 分类 ---------- */
    'new-asset-category': async () => openAssetCategoryForm(),
    'edit-asset-category': async () => openAssetCategoryForm(id),
    'del-asset-category': async () => {
      if (!confirm('确定删除该分类？分类下还有资产时会删除失败，请先把资产改到别的分类。')) return;
      return guard(async () => {
        await API.deleteAssetCategory(id);
        // 删分类只能从分类卡片上发起，此时可能开着它的编辑弹窗（同一张卡的两个按钮）
        // —— 关掉，否则那个弹窗里的「保存」会打到一个已经删掉的 id 上。
        closeModal();
        await refreshAssets();
        toast('已删除', 'success');
      });
    },
  };
}
