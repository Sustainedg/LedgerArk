/* ============================================================
 * 模态表单：资产（新增 / 编辑）与资产分类（新增 / 编辑）。
 *
 * 🚨 这些表单**只打资产接口**：购入价 `price` 是「当初花了多少钱」这个资产属性，
 *    保存后不会生成流水、不动任何账户余额。想记一笔支出请去流水页 —— 两件事
 *    刻意不联动（与电子衣柜同一条纪律）。
 *
 * ── 表单长这样（2026-10-09 精简过一轮，之后又陆续调整）───────
 *
 *   ① **常用快捷项**（购入价 / 存放位置 / 车牌号）仍然**没有输入入口**，所以保存时
 *      **绝不能把它们放进 payload**：PATCH 是 `exclude_unset` 语义（`core/deps.py`），
 *      不传的键保持原样，传 `null`/`""` 则是「清空」。发过去就等于「编辑一下备注
 *      顺手把购入价抹了」，那是不可逆的数据丢失。
 *      ⚠️ **`status` 是例外**：2026-10-09 下半场按用户要求把状态下拉**加回**了名称
 *      与分类之间（它是「在用 / 闲置 / 已处置」这种一眼就要改的属性，藏在别处
 *      等于没有）。它现在有入口，所以**必须**跟着 payload 发。
 *   ② **照片 / 保单 / 合同**：整块相册墙（分组 / 拖拽 / 临时 id 归位）不再在弹窗里 ——
 *      上传入口在**资产详情页的「附件」标签**（`views/asset-detail.js`
 *      + `ui/gallery.js::mountGallery`）。别把它补回这里：弹窗有「保存」这一步，
 *      而详情页没有，两处删除 / 建组的时机**不一样**。
 *   ③ 「字段名随便起…」那段说明：控件本身就写着「字段名 / 类型」，再说一遍
 *      只是把弹窗往下撑一屏。
 *
 *  剩下的版式诉求：**名称最宽、分类最窄**。分类必填但用得少（都是「房产 / 汽车 /
 *  数码」这种两三个字），名称才是要长到能看清的一栏；状态那栏只放「在用」两个字，
 *  再宽就是浪费。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { ASSETS } from '../core/store.js';
import { createCombo } from '../ui/combo.js';
import { mountCustomFields } from './asset-fields.js';
/* 🚨 **本文件不许 import `../views/`**（2026-10-10 修掉的三条反向依赖）。
   分层是 `views/ → forms/ → ui/ → core/` 单向依赖，表单是**下层** ——
   反过来 import 就成了「下层依赖上层」，与 `forms/asset-rule.js` 那条
   「不许 import views/，要刷新由调用方把回调传进来」是同一条纪律（那边早就是这么写的）。

   保存后要刷哪一页，**由调用方（`actions/assets.js`）通过 `onSaved` 传进来**：
   表单本身不该知道界面上还有资产列表页、详情页、设置子页这三处。 */

/* ============================================================
 * 资产表单
 * ============================================================ */

/* ------------------------------------------------------------
 * 状态下拉
 * ------------------------------------------------------------
 * 字典来自 `GET /api/assets` 的 `statuses`（后端 `modules/assets/domain/catalog.py`
 * 是唯一真相：in_use 在用 / idle 闲置 / disposed 已处置）。
 * ⚠️ 字典还没取到时用一份同值的兜底，而不是渲染一个**空下拉** —— 空下拉会让用户
 *    以为「这件资产不能有状态」，而实际只是快照还没到。
 */
function statusOptionsHTML(selected) {
  const rows = (ASSETS.statuses && ASSETS.statuses.length)
    ? ASSETS.statuses
    : [{ value: 'in_use', label: '在用' }, { value: 'idle', label: '闲置' }, { value: 'disposed', label: '已处置' }];
  const cur = selected || 'in_use';
  return rows
    .map(s => `<option value="${escapeHtml(s.value)}"${cur === s.value ? ' selected' : ''}>${escapeHtml(s.label)}</option>`)
    .join('');
}

