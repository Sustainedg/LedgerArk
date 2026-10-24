/* ============================================================
 * 视图：API 测试 —— 交互式接口调试器。
 * ------------------------------------------------------------
 * 页面分三段：
 *   ① 接口列表 —— 后端有哪些接口、各自要什么参数，一眼看全；点一行即填进请求框；
 *   ② 请求 —— 构造请求（方法 / 路径 / 认证方式 / 请求体）并发送；
 *   ③ 响应 —— 状态码、耗时与响应体。
 * 用于：
 *   · 测试刚生成的 API Token 能不能用；
 *   · 调试接口的入参 / 出参；
 *   · 验证 X-Ledger-Id 账本切换是否生效。
 *
 * 请求用当前登录态的 JWT 发送（与页面上其他操作同一套凭证）；
 * 也可切到「用 API Token」模式，粘贴 lat_ token 后用它发请求。
 *
 * ⚠️ 接口清单**不在前端手写**，而是运行时读后端的 `/openapi.json`。
 *    理由不是「省事」，是**手写的清单必然漂移**：这个仓库已经为「文档里的接口
 *    清单与代码对不上」专门配了 `backend/tests/check_doc_counts.py`（它数
 *    `routers/README.md` 里的路径数、`app.openapi()` 的真实数）。前端再抄一份
 *    「我记住的接口」，就是在代码里又埋**第三个**抄写点 —— 而且它连那个脚本都
 *    够不着（脚本只读 `.md`）。`/openapi.json` 由 FastAPI 从**真实路由**生成，
 *    路由一改它当场跟着改，是本页唯一不会撒谎的清单。
 *    （该端点在后端是**明确公开**的：`backend/tests/auth_guard_test.py` 的
 *     `EXACT_NO_AUTH` 里就登记着 `/openapi.json` —— 与 `/docs`、`/redoc` 同类，
 *     所以匿名也能取；这里仍带上当前 JWT，以防将来有人给它加了鉴权。）
 *
 * 不进设置页 —— 它是一个**工具页**，与操作日志 / 凭证明细同级，
 * 放在左侧菜单底部「设置」之上（由 catalog.js 的 VIEWS 声明决定位置）。
 * ============================================================ */
import { API } from '../core/api.js';
import { getToken } from '../core/auth.js';
import { $, escapeHtml } from '../core/dom.js';
import { toast } from '../core/notify.js';

/* 常用接口快捷按钮：点一下填入 method + path，省得手打。
   与下面的接口清单**不是同一份数据** —— 这几个是「不看清单也最常点」的，
   且**不依赖网络**：接口清单取不到时，照样能把请求框填好。 */
const SHORTCUTS = [
  { label: '我的信息', method: 'GET', path: '/api/auth/me' },
  { label: '账本列表', method: 'GET', path: '/api/ledgers' },
  { label: '账户列表', method: 'GET', path: '/api/accounts' },
  { label: '流水列表', method: 'GET', path: '/api/transactions' },
  { label: '币种列表', method: 'GET', path: '/api/currencies' },
  { label: '分组列表', method: 'GET', path: '/api/groups' },
  { label: '标签列表', method: 'GET', path: '/api/tags' },
  { label: '科目树', method: 'GET', path: '/api/accounts?flat=false' },
  { label: 'Token 状态', method: 'GET', path: '/api/auth/api-token' },
  { label: '模块状态', method: 'GET', path: '/api/meta' },
];

function shortcutsHTML() {
  return SHORTCUTS.map(s =>
    `<button class="btn sm" data-sc-method="${s.method}" data-sc-path="${escapeHtml(s.path)}">${escapeHtml(s.label)}</button>`
  ).join('');
}

/* ============================================================
 * 接口清单（目录）：把 /openapi.json 摊平成「一行一个接口」
 * ============================================================ */

/** OpenAPI 里可能出现的方法名。用它把 `paths` 下的**非操作的键**挡在外面 ——
 *  `paths` 的每个条目里除了 `get` / `post` 这些，还可能有 `parameters` /
 *  `summary` / `$ref`；不筛就会渲染出「GET undefined」式的假接口。 */
