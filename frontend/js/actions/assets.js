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
import { ASSET_CTX, ASSET_DETAIL, ASSET_TRASH } from '../core/store.js';
import { handleError, toast } from '../core/notify.js';
import { closeModal } from '../core/modal.js';
import { requestRender } from '../core/render-hook.js';
import { navTo } from '../core/router.js';
import { ASSETS_FILTER, refreshAssets, toggleAssetFilters, toggleAssetGroup } from '../views/assets.js';
import { refreshAssetAdmin } from '../views/assets-admin.js';
import { loadAssetDetail, refreshAssetDetail, toggleAssetFields } from '../views/asset-detail.js';
import { openTxDetail } from '../views/tx-detail.js';
import { openTxPicker } from '../views/tx-picker.js';
import { openAssetCategoryForm, openAssetItemForm } from '../forms/assets.js';
import { openAssetRules } from '../forms/asset-rule.js';

export function buildAssetsActions({ id, act, guard }) {
  /* 🚨 表单保存后刷哪一页，**由这一层决定**（2026-10-10）。
     `forms/assets.js` 原先自己 import 了三个 `refresh*` 视图函数 ——
     那是 `forms/ → views/` 的**反向依赖**（分层是 `views/ → forms/ → ui/ → core/`），
     当时 `docs/架构/前端架构.md` 里「逆分层 0」那句断言已经不成立了。
     与 `forms/asset-rule.js` 同一套路：那边的 `onApplied` 回调也是从这里传进去的。

     ⚠️ 判据是**保存那一刻**的 `ASSET_CTX.assetId`（不是打开弹窗时）：弹窗开着时
     路由不会被改，而写成「打开时求值」会把判据提前 frozen 在一个更早的状态上。 */
  const refreshWhereAmI = async () => (
    (ASSET_CTX || {}).assetId ? refreshAssetDetail() : refreshAssets()
  );

  return {
    /* ---------- 筛选 ----------
       ⚠️ 2026-10-09 起**没有「按分类筛选」**了：分类改成在资产页上**分组显示**
       （`views/assets.js::groupItems`），所以 `assets-filter-category` 与
       `ASSETS_FILTER.categoryId` 一起退役。留下的两个筛选回答的是
       「哪几件我要找」，而分类已经用分组表达过了。 */
    /* 筛选条的展开 / 收起：**只重画筛选条**（`toggleAssetFilters` 内部做），
       不重取数据 —— 折叠状态与列表内容无关。 */
    'assets-toggle-filters': async () => toggleAssetFilters(),
    /* 分组标题的展开 / 收起（`data-id` = 分类 id，空串 = 未分类组）。 */
    'assets-toggle-group': async () => toggleAssetGroup(id),
    'assets-search': async () => {
      const box = $('#assets-search');
      ASSETS_FILTER.keyword = box ? box.value.trim() : '';
      return refreshAssets();
    },
    'assets-reset': async () => {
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
    /* 资产管理设置子页（`#/assets/settings`）的两个标签：分类设置 / 资产回收站。
       同样走 `navTo` 而不是直接改 store —— 标签名要落进地址栏（`?tab=trash`），
       收藏 / 分享 / 前进后退才落在用户看到的那一块上。
       ⚠️ 不传 `asset`：这一页的路由上下文已经是 `sub: 'settings'`，
       `navTo` 不碰它是对的（传了反而会把 sub 清掉，退回资产列表）。 */
    'asset-admin-tab': async () => {
      const tab = (act && act.dataset.tab) === 'trash' ? 'trash' : 'categories';
      await navTo('assets', { assetAdminTab: tab });
    },
    /* 点关联流水的那一行 → 弹出这笔流水的**详情**（`views/tx-detail.js`）。
       `id` 取的是行上的 `data-id`，也就是**流水 id**（不是关联行 id）。
       详情弹窗上有「编辑这笔流水」按钮，点开就是同一个 `openTxForm`；
       编辑 / 删除成功之后回调 `refreshAssetDetail()` —— 这一页的流水是独立
       拉的一份快照，账本的 `reload()` 不会顺带更新它。 */
    'asset-tx-detail': async () => {
      if (!id) return;
      openTxDetail(id, { onSaved: refreshAssetDetail });
    },

    /* 详情页头部「自定义信息」小节的展开 / 收起：`toggleAssetFields` 自己就地
       更新 DOM（不重绘、不发请求），这里只是转发。 */
    'asset-fields-toggle': async () => toggleAssetFields(),

    /* 关联规则：条件（标签 / 分类 / 关键词）命中的流水**自动关联**。
       `onApplied` 交给资产详情页 —— 规则跑完必然要重取那件资产的关联列表，
       否则页面上还是规则生效前那几行。 */
    'asset-link-rules': async () => {
      if (!id) return;
      await openAssetRules(id, { onApplied: refreshAssetDetail });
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

    /* 返回列表。详情页与「资产管理设置」子页都用它。 */
    'asset-back-to-list': async () => {
      /* ⚠️ 必须显式传 `asset: { assetId: '', sub: '' }`：不传的话 `navTo` 不会碰
         ASSET_CTX，地址栏变成了 `#/assets` 但页面仍然按详情页 / 设置子页渲染
         （`render` 判的是 ASSET_CTX，不是 hash）。
         `sub: ''` 一并清掉 —— 否则从 `#/assets/settings` 返回后仍是设置页。 */
      return navTo('assets', { asset: { assetId: '', sub: '' } });
    },

    /* ---------- 资产 ---------- */
    /* `onSaved` = 保存后刷当前所在的那一页（详情页 / 列表页），理由见上面的
       `refreshWhereAmI`。⚠️ 分类表单固定刷设置子页 —— 分类只在那边管理。 */
    'new-asset-item': async () => openAssetItemForm(null, { onSaved: refreshWhereAmI }),
    'edit-asset-item': async () => openAssetItemForm(id, { onSaved: refreshWhereAmI }),
    'del-asset-item': async () => {
      if (!confirm('确定删除这件资产？（附件会保留在云盘的「资产管理」目录里）')) return;
      return guard(async () => {
        await API.deleteAssetItem(id);
        await refreshAssets();
        toast('已删除', 'success');
      });
    },
    /* ---------- 回收站（在设置页的「资产管理」标签里操作）----------
       ⚠️ 收尾一律走 `refreshAssetAdmin()`，**不是** `refreshAssets()`：
       后者只重画资产页的 `#assets-content`，而设置页里根本没有那个锚点 ——
       用户点了「恢复」，界面上那行还在，看着像没生效。 */
    /* 恢复：附件分组与关联的流水**原地未动**，所以这里只需把 deleted_at 清空
       —— 恢复回来的一定是完整的，不需要级联处理任何东西。 */
    'asset-trash-restore': async () => {
      return guard(async () => {
        const r = await API.restoreAssetItems([id]);
        await refreshAssetAdmin();
        toast(`已恢复 ${r.restored} 件`, 'success');
      });
    },
    'asset-trash-purge': async () => {
      if (!confirm('彻底删除这件资产？\n\n删除后**无法找回**，它的附件分组与关联流水会一并消失。\n（云盘里的文件仍会保留，清理走单独的任务。）')) return;
      return guard(async () => {
        const r = await API.purgeAssetItems({ ids: [id] });
        await refreshAssetAdmin();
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
        await refreshAssetAdmin();
        toast(`回收站已清空（${r.purged} 件）`, 'success');
      });
    },

    /* ---------- 分类 ---------- */
    'new-asset-category': async () => openAssetCategoryForm(null, { onSaved: refreshAssetAdmin }),
    'edit-asset-category': async () => openAssetCategoryForm(id, { onSaved: refreshAssetAdmin }),
    'del-asset-category': async () => {
      if (!confirm('确定删除该分类？分类下还有资产时会删除失败，请先把资产改到别的分类。')) return;
      return guard(async () => {
        await API.deleteAssetCategory(id);
        // 删分类只能从分类卡片上发起，此时可能开着它的编辑弹窗（同一张卡的两个按钮）
        // —— 关掉，否则那个弹窗里的「保存」会打到一个已经删掉的 id 上。
        closeModal();
        await refreshAssetAdmin();     // 分类只在设置页里管理
        toast('已删除', 'success');
      });
    },
  };
}
