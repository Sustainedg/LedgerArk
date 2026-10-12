/* ============================================================
 * 动作分片 · 电子衣柜（衣橱 / 类型 / 搭配 / 衣柜专属设置）。
 *
 * 🚨 这里**只打 `/api/wardrobe*` 与通用附件接口**，不碰任何账务端点 ——
 *    衣物的增删改不会产生流水、不影响余额 / 净资产。用户要把它记成一笔支出，
 *    得自己去流水页记：两件事刻意不联动（用户原话「数据不要和账户数据混在一起」）。
 *
 * 「类型管理」2026-10-11 起迁入**衣柜专属设置页**（点 ⚙ 进入）：
 * wardrobe-open-settings / wardrobe-back / wardrobe-save-settings 三个动作
 * 只在这页里出现，不是全局设置中心的动作。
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
import { WARDROBE_FILTER } from '../core/wardrobe.js';   // 筛选状态 2026-10-11 起住 core（数据层下沉）
import { refreshWardrobe, setWardrobeTab } from '../views/wardrobe.js';
import { openWardrobeItemForm, openWardrobeOutfitForm, openWardrobeTypeForm } from '../forms/wardrobe.js';

export function buildWardrobeActions({ id, guard }) {
  return {
    /* ---------- 页面切换（设置页走 ⚙ 按钮进入，不是标签页） ---------- */
    'wardrobe-tab-items': async () => { setWardrobeTab('items'); requestRender(); },
    'wardrobe-tab-outfits': async () => { setWardrobeTab('outfits'); requestRender(); },
    'wardrobe-open-settings': async () => { setWardrobeTab('settings'); requestRender(); },
    'wardrobe-back': async () => { setWardrobeTab('items'); requestRender(); },

    /* ---------- 衣柜专属设置（照片统一规格） ---------- */
    'wardrobe-save-settings': async () => {
      const size = Number($('#ws-size')?.value || 0);
      const matting = !!$('#ws-matting')?.checked;
      if (!Number.isFinite(size) || size < 256 || size > 2000) {
        return toast('规格边长须在 256~2000 px 之间', 'error');
      }
      return guard(async () => {
        await API.updateWardrobeSettings({ wardrobePhotoSize: size, wardrobePhotoMatting: matting });
        toast('已保存，之后上传的照片按新规格处理', 'success');
      });
    },

    /* ---------- 筛选（衣橱页） ---------- */
    'wardrobe-filter-slot': async () => {
      // 再点一次已选中的槽位 = 取消该筛选（药丸上的「全部」是同类操作的显式入口）
      WARDROBE_FILTER.slot = WARDROBE_FILTER.slot === id ? '' : (id || '');
      return refreshWardrobe();
    },
    'wardrobe-search': async () => {
      const box = $('#wardrobe-search');
      WARDROBE_FILTER.keyword = box ? box.value.trim() : '';
      return refreshWardrobe();
    },
    'wardrobe-reset': async () => {
      WARDROBE_FILTER.slot = '';
      WARDROBE_FILTER.season = '';
      WARDROBE_FILTER.status = '';
      WARDROBE_FILTER.keyword = '';
      return refreshWardrobe();
    },

    /* ---------- 衣物（衣橱卡片） ---------- */
    'new-wardrobe-item': async () => openWardrobeItemForm(),
    'edit-wardrobe-item': async () => openWardrobeItemForm(id),
    'del-wardrobe-item': async () => {
      if (!confirm('确定删除这件衣物？（照片会保留在云盘的「电子衣柜」目录里；它挂在搭配里的位置会被摘掉）')) return;
      return guard(async () => {
        const res = await API.deleteWardrobeItem(id);
        const n = res && res.outfitsDetached;
        await refreshWardrobe();
        toast(n ? `已删除，并从 ${n} 处搭配里摘掉` : '已删除', 'success');
      });
    },
    /* 照片点开放大：`/api/attachments/{id}/view` 要鉴权，必须新窗口带上
       localStorage 里的 token（前端路由跳转带不了），所以走 window.open。 */
    'wardrobe-view-att': async () => { window.open(API.attachmentViewUrl(id), '_blank'); },

    /* ---------- 类型目录 ---------- */
    'new-wardrobe-type': async () => openWardrobeTypeForm(),
    'edit-wardrobe-type': async () => openWardrobeTypeForm(id),
    'del-wardrobe-type': async () => {
      if (!confirm('确定删除该类型？只有没有被衣物使用的类型才能删除。')) return;
      return guard(async () => {
        await API.deleteWardrobeType(id);
        closeModal();
        await refreshWardrobe();
        toast('已删除', 'success');
      });
    },

    /* ---------- 搭配（三件套） ---------- */
    'new-wardrobe-outfit': async () => openWardrobeOutfitForm(),
    'edit-wardrobe-outfit': async () => openWardrobeOutfitForm(id),
    'del-wardrobe-outfit': async () => {
      if (!confirm('确定删除这套搭配？三件套里的衣物不受影响。')) return;
      return guard(async () => {
        await API.deleteWardrobeOutfit(id);
        closeModal();
        await refreshWardrobe();
        toast('已删除', 'success');
      });
    },
  };
}
