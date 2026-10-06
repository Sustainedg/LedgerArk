/* ============================================================
 * 云存储 · 简易文件浏览器
 * ------------------------------------------------------------
 * 直连 Cloudreve v4 API，提供查看 / 上传 / 下载 / 删除 / 重命名。
 * 文件流经后端中转（管理工具场景，非附件存储红线 1 约束范围）。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml } from '../core/dom.js';
import { fmtBytes } from '../core/format.js';
import { handleError, toast } from '../core/notify.js';
import { requestRender } from '../core/render-hook.js';
import { DBINFO, setDBINFO } from '../core/store.js';

let currentUri = 'cloudreve://my/';
let currentUriInitialized = false;
let fileList = null;
let loading = false;
let uploadTasks = [];
let uploadPanelCollapsed = false;
let uploadPanelClosed = false;

/* ------------------------------------------------------------
 * 存储引擎信息（`DBINFO.storage`）本来只由「设置 → 存储与数据」标签取回。
 * 但云存储视图**可以直接进来**（菜单点击、刷新后地址栏停在 #/clouddrive、
 * 收藏夹子链接），这时设置页从没打开过、`DBINFO` 还是 null ——
 * `isCloudreveEnabled()` 的 `(DBINFO && DBINFO.storage) || {}` 会得到空对象，
 * engine 取默认值 'local'，于是页面把「已配置的 Cloudreve」错误地渲染成
 * **「Cloudreve 网盘尚未启用」**；等用户去设置页走一趟把 DBINFO 填上再回来，
 * 又正常了 —— 一个「不报错、不白屏、只是内容不对」的静默降级。
 *
 * 所以这里自己兜一次取数。取到了就写回 store（设置页也复用同一份，
 * 不重复请求）；**取不到就让它抛** —— 交给 `render()` 的 catch 显示
 * 「加载失败：…」，而不是伪装成「未启用」（后者会把「后端连不上」
 * 误导成「配置不对」，用户会去设置页白改一通）。
 * ------------------------------------------------------------ */
async function ensureStorageInfo() {
  if (DBINFO && DBINFO.storage) return;
  setDBINFO(await API.dbInfo());
}

function isCloudStorageEnabled() {
  const st = (DBINFO && DBINFO.storage) || {};
  const engine = st.engine || 'local';
  return engine === 'cloudreve' || engine === 'webdav';
}

function currentEngine() {
  const st = (DBINFO && DBINFO.storage) || {};
  return st.engine || 'local';
}

/** 当前引擎的根 URI 前缀（cloudreve: ``cloudreve://my/`` / webdav: ``webdav://``）。 */
function driveBase() {
  return currentEngine() === 'webdav' ? 'webdav://' : 'cloudreve://my/';
}

function uriToPath(uri) {
  const base = driveBase();
  if (uri === base) return '/';
  return decodeURIComponent(uri.slice(base.length));
}

function pathToUri(path) {
  const base = driveBase();
  return base + path.split('/').filter(Boolean).map(encodeURIComponent).join('/') + (path.endsWith('/') ? '' : '');
}

function breadcrumbHTML() {
  const base = driveBase();
  const path = uriToPath(currentUri);
  const parts = path.split('/').filter(Boolean);
  let html = `<span class="crumb-item" data-act="drive-open" data-uri="${base}">根目录</span>`;
  let acc = base;
  for (let i = 0; i < parts.length; i++) {
    acc += encodeURIComponent(parts[i]) + '/';
    html += `<span class="crumb-sep">/</span><span class="crumb-item" data-act="drive-open" data-uri="${escapeHtml(acc)}">${escapeHtml(parts[i])}</span>`;
  }
  return html;
}

function fileIcon(f) {
  if (f.type === 'directory' || f.is_dir) return '📁';
  const name = (f.name || '').toLowerCase();
  if (name.endsWith('.pdf')) return '📄';
  if (/\.(jpg|jpeg|png|gif|bmp|webp|svg)$/.test(name)) return '🖼️';
  if (/\.(zip|rar|7z|tar|gz)$/.test(name)) return '📦';
  if (/\.(doc|docx|txt|md)$/.test(name)) return '📝';
  if (/\.(xls|xlsx|csv)$/.test(name)) return '📊';
  if (/\.(mp4|avi|mov|mkv)$/.test(name)) return '🎬';
  if (/\.(mp3|wav|flac)$/.test(name)) return '🎵';
  return '📄';
}

