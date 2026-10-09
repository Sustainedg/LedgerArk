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
 *    · **第一行只有三样**：名称 / 分类 / 购入日期。分类是一个**可输入新建**的
 *      选项框（`ui/combo.js`，与「记一笔」的交易对象同一个组件）—— 后端必填它
 *      删不掉，但「我家有哪些东西要分类」本来就是边登记边长出来的，让用户为了
 *      记一件东西先去「分类管理」另开一页建一轮，是把顺序要求反了。
 *    · **自定义字段**（`./asset-fields.js`）：原先那个需要点开才能看见的「更多信息」
 *      折叠区**删掉了** —— 藏起来的东西等于没有。现在字段名由用户当场起，想加就加。
 *      购入价 / 状态 / 存放位置 / 车牌号 做成**常用快捷项**：一键加一行，但值仍然
 *      写进后端的结构化列，所以 KPI 合计、状态筛选、卡片上的 📍🔖 都不会退化。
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
import { createCombo } from '../ui/combo.js';
import { mountGallery } from '../ui/gallery.js';
import { mountCustomFields } from './asset-fields.js';
import { refreshAssets } from '../views/assets.js';

/* ============================================================
 * 资产表单
 * ============================================================ */
export function openAssetItemForm(id) {
  const data = ASSETS || {};
  const item = id ? (data.items || []).find(x => x.id === id) : null;
  const cats = (data.categories || []);
  const statuses = data.statuses || [];

  const d = item ? { ...item } : {
    name: '', categoryId: (cats[0] || {}).id || '', status: 'in_use',
    acquiredAt: null, price: null, location: '', identifier: '', note: '',
  };
  /* 分类是一个**可输入新建**的选项框（`ui/combo.js`，与「记一笔」的交易对象 /
     标签同一个组件）：既能从既有分类里挑，也能敲一个库里没有的名字当场新建。
     之前是一排只能点的药丸 —— 分类是必填项、用户必须先有分类才能登记资产，
     而「我家有哪些东西要分类」本来就是边登记边长出来的，让用户为了记一件东西
     先去「分类管理」建一轮，是把顺序要求反了。

     ⚠️ 新建**不在选中时立刻建**：combo 只管交互不管落库。真正 `createAssetCategory`
     放在保存资产之前（`mountItemSave`）—— 这样「资产 + 它的分类」要么都建成、
     要么都不建成，中途取消不会在分类目录里留一个没人用的空壳。 */
  const catName = (cats.find(c => c.id === d.categoryId) || {}).name || '';

  openModal({
    title: item ? '编辑资产' : '新增资产',
    large: true,
    body: `
      <div class="asset-form">
        <div class="asset-form-row">
          <div class="field asset-form-name">
            <label>名称</label>
            <input class="input asset-name" id="ai-name" value="${escapeHtml(d.name)}"
              placeholder="如：丰田凯美瑞 / 自住房 / 相机">
          </div>
          <div class="field asset-form-cat">
            <label>分类 <span class="muted small">可输入新名字直接建</span></label>
            <div class="combo">
              <input class="input" id="ai-cat" value="${escapeHtml(catName)}"
                placeholder="如 房产 / 汽车" autocomplete="off" maxlength="32">
              <div class="combo-panel" id="ai-cat-panel" hidden></div>
            </div>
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

        <div class="field" id="ai-fields-box">
          <label>自定义字段</label>
          <div class="af-bar">
            <button type="button" class="btn af-add" data-af-add>+ 添加字段</button>
            <span class="af-quick">
              常用：
              <button type="button" class="af-chip" data-af-quick="price">购入价</button>
              <button type="button" class="af-chip" data-af-quick="status">状态</button>
              <button type="button" class="af-chip" data-af-quick="location">存放位置</button>
              <button type="button" class="af-chip" data-af-quick="identifier">车牌号 / 唯一标识</button>
            </span>
          </div>
          <div class="af-rows" id="ai-fields"></div>
          <div class="muted small" style="margin-top:4px">
            字段名随便起（品牌 / 车牌号 / 保险到期日 / 产权证号…），值按类型填。留空不保存。
          </div>
        </div>

        <div class="field">
          <label>备注</label>
          <textarea class="input" id="ai-note" rows="2" placeholder="选填"
            style="resize:vertical">${escapeHtml(d.note || '')}</textarea>
        </div>

      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="ai-save">保存</button>`,
    onMount(modal) {
      const nameEl = $('#ai-name', modal);
      if (nameEl) nameEl.focus();

      /* 分类选项框：既选既建。
         `pickedId` = 选中的**已有**分类；`pickedName` = 它显示在输入框里的名字。
         两者一起交给保存逻辑 —— 只看输入框文字没法区分「选中了房产」和
         「敲了房产两个字」，得记住「选中时那个名字」才能判断输入框被改过没有。 */
      const catBox = { pickedId: d.categoryId || '', pickedName: catName };
      const catInput = $('#ai-cat', modal);
      if (catInput) {
        createCombo({
          input: catInput,
          list: $('#ai-cat-panel', modal),
          getItems: () => cats.map(c => ({
            id: c.id, name: c.name, color: c.color,
            picked: c.id === catBox.pickedId,
            hint: c.usageCount ? `${c.usageCount} 件` : '',
          })),
          onPick: (it) => {
            /* `__new` = 库里没有这个名字，combo 给的是「新建 xxx」那条。
               此时**不**清空 pickedId 之外的东西：先把选中态清空，保存时
               才据此判断「要新建」。立刻建分类的话，用户取消弹窗就会在
               分类目录里留一个没人用的空壳。 */
            catBox.pickedId = it.__new ? '' : (it.id || '');
            catBox.pickedName = it.name;
          },
          clearOnPick: false,
        });
      }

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
      const collectFields = mountCustomFields($('#ai-fields-box', modal), { item, statuses });
      mountItemSave(item, galHost, catBox, collectFields);
    },
  });
}

