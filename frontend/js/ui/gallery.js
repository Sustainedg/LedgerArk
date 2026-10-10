/* ============================================================
 * 通用「相册墙」：把附件当相册来管 —— **分组（相簿）+ 网格**两层。
 *
 * 为什么是两层
 * ------------
 * 登记一件资产时最有价值的信息是那些凭证，而凭证**天然带类别**：
 * 一套房子有合同、有发票、有产权证、有保修单，每类还不止一份
 * （合同 = 正本 + 补充协议，保单 = 主险 + 附加险）。把几十个文件平铺在一面墙上，
 * 扫一眼既看不出「有哪些材料、齐不齐」，也分不清「哪份是合同哪份是发票」。
 *
 * 所以这里做成「相簿」而不是「一排水龙头」：
 *
 *     资产（房产）
 *      └─ 📄 合同 (2)      正本.pdf / 补充协议.pdf
 *      └─ 🧾 发票 (3)      首付.pdf / 尾款.pdf / 按揭.pdf
 *      └─ 📋 产权证 (1)    不动产权.pdf
 *      └─ 📎 未分类 (0)    ← 空的时候整块不显示（见纪律 1 例外）
 *
 * 四条纪律：
 *  1. **类型完全自定义**：合同 / 发票 / 保单 / 保修单 / 完税证明… 名字和图标
 *     都由用户当场定，**不设枚举**。空分组也留着（「我建好了类型，还没传」），
 *     过滤掉空分组只会让人以为没建成功。
 *     ⚠️ 例外：「未分类」是兜底桶不是用户建的类型，空了就整个藏起来，
 *     不占一屏；一旦有附件（含删分组回落、上传中）立刻出现。
 *  2. **分组只影响「显示成什么」，不影响能不能传**：不限格式、不限数量、
 *     不设 accept。拖到「未分类」也照样传。
 *  3. **选文件即传、存临时 refId**，新建时还多存一层**临时分组键**（t1/t2…），
 *     保存成功后由调用方用一次 rebind 同时归位资产与分组（见 `rebind_attachments`）。
 *  4. **缩略图必须带 Authorization 头**取回再转 blob URL ——
 *     `/api/attachments/{id}/view` 要鉴权，直接塞进 `<img src>` 会 401。
 * ============================================================ */
import { API } from '../core/api.js';
import { getToken } from '../core/auth.js';
import { $, $$, escapeHtml } from '../core/dom.js';
import { compressImage } from '../core/image.js';
import { handleError, toast } from '../core/notify.js';

/* ------------------------------------------------------------
 * 文件类型 → 显示形态
 * ------------------------------------------------------------ */

/** 图片扩展名：部分系统对 .heic/.avif 只给 `application/octet-stream`，
 *  mime 判不出来时靠这张表兜底 —— 别把照片错认成「文件卡片」。 */