function fileRowHTML(f) {
  const isDir = f.type === 'directory' || f.is_dir;
  const name = escapeHtml(f.name || '');
  const uri = escapeHtml(f.uri || '');
  const size = isDir ? '—' : fmtBytes(f.size || 0);
  const icon = fileIcon(f);
  const updated = f.updated_at || f.updatedAt || '';
  const dateStr = updated ? new Date(updated).toLocaleDateString('zh-CN') : '';

  return `<tr data-uri="${uri}" data-name="${name}" data-type="${isDir ? 'dir' : 'file'}">
    <td class="cell-icon">${icon}</td>
    <td class="cell-name">
      ${isDir
        ? `<a class="file-link" data-act="drive-open" data-uri="${uri}">${name}</a>`
        : `<span class="file-name">${name}</span>`}
    </td>
    <td class="cell-size">${size}</td>
    <td class="cell-date">${dateStr}</td>
    <td class="cell-actions">
      ${!isDir ? `<button class="btn sm" data-act="drive-view" data-uri="${uri}" data-name="${name}">查看</button>` : ''}
      <button class="btn sm" data-act="drive-rename" data-uri="${uri}" data-name="${name}">重命名</button>
      <button class="btn sm warn" data-act="drive-delete" data-uri="${uri}" data-name="${name}">删除</button>
    </td>
  </tr>`;
}

export function renderClouddrive(view) {
  const st = (DBINFO && DBINFO.storage) || {};
  const engine = st.engine || 'local';
  if (engine !== 'cloudreve' && engine !== 'webdav') {
    const hint = engine === 'local'
      ? '当前使用本地存储，无云盘管理页。如需云盘管理，请在「设置 → 存储与数据」配置 Cloudreve 或 WebDAV 并切换引擎。'
      : `云盘管理页不支持当前引擎：${engine}。`;
    view.innerHTML = `
      <div class="card">
        <div class="card-h"><h3>云存储</h3></div>
        <div class="notice warn" style="margin-bottom:14px">${hint}</div>
        <a class="btn primary" href="#/settings/storage">前往设置</a>
      </div>`;
    return;
  }

  const files = (fileList && fileList.objects) || [];
  const dirs = files.filter(f => f.type === 'directory' || f.is_dir);
  const regularFiles = files.filter(f => !(f.type === 'directory' || f.is_dir));
  const sorted = [...dirs, ...regularFiles];

  view.innerHTML = `
    <div class="cloud-drive">
      <div class="card">
        <div class="card-h">
          <h3>云存储</h3>
          <div class="row" style="gap:8px">
            <button class="btn sm" data-act="drive-mkdir-btn">新建文件夹</button>
            <label class="btn sm primary" style="cursor:pointer">
              <input type="file" data-act="drive-upload-input" style="display:none" multiple>
              上传文件
            </label>
            <button class="btn sm" data-act="drive-refresh">刷新</button>
          </div>
        </div>
        <div class="drive-breadcrumb">
          ${breadcrumbHTML()}
        </div>

        ${loading ? '<div class="empty">加载中…</div>' : ''}
        ${!loading && sorted.length === 0 ? '<div class="empty">此目录为空</div>' : ''}
        ${!loading && sorted.length > 0 ? `
          <table class="table drive-table" style="width:100%">
            <thead>
              <tr>
                <th style="width:32px"></th>
                <th>名称</th>
                <th style="width:100px">大小</th>
                <th style="width:120px">修改时间</th>
                <th style="width:200px">操作</th>
              </tr>
            </thead>
            <tbody>
              ${sorted.map(fileRowHTML).join('')}
            </tbody>
          </table>
        ` : ''}
      </div>
    </div>`;
  /* ⚠️ 上传浮窗**绝不在这里拼进 `#view`**。
     `render()` 每次都会先把 `#view` 清成「加载中…」再重绘，而进度回调原先每次都
     调 `requestRender()`，于是浮窗刚画出来就被下一次重渲染抹掉 —— 实测上传一个 8MB
     文件：整页重渲染 32 次、浮窗有 19 次是「正显示着被清掉」、可见率只有 4~6 成，
     剩下的时间屏幕上只有「加载中…」。
     浮窗改挂 body（`#drive-upload-dock`）、由 `renderUploadDock()` 命令式维护，
     就与 `#view` 的重绘彻底解耦了。 */
}

