/* ============================================================
 * 模态表单：资产（新增 / 编辑）与资产分类（新增 / 编辑）。
 *
 * 🚨 这些表单**只打资产接口**：购入价 `price` 是「当初花了多少钱」这个资产属性，
 *    保存后不会生成流水、不动任何账户余额。想记一笔支出请去流水页 —— 两件事
 *    刻意不联动（与电子衣柜同一条纪律）。
 *
 * ── 新增资产为什么长这样 ──────────────────────────────────
 *  登记一件资产时，**最有价值的信息是那些凭证**（发票、保单、合同、产权证、
 *  实物照片）。而凭证**天然带类别**：一套房子有合同、有发票、有产权证，
 *  每类还不止一份（合同 = 正本 + 补充协议）。所以附件区是**两层**的：
 *
 *      资产（房产）
 *       └─ 📄 合同 (2)   正本.pdf / 补充协议.pdf
 *       └─ 🧾 发票 (3)   首付 / 尾款 / 按揭
 *       └─ 📎 未分类 (0)
 *
 *  「附件类型」**完全由用户当场自建**（名字 + 一个 emoji），不设枚举、不预设
 *  合同/发票/保单 —— 每个人的家当要的材料都不一样，写死几个迟早不够用。
 *
 *    · **附件是主角**：整面相册墙放在中间，拖进来就传，不限格式不限数量，
 *      拖到哪个类型下就归哪一类（图片出缩略图、PDF/合同出类型徽标）。
 *    · **文字能少就少**：默认只留「名称 / 购入日期 / 备注」三个输入框。
 *      分类改成一行**点选药丸**（不是文字输入，且后端必填，不能没有），
 *      状态 / 购入价 / 位置 / 标识折进「更多信息」，默认收起。
 *
 *  附件走**既有附件机制**（`refType='asset'`），与衣柜 / 待办表单同一套流程 ——
 *  选文件立即上传，新建时挂到临时 `temp_xxx`，保存成功后 `rebind` 归位到真实 id；
 *  分组同理：新建时先用**临时键**当 `albumId`，保存成功后靠 `albumMap`
 *  一次映射到真实分组 id（详见 `modules/assets/services/albums.py`）。
 *  后端按 `storage.engine` 把文件落到云存储默认路径下的「资产管理」目录。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { ASSETS } from '../core/store.js';
import { mountGallery } from '../ui/gallery.js';
import { refreshAssets } from '../views/assets.js';

/** 状态字典的兜底 —— 与后端 `modules/assets/domain/catalog.py` 保持一致。
 *  正常情况下用的是 `GET /api/assets` 下发的 `statuses`，
 *  这个只在极端情况（字典没下来）兜一把，避免下拉是空的。 */
const FALLBACK_STATUSES = [
  { value: 'in_use', label: '在用' },
  { value: 'idle', label: '闲置' },
  { value: 'disposed', label: '已处置' },
];

const opts = (list, cur) => (list || [])
  .map(o => `<option value="${o.value}" ${o.value === cur ? 'selected' : ''}>${escapeHtml(o.label)}</option>`)
  .join('');

/* ============================================================
 * 资产表单
 * ============================================================ */