const IMAGE_EXT = new Set(['jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'heic', 'heif', 'avif']);

/** 非图片类型徽标。**刻意只做「看起来像什么」，不做白名单校验** ——
 *  表里没有的类型落到最后那个 📎 分支，照样能传。 */
const FILE_KINDS = [
  { ext: ['pdf'], icon: '📕', label: 'PDF' },
  { ext: ['doc', 'docx', 'rtf'], icon: '📘', label: 'DOC' },
  { ext: ['xls', 'xlsx', 'csv'], icon: '📗', label: 'XLS' },
  { ext: ['ppt', 'pptx'], icon: '📙', label: 'PPT' },
  { ext: ['txt', 'md', 'log'], icon: '📄', label: 'TXT' },
  { ext: ['zip', 'rar', '7z', 'tar', 'gz'], icon: '🗜️', label: 'ZIP' },
  { ext: ['mp4', 'mov', 'avi', 'mkv', 'webm', 'm4v'], icon: '🎬', label: '视频' },
  { ext: ['mp3', 'wav', 'm4a', 'aac', 'flac'], icon: '🎵', label: '音频' },
  { ext: ['json', 'xml', 'yml', 'yaml'], icon: '🧾', label: 'DATA' },
];

/** 新建分组时给的默认图标 */
const DEFAULT_ALBUM_ICON = '📁';
/** 未分类分组的固定 key —— 空串表示「没有分组」，不能与其他 key 混淆 */
const UNGROUPED = '';

const extOf = name => String(name || '').split('.').pop().toLowerCase();

/** 这份附件是不是图片？** mime 优先，判不出来再按扩展名兜底。 */
export function isImageFile(att) {
  const mime = String(att?.mimeType || '').toLowerCase();
  if (mime.startsWith('image/')) return true;
  if (mime && mime !== 'application/octet-stream') return false;
  return IMAGE_EXT.has(extOf(att?.fileName));
}

/** 「1.2 MB」——0 / 缺失返回空串，让格子只显示文件名。 */
export function fmtSize(bytes) {
  const n = Number(bytes) || 0;
  if (n <= 0) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/** 非图片的占位面：类型徽标 + 文件名后缀（后缀认不出就只留图标）。 */
function fileFace(att) {
  const ext = extOf(att.fileName);
  const kind = FILE_KINDS.find(k => k.ext.includes(ext));
  if (kind) return `<span class="gal-face gal-badge">${kind.icon}<em>${kind.label}</em></span>`;
  const tag = (ext || 'FILE').slice(0, 4).toUpperCase();
  return `<span class="gal-face gal-badge">📎<em>${escapeHtml(tag)}</em></span>`;
}

/* ------------------------------------------------------------
 * 缩略图缓存（带鉴权取回 -> blob URL）
 * ------------------------------------------------------------ */

/** attId -> blob URL。同一个附件在表单 / 列表 / 灯箱里共用一份，
 *  所以点开大图时**秒出**，不用再拉一次。 */
let _thumbCache = new Map();

export async function attachmentThumbUrl(attId) {
  if (_thumbCache.has(attId)) return _thumbCache.get(attId);
  try {
    const resp = await fetch(API.attachmentViewUrl(attId), {
      headers: { 'Authorization': 'Bearer ' + getToken() },
      redirect: 'follow',
    });
    if (!resp.ok) return null;
    const url = URL.createObjectURL(await resp.blob());
    _thumbCache.set(attId, url);
    return url;
  } catch {
    return null;   // 读不到就显示占位，绝不挡住整面墙渲染
  }
}

/** 列表重画前清缓存并 revoke 旧的 blob URL，避免内存泄漏。 */
export function clearAttachmentThumbs() {
  for (const url of _thumbCache.values()) {
    try { URL.revokeObjectURL(url); } catch { /* ignore */ }
  }
  _thumbCache = new Map();
}

/** 把 `[data-gal-thumb]` 占位逐个换成真图。
 *
 *  ⚠️ `:not(.loaded)` 不是省事，是**必须**：已经拿到图的格子若被重画一次，
 *     `<img>` 就得重新解码一遍 —— 上传十几个文件时（每传完一个就重排一次）
 *     整面墙会闪个不停。`.failed` 同理，避免一张读不出来的图被反复重试。 */
async function fillThumbs(root) {
  await Promise.all($$('[data-gal-thumb]:not(.loaded):not(.failed)', root).map(async cell => {
    const id = cell.dataset.galThumb;
    const url = await attachmentThumbUrl(id);
    if (!cell.isConnected) return;      // 期间可能已经被移除 / 弹窗关了
    if (url) {
      cell.innerHTML = `<img src="${url}" alt="">`;
      cell.classList.add('loaded');
    } else {
      cell.innerHTML = '<span class="gal-nope">无法预览</span>';
      cell.classList.add('failed');
    }
  }));
}

/* ------------------------------------------------------------
 * 大图预览
 * ------------------------------------------------------------ */

/** 单张附件的查看：图片进灯箱，别的类型新窗口下载 / 预览。
 *  ⚠️ 灯箱**不能**用 `openModal()` —— 它会重写 `#modal-root` 的 innerHTML，
 *     把正开着的新增资产弹窗一起销毁。这里自己往 body 挂一层，z-index 高过 modal。 */
export function openAttachment(att, siblings) {
  if (isImageFile(att)) return openLightbox(siblings && siblings.length ? siblings : [att], att.id);
  window.open(API.attachmentViewUrl(att.id), '_blank');
}

function openLightbox(atts, startId) {
  const imgs = atts.filter(isImageFile);
  if (!imgs.length) return;
  let i = Math.max(0, imgs.findIndex(a => a.id === startId));

  const layer = document.createElement('div');
  layer.className = 'lightbox';
  layer.innerHTML = `
    <button class="lb-x" data-lb-x title="关闭">✕</button>
    ${imgs.length > 1 ? '<button class="lb-nav lb-prev" data-lb-prev title="上一张">‹</button>' : ''}
    <figure class="lb-stage">
      <span class="lb-spinner" data-lb-spin></span>
      <img alt="" data-lb-img>
      <figcaption class="lb-cap" data-lb-cap></figcaption>
    </figure>
    ${imgs.length > 1 ? '<button class="lb-nav lb-next" data-lb-next title="下一张">›</button>' : ''}`;
  document.body.appendChild(layer);

  const img = $('[data-lb-img]', layer);
  const spin = $('[data-lb-spin]', layer);
  const cap = $('[data-lb-cap]', layer);
  let seq = 0;

  const paint = async () => {
    const att = imgs[i];
    const my = ++seq;
    img.removeAttribute('src');
    img.style.opacity = '0';
    spin.style.display = '';
    cap.textContent = `${att.fileName || ''}${fmtSize(att.sizeBytes) ? ' · ' + fmtSize(att.sizeBytes) : ''} · ${i + 1}/${imgs.length}`;
    const url = await attachmentThumbUrl(att.id);
    if (my !== seq || !layer.isConnected) return;    // 用户已经翻页 / 关掉了
    if (!url) { img.style.opacity = '0'; spin.style.display = 'none'; cap.textContent += ' · 读取失败'; return; }
    img.src = url;
    img.style.opacity = '1';
    spin.style.display = 'none';
  };

  const step = d => { i = (i + d + imgs.length) % imgs.length; paint(); };
  const close = () => {
    layer.remove();
    img.removeAttribute('src');
    document.removeEventListener('keydown', onKey);
  };
  function onKey(e) {
    if (e.key === 'Escape') close();
    else if (e.key === 'ArrowRight') step(1);
    else if (e.key === 'ArrowLeft') step(-1);
  }

  layer.addEventListener('click', e => {
    if (e.target.closest('[data-lb-x]')) return close();
    if (e.target.closest('[data-lb-prev]')) return step(-1);
    if (e.target.closest('[data-lb-next]')) return step(1);
    close();   // 点背景 / 图片本身 = 关闭
  });
  document.addEventListener('keydown', onKey);
  paint();
}

/* ------------------------------------------------------------
 * 上传前的图片压缩
 * ------------------------------------------------------------ */

/** 超过这个体积才压。手机随手拍的保单/合同扫描件动辄好几 MB，
 *  原图直传慢得让人以为卡死了；但扫描件本身常在 1MB 上下，
 *  阈值放太低会把人家清清楚楚的原件压糊 —— 所以只压「大到离谱」的。 */
const COMPRESS_OVER = 2.5 * 1024 * 1024;

/** dataURL -> File（`compressImage` 出的是 dataURL，上传接口要的是 File）。 */
function dataUrlToFile(dataUrl, name) {
  const [head, b64] = String(dataUrl).split(',');
  const mime = (head.match(/data:(.*?);/) || [])[1] || 'image/jpeg';
  const bin = atob(b64);
  const buf = new Uint8Array(bin.length);
  for (let k = 0; k < bin.length; k++) buf[k] = bin.charCodeAt(k);
  return new File([buf], name, { type: mime });
}

/** 图片且超标才压一遍。**压失败就原样上传** —— 绝不能因为压缩出不来
 *  就把用户刚选的照片丢掉，那比多等几秒糟糕得多。 */
async function prepareFile(file) {
  if (!isImageFile({ fileName: file.name, mimeType: file.type })) return file;
  if (file.size <= COMPRESS_OVER) return file;
  try {
    const dataUrl = await compressImage(file, 1600, 0.85);
    return dataUrlToFile(dataUrl, (file.name.replace(/\.[^.]+$/, '') || 'photo') + '.jpg');
  } catch {
    return file;
  }
}

/* ------------------------------------------------------------
 * 相册墙（可上传 · 带分组）
 * ------------------------------------------------------------ */

let _tmpSeq = 0;
/** 新建资产时分组还没有真实 id，先用临时键占位，保存后由 rebind 换成真 id。 */
function tmpKey() { return 't' + (++_tmpSeq) + '_' + Math.random().toString(36).slice(2, 6); }

/**
 * 挂载一面带分组的相册墙。
 *
 * @param {HTMLElement} host  容器（会被整块重画）
 * @param {object} opts
 * @param {string} opts.refType  业务实体类型（`asset` …）
 * @param {string} [opts.refId]  已有实体的 id；**新建时留空** —— 组件会用临时
 *                               `temp_xxx` 顶上，保存成功后由表单调 `rebind` 归位。
 *                               ⚠️ 它同时决定**分组的存法**：有 id = 编辑态
 *                               （分组增删改立刻打 API），无 id = 新建态
 *                               （分组只改内存，保存时随资产一起提交）。
 * @param {Array}  [opts.albums] 已有分组（编辑态从后端拉；新建态传空数组占位）
 * @param {Function} [opts.onChange] 分组或附件变化时的回调（保存逻辑用）
 * @returns {object|null} 状态对象，同时挂在 `host._gallery` 上
 */
export function mountGallery(host, { refType, refId, albums = [], onChange, coverId = null, onCover } = {}) {
  if (!host) return null;

  const isEdit = !!refId;
  const tempRefId = refId || ('temp_' + Math.random().toString(36).slice(2, 10));
  /** 分组统一形态：{ key, id, name, icon, sort }
   *  key —— 内部索引；新建态 = 临时键（上传时的 albumId），编辑态 = 真实 id。
   *  未分类固定用空串当 key。 */
  const st = {
    tempRefId,
    saved: false,
    isEdit,
    albums: (albums || []).map(a => ({ key: a.id || tmpKey(), id: a.id || null, name: a.name, icon: a.icon || DEFAULT_ALBUM_ICON, sort: a.sort || 0 })),
    current: [],
    removedIds: [],
    uploading: [],
    collapsed: new Set(),
    /* 封面（只有资产在用）：`coverId` 指向其中一条附件。传 `onCover` 才会出现
       「设为封面」的按钮 —— 别的宿主（未来若有）不传就没有这个概念。
       ⚠️ 指向一条**已被删除**的附件是允许的（删附件走核心层，它不认识资产表）：
       那种 id 在 `current` 里找不到，格子上不会出现封面角标，界面自然容错。 */
    coverId: coverId || null,
  };
  host._gallery = st;

  host.innerHTML = `
    <div class="gal">
      <div class="gal-bar">
        <div class="gal-bar-k">附件类型</div>
        <button type="button" class="btn gal-new-album" data-gal-new-album>+ 新建类型</button>
      </div>
      <div class="gal-newrow" data-gal-newrow hidden>
        <input class="input gal-newrow-in" data-gal-newname placeholder="类型名，如 合同 / 发票 / 保单" maxlength="32">
        <button class="btn primary" data-gal-newok>确定</button>
        <button class="btn" data-gal-newcancel>取消</button>
      </div>
      <div class="gal-list" data-gal-albums></div>
      <input type="file" multiple hidden data-gal-input>
      <div class="gal-stat muted small" data-gal-stat></div>
    </div>`;

  const listEl = $('[data-gal-albums]', host);
  const input = $('[data-gal-input]', host);
  const stat = $('[data-gal-stat]', host);
  const newrow = $('[data-gal-newrow]', host);

  /* ---------- 分组工具 ---------- */
  const albumByKey = key => st.albums.find(a => a.key === key) || null;
  /** 附件按分组归类：分组已删 / albumId 对不上的一律进「未分类」。 */
  const attsOf = key => st.current.filter(a => (a.albumId || UNGROUPED) === key);
  const upsOf = key => st.uploading.filter(u => u.albumKey === key);
  const notify = () => { if (onChange) onChange(st); };

  /** 编辑态落库；新建态只改内存（保存时随资产一起提交）。 */
  const persistAlbum = async (album, patch) => {
    Object.assign(album, patch);
    if (isEdit && album.id) {
      try { await API.updateAssetAlbum(album.id, { name: album.name, icon: album.icon, sort: album.sort }); }
      catch (err) { handleError(err); }
    }
    render();
    notify();
  };

  /* ---------- 渲染 ---------- */
  const cellMap = new Map();   // 附件 id / 上传 uid -> 格子元素

  const doneCell = a => {
    const el = document.createElement('span');
    /* 封面格子：常显一个「封面」角标（鼠标不在这张图上时也要看得出来，
       否则用户过一会儿就分不清列表卡片上那张图是哪来的）。 */
    const isCover = !!st.coverId && a.id === st.coverId;
    el.className = 'gal-cell' + (isCover ? ' is-cover' : '');
    /* `draggable` 是**移动已有附件**的唯一入口：传错了类型不必删了重传，
       直接把格子拖到另一个分组头上即可（分组头是 drop 落点）。
       没有别的理由做成「点一下选目标」的下拉 —— 移动文件的直觉就是拖。 */
    el.draggable = true;
    el.dataset.att = a.id;
    el.innerHTML = `
      ${isImageFile(a)
        ? `<span class="gal-face gal-img" data-gal-thumb="${a.id}"><span class="gal-skeleton"></span></span>`
        : fileFace(a)}
      ${isCover && onCover
        ? `<span class="gal-cover-tag">封面</span>`
        : ''}
      <span class="gal-name" title="${escapeHtml(a.fileName || '')}">${escapeHtml(a.fileName || '未命名')}</span>
      ${fmtSize(a.sizeBytes) ? `<span class="gal-size">${fmtSize(a.sizeBytes)}</span>` : ''}
      ${onCover && isImageFile(a) && !isCover
        ? `<button type="button" class="gal-cover" data-gal-cover="${a.id}">设为封面</button>`
        : ''}
      <button type="button" class="gal-x" data-gal-del="${a.id}" title="移除">✕</button>
      <button type="button" class="gal-open" data-gal-view="${a.id}" title="查看"></button>`;
    return el;
  };

  const upCell = u => {
    const el = document.createElement('span');
    el.className = 'gal-cell is-uploading';
    el.innerHTML = `
      <span class="gal-face gal-wait"><span class="gal-spinner"></span></span>
      <span class="gal-name" title="${escapeHtml(u.name)}">${escapeHtml(u.name)}</span>
      ${fmtSize(u.size) ? `<span class="gal-size">${fmtSize(u.size)}</span>` : ''}
      <button type="button" class="gal-x" data-gal-cancel="${u.id}" title="取消上传">✕</button>`;
    return el;
  };

  /** 一个分组的网格**增量**重排：`appendChild` 对已在文档里的节点是**移动**
   *  而非克隆，所以已画好的缩略图与 loaded 状态原样保留（见文件头纪律 4）。
   *  格子节点是**全局唯一**的：附件换组时，同一个节点被搬到新分组的 grid 里，
   *  两边都不会留下残影。 */
  const paintAlbum = key => {
    const grid = $(`[data-gal-grid="${CSS.escape(key || 'none')}"]`, listEl);
    if (!grid) return;
    const frag = document.createDocumentFragment();
    for (const a of attsOf(key)) {
      let el = cellMap.get(a.id);
      if (!el) { el = doneCell(a); cellMap.set(a.id, el); }
      frag.appendChild(el);
    }
    for (const u of upsOf(key)) {
      let el = cellMap.get(u.id);
      if (!el) { el = upCell(u); cellMap.set(u.id, el); }
      frag.appendChild(el);
    }
    grid.replaceChildren(frag);
    fillThumbs(grid);
  };

  /** 把已经不在附件列表里的格子节点从 DOM 与 cellMap 一并清掉。
   *  只在 render 里做一次：格子节点被 detach 后仍留在 cellMap 里，
   *  不清的话下次同名 id 会复用一个还挂在别处的节点。 */
  const pruneCells = () => {
    const alive = new Set([...st.current.map(a => a.id), ...st.uploading.map(u => u.id)]);
    for (const [k, el] of cellMap) {
      if (alive.has(k)) continue;
      el.remove();
      cellMap.delete(k);
    }
  };

  const albumHTML = a => `
    <div class="gal-album" data-album="${escapeHtml(a.key)}">
      <div class="gal-album-h">
        <button type="button" class="gal-fold" data-gal-fold="${escapeHtml(a.key)}" title="收起 / 展开">▾</button>
        <span class="gal-album-icon">${escapeHtml(a.icon || DEFAULT_ALBUM_ICON)}</span>
        <span class="gal-album-name">${escapeHtml(a.name)}</span>
        <span class="gal-album-n">0</span>
        <span class="gal-album-ops">
          <button type="button" class="gal-mini" data-gal-add="${escapeHtml(a.key)}" title="往这个类型里添加文件">+</button>
          ${a.key === UNGROUPED ? '' : `<button type="button" class="gal-mini" data-gal-edit="${escapeHtml(a.key)}" title="改名 / 换图标">⋯</button>`}
        </span>
      </div>
      <div class="gal-editrow" data-gal-editrow="${escapeHtml(a.key)}" hidden>
        <input class="input gal-edit-in" data-gal-name value="${escapeHtml(a.name)}" maxlength="32" placeholder="类型名">
        <input class="input gal-edit-icon" data-gal-icon-in value="${escapeHtml(a.icon || DEFAULT_ALBUM_ICON)}" maxlength="4" title="一个 emoji">
        <button class="btn primary" data-gal-save title="保存">存</button>
        <button class="btn gal-del-btn" data-gal-delalbum title="删除这个类型（文件回到未分类）">删</button>
        <button class="btn" data-gal-editcancel>取消</button>
      </div>
      <div class="gal-grid" data-gal-grid="${escapeHtml(a.key || 'none')}"></div>
    </div>`;

  const allGroups = () => [...st.albums, { key: UNGROUPED, name: '未分类', icon: '📎' }];
  /** 分组「身份签名」：只有**增删改名换图标**才需要重建整个列表 DOM。
   *  刻意**不含附件数量** —— 传一个文件不该把用户正在填的分组名抹掉。 */
  const albumSig = () => st.albums.map(a => `${a.key}|${a.name}|${a.icon}`).join(',');

  let _albumSig = null;
  const render = () => {
    /* 弹窗已经关掉就别再往里画：cleanupIfAbandoned 会 abort 掉正在传的文件，
       那些 uploadOne 的 finally 还会回头调 render。 */
    if (!listEl.isConnected) return;

    const sig = albumSig();
    if (sig !== _albumSig) {
      _albumSig = sig;
      listEl.innerHTML = allGroups().map(albumHTML).join('');
    }
    for (const a of allGroups()) {
      const node = $(`[data-album="${CSS.escape(a.key)}"]`, listEl);
      if (!node) continue;
      const n = attsOf(a.key).length + upsOf(a.key).length;
      /* 「未分类」只是兜底桶：一个附件都没有（也没在传）时整块藏起来，
         别让它顶着 (0) 占一屏。用 hidden 而不是重建 DOM —— 签名不含数量，
         附件一挪走它自动消失，挪回来（如删分组回落）又自动出现。
         用户自建的分组不受此条约束：空着也要显示（见文件头纪律 1）。 */
      node.hidden = a.key === UNGROUPED && n === 0;
      node.classList.toggle('is-closed', st.collapsed.has(a.key));
      const badge = $('.gal-album-n', node);
      if (badge) badge.textContent = n;
      paintAlbum(a.key);
    }
    pruneCells();

    const total = st.current.length;
    const totalSize = st.current.reduce((s, a) => s + (Number(a.sizeBytes) || 0), 0);
    const parts = [];
    if (total) parts.push(`共 ${total} 个附件${totalSize ? ' · ' + fmtSize(totalSize) : ''}`);
    if (st.uploading.length) parts.push(`${st.uploading.length} 个上传中`);
    stat.textContent = parts.join('　');
    notify();
  };

  /* ---------- 上传 ---------- */
  const uploadOne = async (file, albumKey) => {
    const controller = new AbortController();
    const uid = 'up_' + Math.random().toString(36).slice(2, 10);
    st.uploading.push({ id: uid, name: file.name, size: file.size, controller, albumKey });
    render();
    try {
      const payload = await prepareFile(file);
      st.current.push(await API.attachmentUpload(payload, refType, tempRefId, { albumId: albumKey }, controller.signal));
    } catch (err) {
      if (err.name !== 'AbortError') toast(`「${file.name}」上传失败`, 'error');
    } finally {
      st.uploading = st.uploading.filter(u => u.id !== uid);
      render();
    }
  };

  /* 一批批传（并发 3），而不是一次 Promise.all 全开 ——
     保单合同动辄十几个文件，全开会同时抢带宽，反而一个都慢。 */
  const ingest = async (files, albumKey) => {
    const queue = files.filter(Boolean);
    while (queue.length) await Promise.all(queue.splice(0, 3).map(f => uploadOne(f, albumKey)));
  };

  input.addEventListener('change', () => {
    const files = Array.from(input.files || []);
    input.value = '';       // 允许连续两次选同一个文件
    const target = input.dataset.album ?? UNGROUPED;
    if (files.length) ingest(files, target);
  });

  const pickInto = albumKey => {
    input.dataset.album = albumKey ?? '';
    input.click();
  };

  /* ---------- 把已上传的附件拖到别的分组 ----------
     编辑态立刻打 API（用户会期待「松手就成了」）；新建态只改内存 ——
     那个 key 是临时键，保存时随 albumMap 一起换成真实分组 id。 */
  const moveToAlbum = async (attId, key) => {
    const att = st.current.find(a => a.id === attId);
    if (!att) return;
    const target = albumByKey(key);
    if ((att.albumId || UNGROUPED) === (key || UNGROUPED)) return;
    att.albumId = target ? (target.id || target.key) : null;
    render();
    if (!isEdit) return;
    try { await API.moveAssetAttachment(refId, attId, target ? target.id : null); }
    catch (err) { handleError(err); }
  };

  /* ---------- 点击：选择 / 取消 / 移除 / 查看 / 分组操作 ---------- */
  host.addEventListener('click', async e => {
    const cancel = e.target.closest('[data-gal-cancel]');
    if (cancel) {
      const u = st.uploading.find(x => x.id === cancel.dataset.galCancel);
      if (u) u.controller.abort();
      return;
    }
    /* 设为封面：**先改本地再落库**（角标要立刻跳过去，不然用户会以为没点上），
       落库交给宿主（详情页的 `onCover` 打 PATCH）。
       ⚠️ 只有传了 `onCover` 的宿主才有这个按钮（别的宿主没有「封面」这个概念）。 */
    const cover = e.target.closest('[data-gal-cover]');
    if (cover) {
      const aid = cover.dataset.galCover;
      st.coverId = aid;
      /* 🚨 必须清 `cellMap`：封面角标 / 「设为封面」按钮都是格子 **innerHTML** 的一部分，
         而 `paintAlbum` 会**复用**已建好的节点（只搬位置、不重建）—— 不清的话类名与
         角标永远停在第一次渲染时的样子：点了「设为封面」，后端已经存上了，
         界面却一点反应都没有（实测踩过，看着像按钮坏了）。 */
      cellMap.clear();
      render();                     // render 末尾会 notify()，封面一起被宿主回写
      if (onCover) { try { await onCover(aid); } catch (err) { handleError(err); } }
      return;
    }
    const del = e.target.closest('[data-gal-del]');
    if (del) {
      const aid = del.dataset.galDel;
      const wasCover = st.coverId === aid;
      st.current = st.current.filter(a => a.id !== aid);
      st.removedIds.push(aid);      // 真正删除推迟到保存成功后 —— 点了取消还能找回来
      if (wasCover) { st.coverId = null; cellMap.clear(); }   // 角标在 innerHTML 里，见上
      render();
      /* 删掉的正好是封面 ⇒ 顺手把库里那一列也清掉（`onCover(null)` 由宿主落库）。
         不清的话它是一条**悬空引用**：界面靠容错照样能活，但数据上「封面」指着
         一个不存在的东西，下一个读的人只会困惑。 */
      if (wasCover && onCover) { try { await onCover(null); } catch (err) { handleError(err); } }
      return;
    }
    const view = e.target.closest('[data-gal-view]');
    if (view) {
      const att = st.current.find(a => a.id === view.dataset.galView);
      /* 灯箱只在**同一分组内**翻页：跨组的「上一张/下一张」会让用户
         在「合同」里翻到「发票」去，语义已经断了。 */
      const key = att ? (att.albumId || UNGROUPED) : UNGROUPED;
      if (att) openAttachment(att, attsOf(key));
      return;
    }
    const fold = e.target.closest('[data-gal-fold]');
    if (fold) {
      const key = fold.dataset.galFold;
      st.collapsed.has(key) ? st.collapsed.delete(key) : st.collapsed.add(key);
      return render();
    }
    const add = e.target.closest('[data-gal-add]');
    if (add) return pickInto(add.dataset.galAdd);

    const edit = e.target.closest('[data-gal-edit]');
    if (edit) {
      const row = $(`[data-gal-editrow="${CSS.escape(edit.dataset.galEdit)}"]`, listEl);
      if (row) row.hidden = !row.hidden;
      return;
    }
    const editCancel = e.target.closest('[data-gal-editcancel]');
    if (editCancel) { editCancel.closest('.gal-editrow').hidden = true; return; }

    const save = e.target.closest('[data-gal-save]');
    if (save) {
      const row = save.closest('.gal-editrow');
      const key = row.dataset.galEditrow;
      const album = albumByKey(key);
      if (!album) return;
      const name = $('[data-gal-name]', row).value.trim();
      if (!name) return toast('请填类型名', 'error');
      const icon = ($('[data-gal-icon-in]', row).value.trim() || DEFAULT_ALBUM_ICON).slice(0, 4);
      row.hidden = true;
      return persistAlbum(album, { name, icon });
    }

    /* ⚠️ 属性名必须是 `data-gal-delalbum` 而不是 `data-gal-del`：
       后者已经被附件格子的「移除」占着，两处同名的话这个分支永远走不到
       （上面附件删除的分支先匹配到，直接把分组 id 当附件 id 处理掉了）。 */
    const delAlbum = e.target.closest('[data-gal-delalbum]');
    if (delAlbum) {
      const key = delAlbum.closest('.gal-editrow').dataset.galEditrow;
      const album = albumByKey(key);
      if (!album) return;
      const n = attsOf(key).length;
      const msg = n
        ? `删除类型「${album.name}」？\n\n该类型下的 ${n} 个文件**不会删除**，会回到「未分类」。`
        : `删除类型「${album.name}」？`;
      if (!confirm(msg)) return;
      if (isEdit && album.id) {
        try { await API.deleteAssetAlbum(album.id); }
        catch (err) { return handleError(err); }
      }
      st.albums = st.albums.filter(x => x.key !== key);
      st.current.forEach(a => { if ((a.albumId || UNGROUPED) === key) a.albumId = null; });
      render();
      return;
    }

    if (e.target.closest('[data-gal-new-album]')) { newrow.hidden = !newrow.hidden; if (!newrow.hidden) $('[data-gal-newname]', newrow).focus(); return; }
    if (e.target.closest('[data-gal-newcancel]')) { newrow.hidden = true; return; }
    if (e.target.closest('[data-gal-newok]')) {
      const name = $('[data-gal-newname]', newrow).value.trim();
      if (!name) return toast('请填类型名', 'error');
      if (st.albums.some(a => a.name === name)) return toast(`已有「${name}」类型`, 'error');
      newrow.hidden = true;
      $('[data-gal-newname]', newrow).value = '';
      const album = { key: tmpKey(), id: null, name, icon: DEFAULT_ALBUM_ICON, sort: st.albums.length };
      st.albums.push(album);
      render();
      /* 编辑态**立刻落库**。这个组件在编辑态的每个动作（改名 / 删组 / 拖拽换组）
         都是即时的，唯独这一支原来只改内存 —— 后果很隐蔽：新分组的 `key` 是个
         临时串，而 `uploadOne()` 传给后端的 `albumId` **就是这个 key**，于是往新
         分组里传的文件在库里带着一个**永远不会有对应分组行**的 id；
         界面看着正常（内存里 key 对得上），刷新后全掉进「未分类」。
         ⚠️ 落库成功后必须**把 key 一起换成真实 id**，后续上传才带对 id。 */
      if (!isEdit) return;
      try {
        const created = await API.createAssetAlbum(refId, {
          name, icon: DEFAULT_ALBUM_ICON, sort: album.sort,
        });
        const oldKey = album.key;
        album.id = created.id;
        album.key = created.id;
        st.current.forEach(a => { if (a.albumId === oldKey) a.albumId = created.id; });
        render();
      } catch (err) { handleError(err); }
    }
  });

  /* ---------- 拖拽（两件事共用一套手势）----------
     ① 拖**外部文件**进来 = 往目标分组上传（落到哪个分组就归哪一类）
     ② 拖**墙内已有附件**到另一个分组头 = 给它换组

     ⚠️ preventDefault 必须挂在**整面墙**上而不只挂拖拽区：否则用户拖到弹窗别处松手，
     浏览器会直接把这个文件在新标签页打开（等于把表单内容都丢了）。
     ⚠️ 两类拖拽靠 `_dragAttId` 区分：拖自家格子时 dragstart 会记下 id，
     此时 drop 走「换组」而不是「上传」——否则松手会把整个文件当新文件传一遍。 */
  let depth = 0;
  let _dragAttId = null;
  const isFiles = e => Array.from(e.dataTransfer?.types || []).includes('Files');
  const albumNodeOf = e => e.target.closest?.('[data-album]') || null;
  const clearDropHints = () => {
    $$('.gal-album', listEl).forEach(a => a.classList.remove('is-drop', 'is-drop-move'));
  };

  host.addEventListener('dragstart', e => {
    const cell = e.target.closest?.('.gal-cell[data-att]');
    if (!cell) return;
    _dragAttId = cell.dataset.att;
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', _dragAttId);
    cell.classList.add('is-moving');
  });
  host.addEventListener('dragend', () => {
    _dragAttId = null;
    $$('.is-moving', host).forEach(x => x.classList.remove('is-moving'));
    clearDropHints();
  });

  host.addEventListener('dragenter', e => {
    if (!isFiles(e)) return;
    depth++;
  });
  host.addEventListener('dragover', e => {
    if (_dragAttId) {
      /* 换组：只有落在分组区才接住，落在空白处不动（避免「想挪一下」却误触发） */
      if (!albumNodeOf(e)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      $$('.gal-album', listEl).forEach(a => a.classList.toggle('is-drop-move', a === albumNodeOf(e)));
      return;
    }
    if (!isFiles(e)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'copy';
    $$('.gal-album', listEl).forEach(a => a.classList.toggle('is-drop', a === albumNodeOf(e)));
  });
  host.addEventListener('dragleave', () => {
    if (--depth <= 0) { depth = 0; clearDropHints(); }
  });
  host.addEventListener('drop', e => {
    if (_dragAttId) {
      const node = albumNodeOf(e);
      if (!node) return;
      e.preventDefault();
      e.stopPropagation();
      const attId = _dragAttId;
      _dragAttId = null;
      clearDropHints();
      moveToAlbum(attId, node.dataset.album);
      return;
    }
    e.preventDefault();
    depth = 0;
    clearDropHints();
    const files = Array.from(e.dataTransfer?.files || []);
    if (files.length) {
      const node = albumNodeOf(e);
      ingest(files, node ? node.dataset.album : UNGROUPED);
    }
  });

  render();
  if (refId) {
    API.attachmentsList(refType, refId)
      .then(l => { st.current = Array.isArray(l) ? l : []; render(); })
      .catch(() => { /* 读不到就当没有附件，不挡保存 */ });
  } else {
    cleanupIfAbandoned(st);
  }
  return st;
}

/**
 * 用户没保存就把弹窗关了（点 × / 点背景 / Esc）→ 临时 `temp_xxx` 下的附件
 * 已经真的落到云盘上了，却没人认领，于是每次改主意都在云盘里留一堆孤儿。
 *
 * 这里盯住 `#modal-root` 被清空的那一刻，把本次新建挂上去的临时附件删掉。
 * ⚠️ 保存成功**也**走同一个清空动作，所以保存路径必须先打 `st.saved` 标 ——
 *    那时附件已经 `rebind` 到真实 id 了，再删就是删掉刚存好的东西。
 * 编辑态不挂钩：那些附件本来就属于真实实体，删不删由用户决定。
 */
function cleanupIfAbandoned(st) {
  const root = document.getElementById('modal-root');
  if (!root || typeof MutationObserver === 'undefined') return;
  const obs = new MutationObserver(() => {
    if (root.childElementCount > 0) return;
    obs.disconnect();
    if (st.saved) return;
    for (const u of st.uploading) u.controller.abort();
    const orphans = st.current.map(a => a.id);
    st.current = [];
    for (const aid of orphans) API.attachmentDelete(aid).catch(() => { /* 尽力而为 */ });
  });
  obs.observe(root, { childList: true });
}

/* ------------------------------------------------------------
 * 只读缩略图墙（列表卡片用）
 * ------------------------------------------------------------ */

/**
 * 把一面墙**只读**地画出来（列表页卡片里的附件区）。
 *
 * 按分组分区展示，每区一个标题（图标 + 名称 + 数量）—— 卡片上尤其需要：
 * 「这套房有合同 2 份、发票 3 份」比「6 个小方块」有信息量得多。
 *
 * @param {HTMLElement} host
 * @param {Array} atts   该实体的附件
 * @param {Array} albums 分组（可能为空）
 * @param {object} [opts]
 * @param {number} [opts.limit] 每个分区最多显示几张
 */
export function paintCover(host, atts, coverId) {
  if (!host) return;
  const list = Array.isArray(atts) ? atts : [];
  const cover = list.find(a => a.id === coverId) || list.find(a => isImageFile(a)) || list[0] || null;
  if (!cover) { host.innerHTML = ''; return; }
  /* 「共 N」：卡片上只画一张，但要让人知道里面还有别的 ——
     不然用户会以为其余附件丢了（底部「📎 附件 N」离这张图很远，扫一眼看不到）。 */
  const rest = list.length > 1 ? `<span class="asset-cover-n">共 ${list.length}</span>` : '';
  host.innerHTML = `<div class="asset-cover-box">
    ${isImageFile(cover)
      ? `<span class="asset-cover-img" data-gal-thumb="${cover.id}"><span class="gal-skeleton"></span></span>`
      : `<span class="asset-cover-img is-file" title="${escapeHtml(cover.fileName || '')}">${fileFace(cover)}</span>`}
    ${rest}
  </div>`;
  fillThumbs(host);
}