/** 上传浮窗的宿主容器：全局唯一、挂在 body 上，不参与 `#view` 的任何一次重绘。 */
function uploadDock() {
  let dock = document.getElementById('drive-upload-dock');
  if (!dock) {
    dock = document.createElement('div');
    dock.id = 'drive-upload-dock';
    document.body.appendChild(dock);
  }
  return dock;
}

/** 汇总文案。标题栏重画与进度补丁共用同一份判据，避免两处各写一遍。 */
function uploadSummary() {
  const active = uploadTasks.filter(t => t.status === 'uploading').length;
  const done = uploadTasks.filter(t => t.status === 'done').length;
  const failed = uploadTasks.filter(t => t.status === 'error').length;
  if (active > 0) return `上传中 ${done}/${uploadTasks.length}`;
  /* 失败数必须进标题：面板被折叠时标题是用户唯一能看到的信息，
     只写「完成 0/1」会让人以为一切正常。 */
  if (failed > 0) return `失败 ${failed} · 完成 ${done}/${uploadTasks.length}`;
  return `完成 ${done}/${uploadTasks.length}`;
}

/** 重画浮窗。只在「任务增删 / 状态变化 / 折叠 / 关闭」时调用，**不在进度回调里调用**。 */
function renderUploadDock() {
  const dock = uploadDock();
  if (uploadTasks.length === 0 || uploadPanelClosed) { dock.innerHTML = ''; return; }
  const tasks = uploadTasks.map(t => `
    <div class="upload-task ${t.status}" data-task-id="${t.id}">
      <span class="ut-icon">${t.status === 'done' ? '✓' : t.status === 'error' ? '✕' : t.status === 'cancelled' ? '⊘' : '⏳'}</span>
      <span class="ut-name" title="${escapeHtml(t.name)}">${escapeHtml(t.name)}</span>
      <span class="ut-size">${fmtBytes(t.size)}</span>
      <div class="ut-progress-wrap">
        <div class="ut-progress-bar" style="width:${t.percent}%"></div>
      </div>
      <span class="ut-percent">${t.status === 'uploading' ? t.percent + '%' : t.status === 'done' ? '完成' : t.status === 'error' ? '失败' : t.status === 'cancelled' ? '已取消' : ''}</span>
      ${t.status === 'uploading' ? `<button class="ut-cancel" data-act="drive-upload-cancel" data-id="${t.id}">取消</button>` : ''}
    </div>${t.status === 'error' && t.error ? `
    <div class="ut-error">${escapeHtml(t.error)}</div>` : ''}`).join('');
  dock.innerHTML = `
    <div class="drive-upload-panel ${uploadPanelCollapsed ? 'collapsed' : ''}">
      <div class="dup-header">
        <span class="dup-title">${uploadSummary()}</span>
        <button class="dup-btn" data-act="drive-upload-toggle" title="${uploadPanelCollapsed ? '展开' : '折叠'}">${uploadPanelCollapsed ? '▲' : '▼'}</button>
        <button class="dup-btn" data-act="drive-upload-close" title="关闭">×</button>
      </div>
      ${!uploadPanelCollapsed ? `<div class="dup-body">${tasks}</div>` : ''}
    </div>`;
}

/**
 * 进度回调专用：**只改那一个百分比节点**。
 *
 * 这里从前是 `requestRender()` —— 一次进度事件 = 一次整页重渲染 = 一次 `driveList`
 * 网络往返（实测上传 8MB 打出 33 次列表请求）。现在退化成两次 `style/textContent`
 * 赋值，DOM 不重建、文件列表不重取、`#view` 不闪「加载中」。
 *
 * 找不到节点（浮窗已被折叠/关闭，或还没画）时退回整窗重画一次 —— 但那时也不可能
 * 还在高频回调里，所以不会退化成风暴。
 */