export function openAssetItemForm(id) {
  const data = ASSETS || {};
  const item = id ? (data.items || []).find(x => x.id === id) : null;
  const cats = (data.categories || []);
  const statuses = (data.statuses && data.statuses.length) ? data.statuses : FALLBACK_STATUSES;

  const d = item ? { ...item } : {
    name: '', categoryId: (cats[0] || {}).id || '', status: 'in_use',
    acquiredAt: null, price: null, location: '', identifier: '', note: '',
  };
  const hasPrice = d.priceMinor || d.price;
  const priceStr = hasPrice ? String(d.price ?? '') : '';

  /* 分类是一排药丸而不是 <select>：它是必填项，删不掉；但「选一个」不该
     占据一个输入框的位置 —— 点一下比开下拉再点一下快。 */
  const catChips = cats.length
    ? cats.map(c => `<button type="button" class="gal-chip ${c.id === d.categoryId ? 'on' : ''}"
        data-cat="${c.id}">${escapeHtml((c.icon || '📦') + ' ' + c.name)}</button>`).join('')
    : '<span class="muted small">还没有分类 —— 请先到「分类管理」建一个。</span>';

  /* 折叠区标题上的计数：编辑一件已有位置 / 标识的资产时，那两项藏在折叠里，
     没人记得自己填过。写个「已填 2 项」在标题上，一眼知道里面不是空的。 */
  const extraFilled = ['status', 'price', 'location', 'identifier']
    .filter(k => (k === 'status' ? d.status && d.status !== 'in_use' : d[k] !== '' && d[k] !== null && d[k] !== undefined)).length;

  openModal({
    title: item ? '编辑资产' : '新增资产',
    large: true,
    body: `
      <div class="asset-form">
        <div class="field">
          <label>名称</label>
          <input class="input asset-name" id="ai-name" value="${escapeHtml(d.name)}"
            placeholder="如：丰田凯美瑞 / 自住房 / 相机">
        </div>

        <div class="asset-form-row">
          <div class="asset-form-cats">
            <label class="asset-form-k">分类</label>
            <div class="asset-chips" id="ai-cats">${catChips}</div>
          </div>
          <div class="field asset-form-date">
            <label>购入日期</label>
            <input class="input" type="date" id="ai-acquired" value="${d.acquiredAt || ''}">
          </div>
        </div>

        <div class="field">
          <label>照片 / 保单 / 合同</label>
          <div id="ai-gallery"></div>
        </div>

        <div class="field">
          <label>备注</label>
          <textarea class="input" id="ai-note" rows="2" placeholder="选填"
            style="resize:vertical">${escapeHtml(d.note || '')}</textarea>
        </div>

        <details class="fold" id="ai-fold">
          <summary>更多信息${extraFilled ? `（已填 ${extraFilled} 项）` : ''}</summary>
          <div class="grid grid-2" style="margin-top:10px">
            <div class="field"><label>状态</label>
              <select class="select" id="ai-status">${opts(statuses, d.status)}</select></div>
            <div class="field"><label>购入价（元）</label>
              <input class="input num" type="number" step="0.01" min="0" id="ai-price"
                value="${escapeHtml(priceStr)}" placeholder="选填">
              <div class="muted small" style="margin-top:4px">只作资产展示，不会生成流水，也不进任何账面口径。</div>
            </div>
            <div class="field"><label>存放位置</label>
              <input class="input" id="ai-location" value="${escapeHtml(d.location)}" placeholder="如：家里 / 车库 / 老家"></div>
            <div class="field"><label>唯一标识</label>
              <input class="input" id="ai-identifier" value="${escapeHtml(d.identifier)}" placeholder="如：车牌号 / 序列号 / 产权证号"></div>
          </div>
        </details>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="ai-save">保存</button>`,
    onMount(modal) {
      const nameEl = $('#ai-name', modal);
      if (nameEl) nameEl.focus();

      /* 分类药丸：单选，改 `on` 类即可（不存在「未选中」态 —— 默认已选中第一个）。 */
      const chips = $('#ai-cats', modal);
      if (chips) chips.addEventListener('click', e => {
        const b = e.target.closest('[data-cat]');
        if (!b) return;
        chips.querySelectorAll('[data-cat]').forEach(x => x.classList.toggle('on', x === b));
      });

      const galHost = $('#ai-gallery', modal);
      /* 编辑态：分组已经存在，先拉回来（连同各自的附件数）。
         新建态：分组为空数组，用户在弹窗里现建 —— 它们只存在于前端内存，
         保存时随资产一起提交（见 `mountItemSave`）。 */
      if (item) {
        API.assetAlbums(item.id)
          .then(list => mountGallery(galHost, { refType: 'asset', refId: item.id, albums: list || [] }))
          .catch(err => { mountGallery(galHost, { refType: 'asset', refId: item.id }); handleError(err); });
      } else {
        mountGallery(galHost, { refType: 'asset', refId: undefined, albums: [] });
      }
      /* 分组是**异步**拉回来的，而保存按钮可能先被点。`mountGallery` 每次都把状态
         写在 `host._gallery` 上，所以保存时现取即可（见 `galleryOf`）——
         拉到之前就点保存，等于「这次不建分组」，不会崩。 */
      mountItemSave(item, galHost);
    },
  });
}

/** 读相册墙的实时状态（它可能比弹窗晚一步挂上/重建过）。 */
const galleryOf = host => (host && host._gallery) || null;