/** 读相册墙的实时状态（它可能比弹窗晚一步挂上/重建过）。 */
const galleryOf = host => (host && host._gallery) || null;

function mountItemSave(item, galHost, catBox, collectFields) {
  const save = $('#ai-save');
  if (!save) return;
  save.addEventListener('click', async () => {
    /* 自定义字段区里那几行：四个「常用」快捷项的值分流回结构化列，
       其余的进 customFields（JSON）。所以这一行既是数据源，也是「用户到底
       填了什么」的唯一真相 —— 后面不再单独读 #ai-price 之类的节点。 */
    const f = collectFields ? collectFields() : { price: null, status: 'in_use', location: '', identifier: '', custom: {} };
    const v = {
      name: $('#ai-name').value.trim(),
      acquiredAt: $('#ai-acquired').value || null,
      // 空串 / null = 清空（PATCH 的「我要把它去掉」语义，后端把 null 归零）
      price: f.price,
      status: f.status,
      location: f.location,
      identifier: f.identifier,
      customFields: f.custom,
      note: $('#ai-note').value,
    };
    if (!v.name) return toast('请填写名称', 'error');

    /* 分类：既可能「选中了已有的」，也可能「敲了个新名字」。
       判据是**输入框文字 vs 选中时那个名字** —— 只看输入框没法区分
       「选了房产」和「自己敲了房产」。两者不一致 ⇒ 用户要新建。 */
    const typed = ($('#ai-cat') ? $('#ai-cat').value : '').trim();
    if (!typed) return toast('请选择或输入一个分类', 'error');
    const wantNew = !catBox.pickedId || typed !== catBox.pickedName;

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
      /* ⚠️ 分类必须**先建后存**：categoryId 是必填外键，拿不到新分类的 id 就没法存资产。
         把这一步放在 try 里、紧贴保存 —— 中途失败（重名 / 网络）时资产还没建，
         不会留下「有资产但分类是空的」这种半截数据。 */
      if (wantNew) {
        const created = await API.createAssetCategory({ name: typed });
        v.categoryId = created.id;
      } else {
        v.categoryId = catBox.pickedId;
      }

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