function patchUploadProgress(taskId) {
  const t = uploadTasks.find(x => x.id === taskId);
  const el = document.querySelector(`#drive-upload-dock .upload-task[data-task-id="${taskId}"]`);
  if (!t || !el) { renderUploadDock(); return; }
  const bar = el.querySelector('.ut-progress-bar');
  if (bar) bar.style.width = t.percent + '%';
  const pct = el.querySelector('.ut-percent');
  if (pct) pct.textContent = t.status === 'uploading' ? t.percent + '%' : '';
  const title = document.querySelector('#drive-upload-dock .dup-title');
  if (title) title.textContent = uploadSummary();
}

/* ---------- 数据加载 ---------- */
export async function loadClouddrive() {
  // 必须**先**把引擎信息拿到再判断，否则刷新后直接进本页会被误判成「未启用」
  await ensureStorageInfo();
  if (!isCloudStorageEnabled()) { fileList = null; return; }
  // 首次进入：用配置的默认存储路径作为初始目录，而非硬编码根目录。
  // 后续用户在面包屑里导航后不再覆盖。
  if (!currentUriInitialized) {
    const st = (DBINFO && DBINFO.storage) || {};
    if (st.engine === 'webdav') {
      const base = (st.webdav && st.webdav.basePath) || '';
      const clean = base.replace(/^\/+|\/+$/g, '').trim();
      currentUri = clean ? `webdav://${clean}/` : 'webdav://';
    } else {
      const cr = st.cloudreve || {};
      currentUri = cr.baseUri || 'cloudreve://my/';
    }
    currentUriInitialized = true;
  }
  loading = true;
  try {
    const r = await API.driveList(currentUri, 0, 100);
    if (r.ok) {
      fileList = r.data;
    } else {
      fileList = null;
      toast(r.error || '加载失败', 'error');
    }
  } catch (err) {
    fileList = null;
    handleError(err);
  } finally {
    loading = false;
  }
}