function mountItemSave(item, galHost) {
  const save = $('#ai-save');
  if (!save) return;
  save.addEventListener('click', async () => {
    const rawPrice = $('#ai-price').value.trim();
    const v = {
      name: $('#ai-name').value.trim(),
      categoryId: (($('#ai-cats .gal-chip.on') || {}).dataset || {}).cat || '',
      status: $('#ai-status').value,
      acquiredAt: $('#ai-acquired').value || null,
      // 空串 = 清空购入价（PATCH 的「我要把它去掉」语义，后端把 null 归零）
      price: rawPrice === '' ? null : rawPrice,
      location: $('#ai-location').value.trim(),
      identifier: $('#ai-identifier').value.trim(),
      note: $('#ai-note').value,
    };
    if (!v.name) return toast('请填写名称', 'error');
    if (!v.categoryId) return toast('请先选择分类', 'error');

    const gal = galleryOf(galHost);
    /* 没等传完就点保存：正在传的那几个就到此为止，别让它们悄悄变成云盘里的孤儿。 */
    if (gal && gal.uploading.length) {
      toast(`还有 ${gal.uploading.length} 个附件在传，本次不再等待`, 'error');
      gal.uploading.forEach(u => u.controller.abort());
    }

    /* 新建态：分组随资产**一次请求**建好（带 tmpKey）。不能先建空资产再补 ——
       那会让用户看见一件没名字的资产，或者先建再删。 */
    if (!item && gal && gal.albums.length) {
      v.albums = gal.albums.map(a => ({ name: a.name, icon: a.icon, sort: a.sort, tmpKey: a.key }));
    }

    try {
      let saved;
      if (item) {
        saved = await API.updateAssetItem(item.id, v);
      } else {
        saved = await API.createAssetItem(v);
        /* 附件挂的是临时 refId、临时分组键，保存后**一次调用**同时归位。
           后端返回的 albums 里带 tmpKey -> 真实分组 id 的对应关系。 */
        const albumMap = {};
        ((saved && saved.albums) || []).forEach(a => { if (a.tmpKey) albumMap[a.tmpKey] = a.id; });
        /* 🚨 `albumAssign` 不能省：新建时用户可以在弹窗里**拖动附件换组**，
           而那时资产还不存在、换组打不了 API，改动只在前端内存里。
           只给 albumMap 的话，后端会按库里**上传时**存的 album_id 去映射，
           那张被拖动的附件会被悄悄映射回旧分组 —— 用户的拖拽凭空消失。 */
        const albumAssign = {};
        ((gal && gal.current) || []).forEach(a => {
          /* ⚠️ 这里必须换成**真实分组 id**，不能把 `a.albumId` 原样送出去：
             新建态它是 `t1_x` 这种**临时键**，后端会照单存下，而列表是按真实
             `alb_xxx` 分区渲染的 —— 结果就是所有附件都「匹配不上分组」，
             齐刷刷掉进未分类。经 `albumMap` 换一道才是对的。 */
          const k = a.albumId;
          albumAssign[a.id] = (k && albumMap[k]) ? albumMap[k] : null;
        });
        if (gal && gal.current.length > 0) {
          try { await API.attachmentRebind('asset', gal.tempRefId, saved.id, albumMap, albumAssign); }
          catch { toast('附件归位失败，可在云盘里手动处理', 'error'); }
        }
      }
      if (gal) {
        /* 打标：保存成功之后弹窗的关闭**不能**再触发「清掉临时附件」，
           那时附件已经归位到真实 id 了，删掉就是删掉刚存好的东西。 */
        gal.saved = true;
        for (const aid of gal.removedIds) {
          try { await API.attachmentDelete(aid); } catch { /* 附件删不掉不该挡住保存 */ }
        }
      }
      closeModal();
      await refreshAssets();
      toast(item ? '已更新' : '已新增', 'success');
    } catch (err) { handleError(err); }
  });
}

/* ============================================================
 * 分类表单
 * ============================================================ */
export function openAssetCategoryForm(id) {
  const cat = id ? ((ASSETS || {}).categories || []).find(c => c.id === id) : null;
  const d = cat ? { ...cat } : { name: '', icon: '📦', color: '#737b95', sort: 70 };

  openModal({
    title: cat ? '编辑分类' : '新增分类',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label>
          <input class="input" id="ac-name" value="${escapeHtml(d.name)}" placeholder="如：乐器 / 手表"></div>
        <div class="field"><label>图标（一个 emoji）</label>
          <input class="input" id="ac-icon" value="${escapeHtml(d.icon || '📦')}" placeholder="📦" maxlength="4"></div>
        <div class="field"><label>排序</label>
          <input class="input num" type="number" id="ac-sort" value="${num(d.sort)}">
          <div class="muted small" style="margin-top:4px">越小越靠前（默认分类按 房产 10 → 其他 60）。</div>
        </div>
        <div class="field"><label>颜色</label>
          <input class="input" type="color" id="ac-color" value="${escapeHtml(d.color || '#737b95')}" style="height:38px;padding:2px"></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="ac-save">保存</button>`,
    onMount() {
      $('#ac-save').addEventListener('click', async () => {
        const v = {
          name: $('#ac-name').value.trim(),
          icon: $('#ac-icon').value.trim() || '📦',
          color: $('#ac-color').value,
          sort: num($('#ac-sort').value),
        };
        if (!v.name) return toast('请填写分类名', 'error');
        try {
          if (cat) await API.updateAssetCategory(cat.id, v);
          else await API.createAssetCategory(v);
          closeModal();
          await refreshAssets();
          toast(cat ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}
