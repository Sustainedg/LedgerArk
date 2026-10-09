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
import { ASSET_DETAIL, ASSET_TRASH } from '../core/store.js';
import { handleError, toast } from '../core/notify.js';
import { closeModal } from '../core/modal.js';
import { requestRender } from '../core/render-hook.js';
import { navTo } from '../core/router.js';
import { ASSETS_FILTER, refreshAssets, refreshAssetsTab, setAssetsTab } from '../views/assets.js';
import { loadAssetDetail } from '../views/asset-detail.js';
import { openTxPicker } from '../views/tx-picker.js';
import { openAssetCategoryForm, openAssetItemForm } from '../forms/assets.js';

export function buildAssetsActions({ id, act, guard }) {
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

    /* ---------- 资产详情 ---------- */
    /* 资产卡片整卡可点（`data-asset-open`，与账户卡 `data-acc-open` 同一做法）。
       弹窗里那两个按钮 stopPropagation，不受影响。 */
    'asset-open': async () => {
      if (!id) return;
      await navTo('assets', { asset: { assetId: id } });
    },
    /* tab 名在 `data-tab` 上（不是 `data-id`）—— 分片的 `id` 取的是 `data-id`。 */
    'asset-detail-tab': async () => {
      const tab = (act && act.dataset.tab) === 'tx' ? 'tx' : 'attachments';
      await navTo('assets', { assetTab: tab });
    },
    /* 关联流水：弹窗里勾选 → 一次 POST。幂等，所以重复点不会插重复行。 */
    'asset-link-tx': async () => {
      /* 把「已关联的」传进去：弹窗里标记出来。已关联的再勾一次会被后端幂等
         忽略（不会插重复行），但界面得让人知道 —— 否则用户会以为没生效。 */
      const linked = new Set(((ASSET_DETAIL || {}).links || []).map(l => l.txId));
      const picked = await openTxPicker({ linked });
      if (!picked || !picked.length) return;
      try {
        const r = await API.createAssetLinks(id, picked, '');
        toast(r.added ? `已关联 ${r.added} 笔流水` : '这些流水已经关联过了', 'success');
        await loadAssetDetail(id);
        await requestRender();
      } catch (err) { handleError(err); }
    },
    /* 解除关联：⚠️ 删的是**关联行**，流水本身不动 —— 确认文案必须说清这一点。
       `linkId` 从 `data-link` 取（分片拿到的是触发元素 `act` 本身）。 */
    'asset-unlink': async () => {
      const linkId = (act && act.dataset.link) || '';
      if (!linkId) return;
      if (!confirm('解除这处关联？\n\n**流水本身不会被删除**，只是不再出现在这件资产的流水列表里。')) return;
      try {
        await API.deleteAssetLinks(id, [linkId]);
        toast('已解除关联', 'success');
        await loadAssetDetail(id);
        await requestRender();
      } catch (err) { handleError(err); }
    },

    /* 返回列表。**不复用通用 `data-nav`** —— 那样标签不会被复位：
       用户停在「回收站」时点进某件资产，返回后看到的仍是回收站（空的），
       像「我的资产全没了」。 */
    'asset-back-to-list': async () => {
      setAssetsTab('items');
      /* ⚠️ 必须显式传 `asset: { assetId: '' }`：不传的话 `navTo` 不会碰
         ASSET_CTX，地址栏变成了 `#/assets` 但页面仍然按详情页渲染
         （`render` 判的是 ASSET_CTX，不是 hash）。 */
      return navTo('assets', { asset: { assetId: '' } });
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
    /* ---------- 回收站 ---------- */
    /* ⚠️ 必须走 `requestRender()`（整页重绘）而不是只 `paintContent()`：
       外壳里的「新增资产」按钮、KPI 卡片都随 tab 变 —— 只重画内容区的话，
       切到回收站后页头还留着「新增资产」，像是漏了没删。
       registry 的 load 会按 `currentAssetsTab()` 自己去拉回收站数据。 */
    'assets-tab-trash': async () => {
      setAssetsTab('trash');
      return requestRender();
    },
    /* 恢复：附件分组与关联的流水**原地未动**，所以这里只需把 deleted_at 清空
       —— 恢复回来的一定是完整的，不需要级联处理任何东西。 */
    'asset-trash-restore': async () => {
      return guard(async () => {
        const r = await API.restoreAssetItems([id]);
        await refreshAssets();
        await refreshAssetsTab();
        toast(`已恢复 ${r.restored} 件`, 'success');
      });
    },
    'asset-trash-purge': async () => {
      if (!confirm('彻底删除这件资产？\n\n删除后**无法找回**，它的附件分组与关联流水会一并消失。\n（云盘里的文件仍会保留，清理走单独的任务。）')) return;
      return guard(async () => {
        const r = await API.purgeAssetItems({ ids: [id] });
        await refreshAssetsTab();
        toast('已彻底删除', 'success');
        return r;
      });
    },
    'asset-trash-clear': async () => {
      const n = (ASSET_TRASH || {}).total || 0;
      if (!n) return;
      if (!confirm(`将清空回收站，彻底删除全部 ${n} 件资产，删除后**无法找回**。\n\n确定继续？`)) return;
      return guard(async () => {
        const r = await API.purgeAssetItems({ all: true });
        await refreshAssetsTab();
        toast(`回收站已清空（${r.purged} 件）`, 'success');
      });
    },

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