/* ---------- 动作处理 ---------- */
export async function handleDriveAction(act, id) {
  const a = act.dataset.act;

  if (a === 'drive-open') {
    currentUri = act.dataset.uri;
    currentUriInitialized = true;
    await loadClouddrive();
    await requestRender();
    return;
  }

  if (a === 'drive-refresh') {
    await loadClouddrive();
    await requestRender();
    return;
  }

  if (a === 'drive-view') {
    const uri = act.dataset.uri;
    try {
      const r = await API.driveDownloadUrl([uri]);
      if (r.ok && Array.isArray(r.data) && r.data[0]) {
        const item = r.data[0];
        /* WebDAV 无临时签名链接，改走后端流式代理（fetch + blob + createObjectURL）。
           Cloudreve 拿到临时链接直接 window.open。 */
        if (item.stream) {
          const r2 = await API.driveStreamView(item.uri);
          if (!r2.ok) { toast(r2.error || '打开失败', 'error'); return; }
          window.open(r2.url, '_blank');
        } else {
          window.open(item.url, '_blank');
        }
      } else {
        toast(r.error || '获取下载链接失败', 'error');
      }
    } catch (err) { handleError(err); }
    return;
  }

  if (a === 'drive-delete') {
    const uri = act.dataset.uri;
    const name = act.dataset.name;
    if (!confirm(`确定删除「${name}」？\n\n删除后无法恢复。`)) return;
    try {
      const r = await API.driveDelete([uri]);
      if (r.ok) {
        toast('已删除', 'success');
        await loadClouddrive();
        await requestRender();
      } else {
        toast(r.error || '删除失败', 'error');
      }
    } catch (err) { handleError(err); }
    return;
  }

  if (a === 'drive-rename') {
    const uri = act.dataset.uri;
    const oldName = act.dataset.name;
    const newName = prompt('输入新名称：', oldName);
    if (!newName || newName === oldName) return;
    try {
      const r = await API.driveRename(uri, newName);
      if (r.ok) {
        toast('已重命名', 'success');
        await loadClouddrive();
        await requestRender();
      } else {
        toast(r.error || '重命名失败', 'error');
      }
    } catch (err) { handleError(err); }
    return;
  }

  if (a === 'drive-mkdir-btn') {
    const name = prompt('输入文件夹名称：');
    if (!name) return;
    const uri = currentUri + encodeURIComponent(name) + '/';
    try {
      const r = await API.driveMkdir(uri);
      if (r.ok) {
        toast('文件夹已创建', 'success');
        await loadClouddrive();
        await requestRender();
      } else {
        toast(r.error || '创建失败', 'error');
      }
    } catch (err) { handleError(err); }
    return;
  }

  if (a === 'drive-upload-toggle') {
    uploadPanelCollapsed = !uploadPanelCollapsed;
    renderUploadDock();
    return;
  }

  if (a === 'drive-upload-close') {
    uploadPanelClosed = true;
    renderUploadDock();
    return;
  }

  if (a === 'drive-upload-cancel') {
    const id = act.dataset.id;
    const t = uploadTasks.find(x => x.id === id);
    if (!t) { renderUploadDock(); return; }   // 找不到就重画一次对齐，别静默什么都不做
    t.status = 'cancelled';
    if (t.controller) t.controller.abort();
    renderUploadDock();
    return;
  }

  if (a === 'drive-upload-input') {
    const input = act;
    if (!input.files || !input.files.length) return;
    const files = Array.from(input.files);
    input.value = '';
    uploadPanelClosed = false;
    uploadPanelCollapsed = false;
    /* 建任务时就把「文件 ↔ 任务」配成对。原来按
       `uploadTasks[uploadTasks.length - files.length + i]` 反查下标，
       只要中间有任何一次写队列的操作就会错位。 */
    const batch = files.map(file => {
      const task = {
        id: 'up_' + Math.random().toString(36).slice(2, 10),
        name: file.name, size: file.size,
        percent: 0, status: 'uploading',
        controller: new AbortController(),
      };
      uploadTasks.push(task);
      return { file, task };
    });
    renderUploadDock();
    for (const { file, task } of batch) {
      if (task.status !== 'uploading') continue;   // 排队期间已被取消
      try {
        const r = await API.driveUpload(currentUri, file, {
          /* 进度回调**只打补丁**，绝不 requestRender()：
             后者会让 render() 把 #view 清成「加载中…」并重取一次文件列表。 */
          onProgress: (loaded, total) => {
            task.percent = total > 0 ? Math.round(loaded / total * 100) : 0;
            patchUploadProgress(task.id);
          },
          signal: task.controller.signal,
        });
        if (r.ok) {
          task.status = 'done'; task.percent = 100;
        } else {
          task.status = 'error'; task.error = r.error || '未知错误';
          /* 失败要把面板打开：原因会挂在任务下方（toast 2.6 秒就没了，
             后端对「413 / 超时」这类给的是一整段可操作说明，读不完）。 */
          uploadPanelClosed = false;
          toast(`「${task.name}」上传失败：${task.error}`, 'error');
        }
      } catch (err) {
        if (err.name === 'AbortError') {
          task.status = 'cancelled';
        } else {
          task.status = 'error'; task.error = String(err);
          uploadPanelClosed = false;
          toast(`「${task.name}」上传失败`, 'error');
        }
      }
      renderUploadDock();          // 状态变了才重画（图标/按钮/颜色都要换）
    }
    /* ⚠️ 只在**没有失败**时才自动清空队列。
       原先的条件含 `error`，于是「传一个大文件失败 → 2 秒后面板连原因一起消失」，
       用户能看到的最多是一闪而过的 toast，回头想看看是哪个文件、为什么失败都没了。
       失败项留到用户自己点关闭为止。 */
    if (uploadTasks.every(t => t.status === 'done' || t.status === 'cancelled')) {
      setTimeout(() => { uploadTasks = []; renderUploadDock(); }, 2000);
    }
    /* 上传期间一次都不刷列表，全部结束才刷一次（requestRender 内部会重新取数） */
    await requestRender();
    return;
  }

}

export function driveNavigate(uri) {
  currentUri = uri;
  currentUriInitialized = true;
}