export function openAssetItemForm(id, { onSaved } = {}) {
  const data = ASSETS || {};
  const item = id ? (data.items || []).find(x => x.id === id) : null;
  const cats = (data.categories || []);

  const d = item ? { ...item } : {
    name: '', categoryId: (cats[0] || {}).id || '',
    acquiredAt: null, note: '', status: 'in_use',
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
    /* 附件墙拿掉之后弹窗已经不高了，但**还要留宽**：第一行是「名称 / 分类 /
       购入日期」并排，宽度全靠这里 —— 名称要长、分类要短，640px 的默认弹窗
       分不出这个比例（名称只剩 200 出头）。 */
    large: true,
    body: `
      <div class="asset-form">
        <div class="asset-form-row">
          <div class="field asset-form-name">
            <label>名称</label>
            <input class="input asset-name" id="ai-name" value="${escapeHtml(d.name)}"
              placeholder="如：丰田凯美瑞 / 自住房 / 相机">
          </div>
          <div class="field asset-form-status">
            <label>状态</label>
            <select class="select" id="ai-status">${statusOptionsHTML(d.status)}</select>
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

        <div class="field" id="ai-fields-box">
          <label>自定义字段</label>
          <div class="af-bar">
            <button type="button" class="btn af-add" data-af-add>+ 添加字段</button>
          </div>
          <div class="af-rows" id="ai-fields"></div>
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
               此时**不**立刻建分类：保存时据此判断「要新建」，立刻建的话，
               用户取消弹窗就会在分类目录里留一个没人用的空壳。 */
            catBox.pickedId = it.__new ? '' : (it.id || '');
            catBox.pickedName = it.name;
          },
          clearOnPick: false,
        });
      }

      const collectFields = mountCustomFields($('#ai-fields-box', modal), { item });
      mountItemSave(item, catBox, collectFields, onSaved);
    },
  });
}

function mountItemSave(item, catBox, collectFields, onSaved) {
  const save = $('#ai-save');
  if (!save) return;
  save.addEventListener('click', async () => {
    const f = collectFields ? collectFields() : { custom: {} };
    /* 🚨 这里**只列表单上有的字段**。`price / location / identifier` 已经没有输入
       入口了，但它们仍有历史值且仍被 KPI / 卡片读着 —— 一旦把它们塞进 payload，
       PATCH 会当成「用户要清空」而真的抹掉。PATCH 不传的键 = 保持原样
       （`core/deps.py` 的 `exclude_unset`）。
       ⚠️ `status` 反过来：它**有**下拉，所以必须发 —— 不发的话用户改了状态却存不上。 */
    const v = {
      name: $('#ai-name').value.trim(),
      status: ($('#ai-status') || {}).value || 'in_use',
      acquiredAt: $('#ai-acquired').value || null,   // 空串 = 清空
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

      if (item) await API.updateAssetItem(item.id, v);
      else await API.createAssetItem(v);

      closeModal();
      /* 🚨 刷新**当前所在的那一页**，别只刷列表 —— 但「是哪一页」由调用方决定：
         「编辑」既能从资产列表进、也能从资产详情页进，而 `refreshAssets()` 重画的
         `#assets-content` 锚点**只在列表页存在** —— 从详情页改完自定义字段
         （或状态 / 备注），页面纹丝不动，得手动刷新才能看到（实测）。
         判据（`ASSET_CTX.assetId` 是否为空）在 `actions/assets.js` 里，
         它是调用方、可以 import 视图；本文件在 `forms/` 下，import `views/` 就是反向依赖。 */
      if (onSaved) await onSaved();
      toast(item ? '已更新' : '已新增', 'success');
    } catch (err) { handleError(err); }
  });
}

/* ============================================================
 * 分类表单
 * ============================================================ */
export function openAssetCategoryForm(id, { onSaved } = {}) {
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
        /* `onSaved` 由调用方给（见文件头「不许 import views/」那段）——
           分类只在**设置子页**里管理，所以刷的是 `refreshAssetAdmin()`。 */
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
          /* 分类只在**设置页**里管理（资产页不再有分类标签），所以走那边的刷新 ——
             `refreshAssets()` 只重画资产页的 `#assets-content`，在设置页等于没刷新。
             传哪个刷新函数由 `actions/assets.js` 决定（它能 import 视图，本文件不能）。 */
          if (onSaved) await onSaved();
          toast(cat ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}