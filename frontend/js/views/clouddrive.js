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

function isCloudreveEnabled() {
  const st = (DBINFO && DBINFO.storage) || {};
  return (st.engine || 'local') === 'cloudreve' || (st.runningEngine || 'local') === 'cloudreve';
}

function uriToPath(uri) {
  const base = 'cloudreve://my/';
  if (uri === base) return '/';
  return decodeURIComponent(uri.slice(base.length));
}

function pathToUri(path) {
  return 'cloudreve://my/' + path.split('/').filter(Boolean).map(encodeURIComponent).join('/') + (path.endsWith('/') ? '' : '');
}

function breadcrumbHTML() {
  const path = uriToPath(currentUri);
  const parts = path.split('/').filter(Boolean);
  let html = `<span class="crumb-item" data-act="drive-open" data-uri="cloudreve://my/">根目录</span>`;
  let acc = 'cloudreve://my/';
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
  if (!isCloudreveEnabled()) {
    view.innerHTML = `
      <div class="card">
        <div class="card-h"><h3>云存储</h3></div>
        <div class="notice warn" style="margin-bottom:14px">
          Cloudreve 网盘尚未启用。请在「设置 → 存储与数据」中配置 Cloudreve 端点、邮箱和密码，
          并将存储引擎切换为 Cloudreve。
        </div>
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
    </div>
    ${uploadTasks.length > 0 && !uploadPanelClosed ? uploadPanelHTML() : ''}`;
}

function uploadPanelHTML() {
  const active = uploadTasks.filter(t => t.status === 'uploading').length;
  const done = uploadTasks.filter(t => t.status === 'done').length;
  const total = uploadTasks.length;
  const summary = active > 0 ? `上传中 ${done}/${total}` : `完成 ${done}/${total}`;
  const tasks = uploadTasks.map(t => `
    <div class="upload-task ${t.status}">
      <span class="ut-icon">${t.status === 'done' ? '✓' : t.status === 'error' ? '✕' : t.status === 'cancelled' ? '⊘' : '⏳'}</span>
      <span class="ut-name" title="${escapeHtml(t.name)}">${escapeHtml(t.name)}</span>
      <span class="ut-size">${fmtBytes(t.size)}</span>
      <div class="ut-progress-wrap">
        <div class="ut-progress-bar" style="width:${t.percent}%"></div>
      </div>
      <span class="ut-percent">${t.status === 'uploading' ? t.percent + '%' : t.status === 'done' ? '完成' : t.status === 'error' ? '失败' : t.status === 'cancelled' ? '已取消' : ''}</span>
      ${t.status === 'uploading' ? `<button class="ut-cancel" data-act="drive-upload-cancel" data-id="${t.id}">取消</button>` : ''}
    </div>`).join('');
  return `
    <div class="drive-upload-panel ${uploadPanelCollapsed ? 'collapsed' : ''}">
      <div class="dup-header">
        <span class="dup-title">${summary}</span>
        <button class="dup-btn" data-act="drive-upload-toggle" title="${uploadPanelCollapsed ? '展开' : '折叠'}">${uploadPanelCollapsed ? '▲' : '▼'}</button>
        <button class="dup-btn" data-act="drive-upload-close" title="关闭">×</button>
      </div>
      ${!uploadPanelCollapsed ? `<div class="dup-body">${tasks}</div>` : ''}
    </div>`;
}

/* ---------- 数据加载 ---------- */
export async function loadClouddrive() {
  // 必须**先**把引擎信息拿到再判断，否则刷新后直接进本页会被误判成「未启用」
  await ensureStorageInfo();
  if (!isCloudreveEnabled()) { fileList = null; return; }
  // 首次进入：用配置的默认存储路径（baseUri）作为初始目录，
  // 而非硬编码根目录。后续用户在面包屑里导航后不再覆盖。
  if (!currentUriInitialized) {
    const cr = ((DBINFO && DBINFO.storage) || {}).cloudreve || {};
    currentUri = cr.baseUri || 'cloudreve://my/';
    currentUriInitialized = true;
  }
  loading = true;
  try {
    const r = await API.driveList(currentUri, 1, 100);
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
        window.open(r.data[0].url, '_blank');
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
    await requestRender();
    return;
  }

  if (a === 'drive-upload-close') {
    uploadPanelClosed = true;
    await requestRender();
    return;
  }

  if (a === 'drive-upload-cancel') {
    const id = act.dataset.id;
    const t = uploadTasks.find(x => x.id === id);
    if (t) {
      t.status = 'cancelled';
      if (t.controller) t.controller.abort();
      await requestRender();
    }
    return;
  }

  if (a === 'drive-upload-input') {
    const input = act;
    if (!input.files || !input.files.length) return;
    const files = Array.from(input.files);
    input.value = '';
    uploadPanelClosed = false;
    uploadPanelCollapsed = false;
    for (const file of files) {
      uploadTasks.push({
        id: 'up_' + Math.random().toString(36).slice(2, 10),
        name: file.name, size: file.size,
        percent: 0, status: 'uploading',
        controller: new AbortController(),
      });
    }
    await requestRender();
    for (let i = 0; i < files.length; i++) {
      const task = uploadTasks[uploadTasks.length - files.length + i];
      if (task.status !== 'uploading') continue;
      try {
        const r = await API.driveUpload(currentUri, files[i], {
          onProgress: (loaded, total) => {
            task.percent = total > 0 ? Math.round(loaded / total * 100) : 0;
            requestRender();
          },
          signal: task.controller.signal,
        });
        if (r.ok) {
          task.status = 'done'; task.percent = 100;
        } else {
          task.status = 'error'; task.error = r.error;
          toast(`「${task.name}」上传失败：${r.error || '未知错误'}`, 'error');
        }
      } catch (err) {
        if (err.name === 'AbortError') {
          task.status = 'cancelled';
        } else {
          task.status = 'error'; task.error = String(err);
          toast(`「${task.name}」上传失败`, 'error');
        }
      }
      await requestRender();
    }
    if (uploadTasks.every(t => t.status === 'done' || t.status === 'cancelled' || t.status === 'error')) {
      setTimeout(() => { uploadTasks = []; requestRender(); }, 2000);
    }
    await loadClouddrive();
    await requestRender();
    return;
  }

}

export function driveNavigate(uri) {
  currentUri = uri;
  currentUriInitialized = true;
}