const HTTP_METHODS = ['get', 'post', 'put', 'patch', 'delete', 'head', 'options'];

/** 请求框下拉里支持的方法（点清单行时按它校验，免得选中值落空）。 */
const METHOD_OPTIONS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'];

/** 清单的**内存缓存**：切走页面再回来不重复下载；「刷新」按钮显式重取。 */
let CATALOG = null;

/** `${METHOD} ${path}` → 该操作。点清单行时靠它取回参数与摘要。 */
let CATALOG_INDEX = new Map();

/** OpenAPI → 扁平的接口数组（保持 `paths` 里的声明顺序 = 后端注册顺序）。 */
function specToOps(spec) {
  const out = [];
  for (const [path, item] of Object.entries(spec.paths || {})) {
    if (!item || typeof item !== 'object') continue;
    /* 路径级 `parameters`（整个路径的方法共用）要与操作级的合并 ——
       FastAPI 现在不这么写，但真出现时漏掉会把「有参数的接口」显示成无参数。 */
    const shared = Array.isArray(item.parameters) ? item.parameters : [];
    for (const [method, op] of Object.entries(item)) {
      if (!HTTP_METHODS.includes(method) || !op || typeof op !== 'object') continue;
      const tags = Array.isArray(op.tags) && op.tags.length ? op.tags : ['未分组'];
      out.push({
        method: method.toUpperCase(),
        path,
        summary: op.summary || op.operationId || '',
        tag: String(tags[0]),
        deprecated: !!op.deprecated,
        params: normalizeParams(shared.concat(Array.isArray(op.parameters) ? op.parameters : [])),
      });
    }
  }
  return out;
}

/** 只留**路径参数与查询参数**（header / cookie 参数在这页没有输入口，
   列出来只会让人以为「填不了就不能调」）。同名同位置的去重。 */
function normalizeParams(raw) {
  const seen = new Set();
  const out = [];
  for (const p of raw) {
    if (!p || !p.name) continue;
    const where = String(p.in || '');
    if (where !== 'path' && where !== 'query') continue;
    const key = `${where}:${p.name}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({
      name: String(p.name),
      where,
      required: !!p.required,
      type: (p.schema && p.schema.type) ? String(p.schema.type) : '',
    });
  }
  return out;
}

/** 按 tag 分组，**保持**首次出现的顺序（= 后端的注册顺序，比字典序更像人的读法）。 */
function groupOps(ops) {
  const groups = new Map();
  for (const op of ops) {
    if (!groups.has(op.tag)) groups.set(op.tag, []);
    groups.get(op.tag).push(op);
  }
  return [...groups.entries()];
}

/** 过滤：方法精确匹配；关键词按**空格切分后逐词都要命中**（AND）。
    单串包含匹配在这里会让人骂娘 —— 搜「账户 余额」时若两个词只中一个也列出来，
    结果集几乎还是全集，等于没筛。 */
function matchOp(op, q, method) {
  if (method && op.method !== method) return false;
  if (!q) return true;
  const hay = `${op.method} ${op.path} ${op.summary} ${op.tag}`.toLowerCase();
  return q.toLowerCase().split(/\s+/).filter(Boolean).every(t => hay.includes(t));
}

function methodClass(m) {
  return { GET: 'get', POST: 'post', PUT: 'put', PATCH: 'patch', DELETE: 'delete' }[m] || 'other';
}

function paramsHTML(op) {
  if (!op.params.length) return '';
  return op.params.map(p => {
    const label = p.where === 'path' ? `{${p.name}}` : `${p.name}${p.required ? '' : '?'}`;
    const title = `${p.where === 'path' ? '路径参数' : '查询参数'}：${p.name}`
      + `${p.required ? '（必填）' : '（可选）'}${p.type ? ` · ${p.type}` : ''}`;
    /* 必填的高亮成警告色：可选参数忘了传只是拿默认值，必填的忘了传是 422。 */
    return `<span class="api-cat-p${p.required ? ' req' : ''}" title="${escapeHtml(title)}">${escapeHtml(label)}</span>`;
  }).join(' ');
}

function opRowHTML(op) {
  return `
    <button type="button" class="api-cat-row" data-cat-key="${escapeHtml(`${op.method} ${op.path}`)}">
      <span class="api-cat-m ${methodClass(op.method)}">${escapeHtml(op.method)}</span>
      <span class="api-cat-main">
        <span class="api-cat-path">${escapeHtml(op.path)}</span>
        ${op.summary ? `<span class="api-cat-sum">${escapeHtml(op.summary)}</span>` : ''}
        ${paramsHTML(op)}
      </span>
      ${op.deprecated ? '<span class="api-cat-dep">已弃用</span>' : ''}
    </button>`;
}

function catalogListHTML(ops, q, method) {
  const hit = ops.filter(op => matchOp(op, q, method));
  if (!hit.length) {
    return `<div class="api-cat-none">没有匹配的接口${q ? `（关键词：${escapeHtml(q)}）` : ''}</div>`;
  }
  return groupOps(hit).map(([tag, list]) => `
    <details class="api-cat-group" open>
      <summary>
        <span class="api-cat-tag">${escapeHtml(tag)}</span>
        <span class="muted small">${list.length}</span>
      </summary>
      ${list.map(opRowHTML).join('')}
    </details>`).join('');
}

/** 取 `/openapi.json`。带上当前 JWT —— 该端点在后端是公开的（`auth_guard_test.py`
    的 `EXACT_NO_AUTH` 登记着它），带不带都能取；带上是为了万一部署时加了鉴权，
    这个页面不至于变成「清单加载失败」而用户不知道为什么。 */
async function fetchOpenAPI() {
  const headers = { 'Accept': 'application/json' };
  const jwt = getToken();
  if (jwt) headers['Authorization'] = `Bearer ${jwt}`;

  let resp;
  try {
    resp = await fetch(API.BASE + '/openapi.json', { headers });
  } catch (err) {
    throw new Error(`连不上后端（${API.BASE || '同源'}）：${(err && err.message) || err}`);
  }
  if (!resp.ok) throw new Error(`GET /openapi.json 返回 ${resp.status} ${resp.statusText}`);

  let spec;
  try { spec = await resp.json(); }
  catch { throw new Error('GET /openapi.json 不是合法 JSON'); }
  if (!spec || !spec.paths || typeof spec.paths !== 'object') {
    throw new Error('响应里没有 paths —— 后端是不是把文档端点关了？');
  }
  return spec;
}

/** 读清单。成功即缓存（返回 `{ ops, error: null, version }`）；
    失败**不缓存成功结果**、但记下 error，下次进页面会再试，「刷新」按钮强制重取。 */
async function loadCatalog(force) {
  if (CATALOG && !force && !CATALOG.error) return CATALOG;
  try {
    const spec = await fetchOpenAPI();
    const ops = specToOps(spec);
    CATALOG_INDEX = new Map(ops.map(op => [`${op.method} ${op.path}`, op]));
    CATALOG = {
      ops,
      error: null,
      version: (spec.info && spec.info.version) ? String(spec.info.version) : '',
    };
  } catch (err) {
    CATALOG = { ops: [], error: (err && err.message) || String(err), version: '' };
  }
  return CATALOG;
}

/* ============================================================
 * 页面
 * ============================================================ */
export async function renderApiTest(view) {
  view.innerHTML = `
    <div class="api-test-layout">
      <!-- 左：接口列表（常驻可见，内部滚动） ——
           原来三段纵向堆叠，清单被压在 44vh 里、点一行就滚走看不见；
           改成左右分栏后清单独占一列，调接口时一眼能扫到全部接口。 -->
      <div class="card api-test-cat" id="api-cat-card">
        <div class="card-h">
          <h3>接口列表</h3>
          <span class="muted small" id="api-cat-meta">读取中…</span>
        </div>

        <div class="api-cat-toolbar">
          <input class="input" id="api-cat-q" type="text"
                 placeholder="搜索路径 / 摘要 / 分组（空格分隔 = 每个词都要命中）" autocomplete="off">
          <div class="api-cat-methods" id="api-cat-methods">
            ${['全部', ...METHOD_OPTIONS].map((m, i) =>
              `<button type="button" class="chip${i === 0 ? ' on' : ''}" data-cat-method="${i === 0 ? '' : m}">${m}</button>`
            ).join('')}
          </div>
          <button type="button" class="btn sm" id="api-cat-collapse">全部收起</button>
          <button type="button" class="btn sm" id="api-cat-reload" title="重新读取 /openapi.json">刷新</button>
        </div>

        <div class="api-cat-list" id="api-cat-list">
          <div class="api-cat-none">正在读取后端 /openapi.json…</div>
        </div>

        <div class="muted small api-cat-foot">
          清单来自后端 <b>/openapi.json</b>（FastAPI 按真实路由生成，随代码自动更新）；
          点一行即把方法 + 路径填进右侧请求框，<b>不会自动发送</b>。
        </div>
      </div>

      <!-- 右：请求 + 响应 -->
      <div class="api-test-side">
        <div class="card" id="api-req-card">
          <div class="card-h">
            <h3>请求</h3>
            <span class="muted small">构造 → 发送 → 查看响应</span>
          </div>

          <div class="field">
            <label>快捷接口</label>
            <div class="row" style="gap:6px;flex-wrap:wrap">
              ${shortcutsHTML()}
            </div>
          </div>

          <div class="sep"></div>

          <div class="field">
            <label>请求</label>
            <div class="row" style="gap:8px;align-items:flex-start">
              <select class="input" id="api-method" style="width:120px;flex:none">
                <option value="GET">GET</option>
                <option value="POST">POST</option>
                <option value="PUT">PUT</option>
                <option value="PATCH">PATCH</option>
                <option value="DELETE">DELETE</option>
              </select>
              <input class="input" id="api-path" type="text" placeholder="/api/auth/me" value="/api/auth/me" autocomplete="off" style="flex:1">
              <button class="btn primary" id="api-send" style="white-space:nowrap">发送</button>
            </div>
          </div>

          <div class="grid grid-2" style="margin-top:10px">
            <div class="field">
              <label>认证方式</label>
              <select class="input" id="api-auth-mode">
                <option value="jwt">登录态 JWT（当前用户）</option>
                <option value="token">API Token（粘贴 lat_ 开头的 token）</option>
                <option value="none">无认证</option>
              </select>
            </div>
            <div class="field">
              <label>X-Ledger-Id（可选，指定目标账本）</label>
              <input class="input" id="api-ledger-id" type="text" placeholder="留空 = 用当前默认账本" autocomplete="off">
            </div>
          </div>

          <div class="field" id="api-token-field" style="display:none">
            <label>API Token</label>
            <input class="input" id="api-token-input" type="text" placeholder="lat_xxxxxxxx..." autocomplete="off" style="font-family:monospace">
          </div>

          <div class="field" id="api-body-field" style="display:none">
            <label>请求体（JSON）</label>
            <textarea class="input" id="api-body" rows="6" placeholder='{"key": "value"}' style="font-family:monospace;font-size:13px"></textarea>
          </div>
        </div>

        <div class="card api-test-resp-card">
          <div class="card-h">
            <h3>响应</h3>
            <span id="api-status-badge" class="muted small">尚未发送</span>
          </div>
          <div id="api-response" class="empty">点击「发送」查看响应</div>
        </div>
      </div>
    </div>
  `;

  /* —— 交互绑定 —— */

  const methodSel = $('#api-method');
  const pathInput = $('#api-path');
  const authModeSel = $('#api-auth-mode');
  const tokenField = $('#api-token-field');
  const tokenInput = $('#api-token-input');
  const ledgerIdInput = $('#api-ledger-id');
  const bodyField = $('#api-body-field');
  const bodyInput = $('#api-body');
  const sendBtn = $('#api-send');
  const responseEl = $('#api-response');
  const statusBadge = $('#api-status-badge');
  const reqCard = $('#api-req-card');

  /* 方法切换 → 显隐请求体 */
  const updateBodyVisibility = () => {
    bodyField.style.display = methodSel.value === 'GET' ? 'none' : '';
  };
  methodSel.addEventListener('change', updateBodyVisibility);
  updateBodyVisibility();

  /* 认证方式切换 → 显隐 token 输入 */
  authModeSel.addEventListener('change', () => {
    tokenField.style.display = authModeSel.value === 'token' ? '' : 'none';
  });

  /* 快捷按钮 */
  view.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-sc-method]');
    if (!btn) return;
    methodSel.value = btn.dataset.scMethod;
    pathInput.value = btn.dataset.scPath;
    updateBodyVisibility();
  });

  /* 发送按钮 */
  sendBtn.addEventListener('click', async () => {
    const method = methodSel.value;
    const path = pathInput.value.trim();
    if (!path) { toast('请输入请求路径', 'error'); return; }

    const authMode = authModeSel.value;
    const headers = { 'Accept': 'application/json' };

    if (authMode === 'jwt') {
      const jwt = getToken();
      if (jwt) headers['Authorization'] = `Bearer ${jwt}`;
    } else if (authMode === 'token') {
      const token = tokenInput.value.trim();
      if (!token) { toast('请输入 API Token', 'error'); return; }
      headers['Authorization'] = `Bearer ${token}`;
    }

    const ledgerId = ledgerIdInput.value.trim();
    if (ledgerId) headers['X-Ledger-Id'] = ledgerId;

    let body = undefined;
    if (method !== 'GET') {
      const raw = bodyInput.value.trim();
      if (raw) {
        try { body = JSON.parse(raw); }
        catch { toast('请求体不是合法 JSON', 'error'); return; }
        headers['Content-Type'] = 'application/json';
      }
    }

    responseEl.innerHTML = '<div class="empty">发送中…</div>';
    statusBadge.textContent = '发送中…';
    statusBadge.className = 'muted small';

    const startTime = performance.now();
    let resp;
    try {
      resp = await fetch(API.BASE + path, {
        method,
        headers,
        body: body !== undefined ? JSON.stringify(body) : undefined,
      });
    } catch (err) {
      const elapsed = Math.round(performance.now() - startTime);
      statusBadge.textContent = `连接失败 · ${elapsed}ms`;
      statusBadge.className = 'badge warn';
      responseEl.innerHTML = `<pre class="api-resp error">${escapeHtml(err.message || String(err))}</pre>`;
      return;
    }

    const elapsed = Math.round(performance.now() - startTime);
    const text = await resp.text();
    let data;
    let formatted;
    if (text) {
      try {
        data = JSON.parse(text);
        formatted = JSON.stringify(data, null, 2);
      } catch {
        formatted = text;
      }
    } else {
      formatted = '(空响应体)';
    }

    /* 状态码着色 */
    const ok = resp.status >= 200 && resp.status < 300;
    const statusClass = ok ? 'success' : (resp.status >= 400 && resp.status < 500 ? 'warn' : 'error');
    statusBadge.textContent = `${resp.status} ${resp.statusText} · ${elapsed}ms`;
    statusBadge.className = `badge ${statusClass}`;

    /* 响应头（只展示几个关键的） */
    const interestingHeaders = ['content-type', 'x-ledger-id', 'content-length'];
    const headerLines = [];
    for (const [k, v] of resp.headers.entries()) {
      if (interestingHeaders.includes(k.toLowerCase())) {
        headerLines.push(`${k}: ${v}`);
      }
    }

    responseEl.innerHTML = `
      ${headerLines.length ? `<div class="muted small" style="margin-bottom:8px">${escapeHtml(headerLines.join(' · '))}</div>` : ''}
      <pre class="api-resp ${ok ? '' : 'error'}">${escapeHtml(formatted)}</pre>
    `;
  });

  /* —— 接口清单 ——
     监听器挂在新创建的容器上（而不是 `view`）：本视图每次进入都会重新渲染，
     挂 `view` 会随每次渲染**累积**一份监听器（同一个元素不会被替换）。 */
  const catList = $('#api-cat-list');
  const catMeta = $('#api-cat-meta');
  const catQ = $('#api-cat-q');
  const catMethods = $('#api-cat-methods');
  const catCollapse = $('#api-cat-collapse');
  const catReload = $('#api-cat-reload');

  const catFilter = { q: '', method: '' };

  const paintCatalog = () => {
    if (!CATALOG || !CATALOG.ops.length) return;   /* 错误态 / 读取中由别处负责 */
    const ops = CATALOG.ops;
    const groups = groupOps(ops).length;
    const hit = ops.filter(op => matchOp(op, catFilter.q, catFilter.method)).length;
    catMeta.textContent = `共 ${ops.length} 条 · ${groups} 组`
      + (hit === ops.length ? '' : ` · 命中 ${hit} 条`)
      + (CATALOG.version ? ` · 后端 ${CATALOG.version}` : '');
    catList.innerHTML = catalogListHTML(ops, catFilter.q, catFilter.method);
  };

  const paintCatalogError = (msg) => {
    catMeta.textContent = '读取失败';
    catList.innerHTML = `
      <div class="api-cat-none">
        读不到接口清单：${escapeHtml(msg)}<br>
        下面的请求框照样能用（「快捷接口」那几个按钮不依赖清单）。
      </div>`;
  };

  const refreshCatalog = async (force) => {
    const cached = CATALOG && !force && !CATALOG.error;
    if (!cached) {
      catMeta.textContent = '读取中…';
      catList.innerHTML = '<div class="api-cat-none">正在读取后端 /openapi.json…</div>';
    }
    const res = await loadCatalog(force);
    if (res.error) paintCatalogError(res.error);
    else paintCatalog();
  };

  catQ.addEventListener('input', () => {
    catFilter.q = catQ.value.trim();
    paintCatalog();
  });

  catMethods.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-cat-method]');
    if (!btn) return;
    catFilter.method = btn.dataset.catMethod;
    for (const b of catMethods.querySelectorAll('[data-cat-method]')) b.classList.toggle('on', b === btn);
    paintCatalog();
  });

  /* 分组默认全开（清单是给人**看**的，默认收起来等于又藏了一遍）；
     这一按钮在有任一组开着时收起、全收起时展开 —— 判据来自当前 DOM，不另存状态。 */
  catCollapse.addEventListener('click', () => {
    const groups = catList.querySelectorAll('details');
    if (!groups.length) return;
    const anyOpen = [...groups].some(d => d.open);
    groups.forEach(d => { d.open = !anyOpen; });
    catCollapse.textContent = anyOpen ? '全部展开' : '全部收起';
  });

  catReload.addEventListener('click', () => refreshCatalog(true));

  /* 点一行 → 填进请求框（**只填不发**：发送是显式动作，误触不该打出一个写请求） */
  catList.addEventListener('click', (e) => {
    const row = e.target.closest('[data-cat-key]');
    if (!row) return;
    const op = CATALOG_INDEX.get(row.dataset.catKey);
    if (!op) return;

    if (METHOD_OPTIONS.includes(op.method)) {
      methodSel.value = op.method;
    } else {
      toast(`本页的请求框没有 ${op.method} 选项，已只填入路径`, 'error');
    }
    pathInput.value = op.path;
    updateBodyVisibility();

    const pathParams = op.params.filter(p => p.where === 'path');
    const queryParams = op.params.filter(p => p.where === 'query');
    const hints = [];
    if (pathParams.length) hints.push(`路径参数 ${pathParams.map(p => `{${p.name}}`).join(' ')} 要换成真实值`);
    if (queryParams.length) hints.push(`查询参数 ${queryParams.map(p => p.name + (p.required ? '（必填）' : '')).join('、')}`);
    toast(hints.length ? `已填入 ${op.method} ${op.path} —— ${hints.join('；')}` : `已填入 ${op.method} ${op.path}`);

    /* 分栏布局下请求框就在右侧，不再 scrollIntoView ——
       滚动反而会把左侧清单顶出视口，正好与「方便查看清单」的目的相反。 */
    pathInput.focus();
  });

  /* 清单在后台拉：先把请求 / 响应两段渲染出来，清单到了再填进去。
     命中缓存时（同一次会话里第二次进这个页面）是同步完成的，不会有闪烁。 */
  refreshCatalog(false);
}