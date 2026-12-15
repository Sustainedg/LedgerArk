// AI生成
/* ============================================================
 * LedgerArk · 后端接口客户端
 * ------------------------------------------------------------
 * 前端**唯一**的数据出入口。所有读写都经由此处，
 * 页面代码里不再出现任何 localStorage / 业务计算。
 *
 * 约定：
 *   - 接口一律返回 JSON，业务错误以 HTTP 4xx/5xx + {detail} 表达
 *   - 后端字段名与前端一致（camelCase），无需再做映射
 * ============================================================ */
'use strict';

import { getToken } from './auth.js';
import { announceRecompute } from './notify.js';

export const API = (() => {
  /* 同源部署时留空；独立部署时改成后端地址，如 'http://127.0.0.1:8000' */
  const BASE = window.LEDGER_API_BASE || '';

  class ApiError extends Error {
    constructor(message, status, path) {
      super(message);
      this.name = 'ApiError';
      this.status = status;
      this.path = path;
    }
  }

  async function request(method, path, body) {
    const init = {
      method,
      headers: { 'Accept': 'application/json' },
    };
    const token = getToken();
    if (token) init.headers['Authorization'] = `Bearer ${token}`;
    if (body !== undefined && body !== null) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(body);
    }

    let resp;
    try {
      resp = await fetch(BASE + path, init);
    } catch (err) {
      throw new ApiError(`无法连接后端服务（${BASE || '同源'}）`, 0, path);
    }

    const text = await resp.text();
    let data = null;
    if (text) {
      try { data = JSON.parse(text); } catch { data = text; }
    }

    if (!resp.ok) {
      const detail = (data && (data.detail || data.message)) || resp.statusText || '请求失败';
      const message = typeof detail === 'string'
        ? detail
        : (Array.isArray(detail) ? detail.map(d => d.msg || JSON.stringify(d)).join('；') : JSON.stringify(detail));
      const err = new ApiError(message, resp.status, path);
      /* 稳定业务错误码：前端按 code 映射文案，绝不匹配中文 detail。 */
      if (data && data.code) err.code = data.code;
      /* 重算校验失败的结构化原因（`recompute.failedAt` + 起止月份）挂在错误对象上，
       * 交给 `notify.js::handleError` 渲染 —— 比只吐一句 detail 更可读（AC-8）。 */
      if (data && data.recompute) err.recompute = data.recompute;
      throw err;
    }
    /* 所有写接口的出参都可能带 `recompute` 信封（架构 §10.1/§10.2）。
     * 在这里**统一**播报，页面代码不必逐个接口处理 —— 「漏一个页面就看不到范围」
     * 这条静默失效因此不可能发生。前端不自算范围，只用后端给的字段（§9.3）。 */
    if (data && data.recompute) announceRecompute(data.recompute);
    return data;
  }

  function qs(params) {
    if (!params) return '';
    const sp = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v === undefined || v === null || v === '') return;
      if (Array.isArray(v)) v.forEach(item => sp.append(k, item));
      else sp.append(k, v);
    });
    const s = sp.toString();
    return s ? `?${s}` : '';
  }

  const get = (path, params) => request('GET', path + qs(params));
  const post = (path, body) => request('POST', path, body ?? {});
  const put = (path, body) => request('PUT', path, body ?? {});
  const patch = (path, body) => request('PATCH', path, body ?? {});
  /* body 可选（2026-10-20 双布局）：DELETE /panels/{id}/layout 带 {mobile:true}
   * 分盘清空手机布局。绝大多数 DELETE 不传 body，行为与原先完全一致。 */
  const del = (path, body) => request('DELETE', path, body ?? undefined);

  /* ------------------------------------------------------------
   * MCP：把本服务当 MCP Server 用时，取它的工具清单
   * ------------------------------------------------------------
   * 「MCP 配置」页（`views/mcp.js`）自己也是一次 MCP 客户端往返：它要展示
   * **这个端点提供哪些工具**，而唯一的真相源就是端点自己的 `tools/list`。
   * 清单**不在前端手写** —— 与 `views/api-test.js` 读 `/openapi.json` 是同一条
   * 理由：手写必然漂移，且漂移了没有任何断言会拦住。
   *
   * 路径拎成常量：页面给用户复制的 YAML 里也写这个地址，两处各写一遍字符串
   * 就是两个抄写点（改一处忘一处 ⇒ 复制出来的配置指向 404）。
   * ------------------------------------------------------------ */
  const MCP_PATH = '/api/mcp';
  /** 客户端声明的协议版本。服务端在 `initialize` 里回它自己认的版本，
   *  这里以**服务端回的**为准（见 `mcpToolsList` 把它记进上下文）。 */
  const MCP_PROTOCOL_VERSION = '2025-06-18';

  class McpError extends Error {
    constructor(message, status) {
      super(message);
      this.name = 'McpError';
      this.status = status;
    }
  }

  /** Streamable HTTP 的响应体有**两种合法形态**：单个 JSON 对象，或一条 SSE 流
   *  （每条事件一行 `data: {...}`）。不按 content-type 分派的话，走 SSE 的服务端
   *  会让这里拿到一整段 `event:` / `data:` 开头的**非 JSON 文本** ——
   *  表现为「解析失败」，而其实响应完全正常。 */
  function decodeMcpBody(raw, ctype, wantId) {
    if (ctype.includes('text/event-stream')) {
      const frames = [];
      for (const line of raw.split('\n')) {
        if (!line.startsWith('data:')) continue;
        const payload = line.slice(5).trim();
        if (!payload || payload === '[DONE]') continue;
        try { frames.push(JSON.parse(payload)); } catch { /* 半截帧 / keep-alive 注释行 */ }
      }
      /* 同一 id 的那一条才是本次请求的响应；通知帧没有 id，不能被当成结果。 */
      return frames.find(f => f && f.id === wantId)
        || frames.find(f => f && (f.result || f.error))
        || null;
    }
    if (!raw) return null;
    try { return JSON.parse(raw); } catch { return null; }
  }

  return {
    ApiError,
    BASE,
    request, get, post, put, patch, del,

    /* ---------- 认证 ---------- */
    setupStatus: () => get('/api/auth/setup-status'),
    register: (username, password, displayName) => post('/api/auth/register', { username, password, displayName }),
    login: (username, password) => post('/api/auth/login', { username, password }),
    me: () => get('/api/auth/me'),
    updateMe: (data) => request('PUT', '/api/auth/me', data),
    uploadAvatar: (file) => {
      const formData = new FormData();
      formData.append('file', file);
      const token = getToken();
      const init = { method: 'POST', headers: {}, body: formData };
      if (token) init.headers['Authorization'] = `Bearer ${token}`;
      return fetch(BASE + '/api/auth/avatar', init).then(async resp => {
        const text = await resp.text();
        let data = null;
        if (text) { try { data = JSON.parse(text); } catch { data = text; } }
        if (!resp.ok) {
          const detail = (data && (data.detail || data.message)) || resp.statusText || '请求失败';
          throw new ApiError(detail, resp.status, '/api/auth/avatar');
        }
        return data;
      });
    },

    /* ---------- 个人 API Token ---------- */
    apiTokenStatus: () => get('/api/auth/api-token'),
    apiTokenCreate: () => post('/api/auth/api-token'),
    apiTokenRevoke: () => del('/api/auth/api-token'),

    /* ---------- 用户管理 ---------- */
    users: () => get('/api/users'),
    userModules: () => get('/api/users/modules'),
    createUser: (body) => post('/api/users', body),
    updateUserStatus: (id, isActive) => patch(`/api/users/${id}/status`, { isActive }),
    updateUser: (id, body) => patch(`/api/users/${id}`, body),
    deleteUser: (id) => del(`/api/users/${id}`),

    /* ---------- 元信息 ---------- */
    meta: () => get('/api/meta'),
    /* 版本历史（设置 → 系统设置 → 系统信息 → 「版本历史」按钮那一页）。
       数据源是后端 core/changelog.py，与版本号同处一个目录 —— 前端**不存副本**，
       否则「当前版本」与「最新一条记录」会各自漂移（见该模块开头说明）。 */
    versionHistory: () => get('/api/meta/version-history'),
    /* 系统架构（设置 → 系统信息 →「系统架构」）。清单固定五份；正文服务端渲染
       并消毒，前端只消费返回的 html / outline，不读 /docs、不解析 Markdown。 */
    architectureDocs: () => get('/api/meta/architecture'),
    architectureDoc: (id) => get(`/api/meta/architecture/${encodeURIComponent(id)}`),
    /* 数据库设定总览：当前后端 / 待生效驱动 / 可切换项（设置页「数据库」标签） */
    dbInfo: () => get('/api/db/info'),
    /* 系统更新：检测远程是否有新版本 + 一键更新（管理员）。
       判据是 GitHub Release —— 只有**发布出去的版本**才算更新，
       main 分支上的日常提交不触发（见 backend/app/core/selfupdate.py）。 */
    checkUpdate: () => get('/api/system/check-update'),
    performUpdate: (confirm = true) => post('/api/system/update', { confirm }),
    /* 回滚到旧版本：本地有该版本目录时直接切指针（离线可用），
       本地没有则从 GitHub 下载那个 tag 的产物。 */
    performRollback: (version = null) => post('/api/system/rollback', { confirm: true, version }),
    /* 切换驱动只写 config.yaml，重启后才生效；不换当前进程的库 */
    dbSwitchDriver: (driver) => request('PUT', '/api/db/driver', { driver }),
    /* 探测目标库连通性（只读） */
    dbTest: (driver) => post('/api/db/test', { driver }),
    /* 清除账本数据：不可撤销，必须显式 confirm */
    dbPurge: () => post('/api/db/purge', { confirm: true }),
    /* 云存储配置：保存（写 config.yaml，重启后生效）与测试连接（不写配置）。
       ⚠️ 与 dbSwitchDriver 同一模式：只改配置文件，当前进程不跟着换。
       password 传空串 = 清空，省略 = 不动（后端按 None / "" 区分）。 */
    storageConfig: (body) => put('/api/attachments/storage-config', body),
    storageTest: (body) => post('/api/attachments/storage-test', body),
    /* 云盘管理（WebDAV）：列文件 / 上传 / 下载链接 / 删除 / 重命名 / 建文件夹 */
    driveList: (uri, page, pageSize) => get('/api/attachments/drive/files', { uri, page, pageSize }),
    driveUpload: (uri, file, { onProgress, signal } = {}) => {
      return new Promise((resolve, reject) => {
        const fd = new FormData();
        fd.append('file', file);
        const url = BASE + '/api/attachments/drive/upload?uri=' + encodeURIComponent(uri);
        const xhr = new XMLHttpRequest();
        xhr.open('POST', url);
        xhr.setRequestHeader('Authorization', 'Bearer ' + getToken());
        xhr.upload.onprogress = e => {
          if (e.lengthComputable && onProgress) onProgress(e.loaded, e.total);
        };
        xhr.onload = () => {
          try { resolve(JSON.parse(xhr.responseText)); }
          catch { resolve({ ok: false, error: '解析响应失败' }); }
        };
        xhr.onerror = () => resolve({ ok: false, error: '网络错误' });
        xhr.onabort = () => reject(new DOMException('Aborted', 'AbortError'));
        if (signal) {
          if (signal.aborted) { xhr.abort(); return; }
          signal.addEventListener('abort', () => xhr.abort());
        }
        xhr.send(fd);
      });
    },
    driveDownloadUrl: (uris) => post('/api/attachments/drive/download-url', { uris }),
    driveDelete: (uris) => request('DELETE', '/api/attachments/drive/files', { uris }),
    driveRename: (uri, newName) => post('/api/attachments/drive/rename', { uri, newName }),
    driveMkdir: (uri) => post('/api/attachments/drive/mkdir', { uri }),
    /* WebDAV 文件查看：后端流式代理（fetch + blob + createObjectURL）。
       WebDAV 文件 URL 需凭据，不能直接 window.open 给浏览器（会 401）。
       返回 {ok, url, error}，url 是 blob URL，调用方 window.open(url)。 */
    driveStreamView: async (uri) => {
      try {
        const resp = await fetch(BASE + '/api/attachments/drive/stream?uri=' + encodeURIComponent(uri), {
          headers: { 'Authorization': 'Bearer ' + getToken() },
        });
        if (!resp.ok) {
          const text = await resp.text();
          let detail = text;
          try { detail = JSON.parse(text).detail || text; } catch {}
          return { ok: false, error: detail };
        }
        const blob = await resp.blob();
        return { ok: true, url: URL.createObjectURL(blob) };
      } catch (err) {
        return { ok: false, error: String(err) };
      }
    },
    /* 附件核心：上传（后端中转）/ 列表 / 删除 / 预览 URL。
       上传走 multipart/form-data，后端按 storage.engine 分派（local 落盘 / webdav PUT）。
       refType+refId 是多态关联，如 ('transaction', 't_xxx') 绑定到某笔流水。
       albumId 可选：附件分组，**目前只有资产模块用**（合同 / 发票 / 保单各归一档）。
       新建资产时分组还没有真实 id，先传前端临时键（t1/t2…），资产存好后
       用 attachmentRebind 的 albumMap 换成真实分组 id。 */
    attachmentUpload: (file, refType, refId, opts, signal) => {
      /* `opts` 两种形态都收：
         · 新写法 `{ albumId }` —— 附件分组（只有资产模块用）
         · 旧写法直接传 AbortSignal —— 流水 / 待办 / 衣柜三个模块还在这么调，
           少改一处是一处，真要改也该由各自单独做（它们不传分组，多一个
           位置参数就是无声的错位 bug）。 */
      const o = (opts && typeof opts === 'object' && !(opts instanceof AbortSignal)) ? opts : {};
      const sig = (opts instanceof AbortSignal) ? opts : signal;
      const fd = new FormData();
      fd.append('file', file);
      const params = new URLSearchParams({ refType, refId });
      if (o.albumId) params.set('albumId', o.albumId);
      return fetch(`${BASE}/api/attachments/upload?${params}`, {
        method: 'POST', headers: { 'Authorization': 'Bearer ' + getToken() }, body: fd, signal: sig,
      }).then(async r => {
        const data = await r.json();
        if (!r.ok) throw new ApiError(data.detail || '附件上传失败', r.status, '/api/attachments/upload');
        return data;
      });
    },
    attachmentsList: (refType, refId) => get('/api/attachments', { refType, refId }),
    attachmentDelete: (id) => del(`/api/attachments/${id}`),
    attachmentViewUrl: (id) => `${BASE}/api/attachments/${id}/view`,
    /* 临时 refId 归位到真实 id。
       albumMap    —— {前端临时分组键: 真实分组 id}，换掉上传时的临时键。
       albumAssign —— {附件id: 分组id或null}，**优先级更高**：新建资产时用户可以在
                      弹窗里拖动附件换组，那时改动只在前端内存（资产还不存在，
                      打不了 API），这份清单是那次拖拽唯一能落库的途径。 */
    attachmentRebind: (refType, fromRefId, toRefId, albumMap, albumAssign) =>
      post('/api/attachments/rebind', {
        refType, fromRefId, toRefId, albumMap: albumMap || {}, albumAssign: albumAssign || {},
      }),
    /* 附件存储占用统计（设置页「附件占用」卡片）：作用域同列表接口（当前账本/用户） */
    attachmentStorageStats: () => get('/api/attachments/storage-stats'),
    /* 功能模块开关（设置页「模块管理」标签）。
       ⚠️ 与上面那组「数据库设定」的关键差别：切换驱动是「写配置 + 重启生效」，
       而这里是「写配置 + **本进程立即生效**」—— 后端会把该模块的路由从运行期
       路由表里摘掉 / 装回，所以关停后 `/api/investment` 立刻变 404。 */
    modules: () => get('/api/modules'),
    moduleToggle: (name, enabled) => request('PUT', '/api/modules', { name, enabled }),
    cyclePreview: (params) => get('/api/meta/cycle-preview', params),
    /* 兑币折算预览：汇率与折本位币口径与落库一致，仅推算不落库 */
    fxPreview: (params) => get('/api/meta/fx-preview', params),
    /* 分期还款试算：后端同一套排期算法，仅推算不落库（表单项是**百分数**，
       调用前必须自己换算成小数，见 forms/installment.js） */
    planPreview: (params) => get('/api/meta/plan-preview', params),

    /* ---------- 状态 ---------- */
    state: () => get('/api/state'),
    exportState: async () => {
      const init = { headers: { 'Accept': 'application/zip' } };
      const token = getToken();
      if (token) init.headers['Authorization'] = `Bearer ${token}`;
      const resp = await fetch(BASE + '/api/state/export', init);
      if (!resp.ok) {
        const text = await resp.text();
        let detail = text;
        try { detail = JSON.parse(text).detail || text; } catch {}
        throw new ApiError(detail || resp.statusText, resp.status, '/api/state/export');
      }
      return resp.blob();
    },
    importStateFile: async (file) => {
      const fd = new FormData();
      fd.append('file', file);
      const init = {
        method: 'POST',
        headers: { 'Accept': 'application/json' },
        body: fd,
      };
      const token = getToken();
      if (token) init.headers['Authorization'] = `Bearer ${token}`;
      const resp = await fetch(BASE + '/api/state/import', init);
      const text = await resp.text();
      let data = null;
      if (text) { try { data = JSON.parse(text); } catch { data = text; } }
      if (!resp.ok) {
        const detail = (data && (data.detail || data.message)) || resp.statusText || '导入失败';
        throw new ApiError(typeof detail === 'string' ? detail : JSON.stringify(detail), resp.status, '/api/state/import');
      }
      return data;
    },
    resetDemo: () => post('/api/state/reset-demo'),
    clearAll: () => post('/api/state/clear'),

    /* ---------- 聚合 ---------- */
    /* ⚠️ 曾经这里还有一个 `stats()`（`GET /api/stats`）—— 它服务的「统计」页
       2026-10-14 整页移除，客户端方法随之删掉。后端那个**聚合接口保留**
       （AI 面板取数 / 冒烟测试都在用），只是前端不再有页面消费它。 */
    dashboard: () => get('/api/dashboard'),
    fxPnl: (params) => get('/api/fx-pnl', params),
    /* 负债管理页（个人账本）：按交易对象归组的往来欠款读模型 + 逐对象明细。
       两个接口都是纯读；企业 / 团队账本访问会拿到 404（按设计不适用），
       registry 的 guard 已按账本类型拦在取数之前。 */
    liabilities: () => get('/api/liabilities'),
    liabilitiesDetail: partyId => get(`/api/liabilities/${partyId}`),
    /* 投资模块读模型：范围（含被排除的持仓及原因）+ 持仓 / 现金 / 投资分析 /
       收益率 / 已实现 / 待实现，一次取齐。
       ⚠️ **这个接口会被关停**：`modules.investment=false` 时后端不注册路由，
       这里会拿到 404（不是 500）。调用方（registry 的 `guard`）必须先判
       `moduleEnabled('investment')`，别指望 catch 兜底 —— 404 是正常姿态，不是故障。 */
    investment: () => get('/api/investment'),
    /* 投资 · 收益率明细表：逐日 / 逐月 / 逐年，**分页由后端完成**。
       它单独走一个口子（而不是塞进上面的聚合接口）是因为「按页取数」：
       明细表逐日展开有上千行，而每一行都要独立回放一次组合估值，
       一次全取等于让分页只省渲染、不省数据库。
       返回 { grain, page, size, pages, total, start, end, items[] }。 */
    investmentReturnsSeries: (params) => get('/api/investment/returns/series', params),

    /* ---------- 分录（账务口径：试算平衡 / 凭证明细） ---------- */
    trialBalance: (params) => get('/api/journal/trial-balance', params),
    journalEntries: (params) => get('/api/journal/entries', params),

    /* ---------- 财务报表（可关停模块：modules.financial_statements） ---------- */
    /* 资产负债表：资产 = 负债 + 权益。资产按市值，备抵科目作减项，未实现损益单列。
       ⚠️ 关停时后端不注册路由，这里拿到 404（不是 500）——
       registry 的 guard 先判 moduleEnabled，别指望 catch 兜底。 */
    balanceSheet: (params) => get('/api/financial_statements/balance-sheet', params),
    /* 利润表：收入 − 支出 = 本期净利润。支持 period / from / to 区间。 */
    incomeStatement: (params) => get('/api/financial_statements/income-statement', params),
    /* 现金流量表（直接法）：经营活动 / 投资活动 / 筹资活动。支持 period / from / to 区间。 */
    cashFlow: (params) => get('/api/financial_statements/cash-flow', params),

    /* ---------- 账户 ---------- */
    accounts: (params) => get('/api/accounts', params),
    /* 账户对账页数据源：某账单周期的收支汇总 + 逐笔流水 + 核对状态。
       传 `on` 锚点日期看指定周期，不传就是「本期」（周期推算全在后端）。 */
    reconBoard: (id, params) => get(`/api/accounts/${id}/recon-board`, params),
    /* 账户详情页数据源：整户的资产构成（按资产类型归组的 `assetGroups`）、
       本期账单、最近流水、对账记录 —— 一次取齐，页面只负责画。 */
    accountOverview: (id) => get(`/api/accounts/${id}/overview`),
    createAccount: (body) => post('/api/accounts', body),
    updateAccount: (id, body) => patch(`/api/accounts/${id}`, body),
    deleteAccount: (id) => del(`/api/accounts/${id}`),
    archiveAccount: (id) => post(`/api/accounts/${id}/archive`),

    /* ---------- 流水 ---------- */
    transactions: (params) => get('/api/transactions', params),
    createTransaction: (body) => post('/api/transactions', body),
    updateTransaction: (id, body) => patch(`/api/transactions/${id}`, body),
    deleteTransaction: (id) => del(`/api/transactions/${id}`),
    /* 借贷记账凭证（企业账本「记一笔」）：N 借 M 贷，借贷合计由后端按本位币校验 */
    createVoucher: (body) => post('/api/vouchers', body),
    updateVoucher: (id, body) => patch(`/api/vouchers/${id}`, body),
    deleteVoucher: (id) => del(`/api/vouchers/${id}`),
    /* 发票管理（企业账本专属）：销项 / 进项 / 费用小票 */
    invoices: (params) => get('/api/invoices', params),
    /* 月末结账：列表 / 预览 / 结账 / 反结账。金额、顺序和权限全部由后端给出，
       前端只转发与渲染。 */
    closings: () => get('/api/closings'),
    closingPreview: (period) => get('/api/closings/preview', { period }),
    closePeriod: (body) => post('/api/closings', body),
    reopenPeriod: (period) => del(`/api/closings/${encodeURIComponent(period)}`),
    createInvoice: (body) => post('/api/invoices', body),
    getInvoice: (id) => get(`/api/invoices/${id}`),
    updateInvoice: (id, body) => patch(`/api/invoices/${id}`, body),
    deleteInvoice: (id) => del(`/api/invoices/${id}`),
    /* 批量删除 = 软删除，进回收站，可恢复。传 { ids } 或 { filter }（filter 优先） */
    batchDeleteTransactions: (body) => post('/api/transactions/batch-delete', body),
    /* 回收站 */
    trash: (params) => get('/api/transactions/trash', params),
    restoreTransactions: (body) => post('/api/transactions/batch-restore', body),
    /* 彻底删除，不可恢复；传 { ids } 或 { all: true } */
    purgeTransactions: (body) => post('/api/transactions/batch-purge', body),
    /* 导出流水（format=json|csv），返回 Blob */
    exportTransactions: async (params) => {
      const token = getToken();
      const init = { headers: { 'Accept': 'application/json' } };
      if (token) init.headers['Authorization'] = `Bearer ${token}`;
      const resp = await fetch(BASE + '/api/transactions/export' + qs(params), init);
      if (!resp.ok) {
        const text = await resp.text();
        let detail = text;
        try { detail = JSON.parse(text).detail || text; } catch {}
        throw new ApiError(detail, resp.status, '/api/transactions/export');
      }
      return resp.blob();
    },
    /* 导入流水（format=json|csv），传 { items: [...] } */
    importTransactions: (body, format = 'json') =>
      post(`/api/transactions/import?format=${format}`, body),

    /* ---------- 分组 / 标签 / 对象 / 币种 ---------- */
    groups: () => get('/api/groups'),
    createGroup: (body) => post('/api/groups', body),
    updateGroup: (id, body) => patch(`/api/groups/${id}`, body),
    deleteGroup: (id) => del(`/api/groups/${id}`),

    tags: () => get('/api/tags'),
    createTag: (body) => post('/api/tags', body),
    updateTag: (id, body) => patch(`/api/tags/${id}`, body),
    deleteTag: (id) => del(`/api/tags/${id}`),

    parties: () => get('/api/parties'),
    createParty: (body) => post('/api/parties', body),
    updateParty: (id, body) => patch(`/api/parties/${id}`, body),
    deleteParty: (id) => del(`/api/parties/${id}`),

    currencies: () => get('/api/currencies'),
    createCurrency: (body) => post('/api/currencies', body),
    updateCurrency: (code, body) => patch(`/api/currencies/${code}`, body),
    deleteCurrency: (code) => del(`/api/currencies/${code}`),

    /* 标的类型目录：债券/基金/股票/期货是默认项，用户可在设置页增删改。
       code 是主键、创建后不可改（改了等于改写历史流水归类），只能改 name/sort。
       list 带 usageCount（该类型被多少标的引用），>0 时删除会被后端 400 拒绝。 */
    instrumentKinds: () => get('/api/instrument-kinds'),
    createInstrumentKind: (body) => post('/api/instrument-kinds', body),
    updateInstrumentKind: (code, body) => patch(`/api/instrument-kinds/${code}`, body),
    deleteInstrumentKind: (code) => del(`/api/instrument-kinds/${code}`),

    /* ---------- 分期 ---------- */
    installments: (params) => get('/api/installments', params),
    createInstallment: (body) => post('/api/installments', body),
    updateInstallment: (id, body) => patch(`/api/installments/${id}`, body),
    deleteInstallment: (id) => del(`/api/installments/${id}`),
    /* 记一期。`actual` = {principal, fee} 实际金额覆盖（按银行账单填），
       不传则用计划值；覆盖后剩余本金变化，后续期由后端按实际余额重算。 */
    payInstallment: (id, period, actual) =>
      post(`/api/installments/${id}/pay`, { period, ...(actual || {}) }),
    /* 提前结清。`amount` = 银行实际结清金额（含违约金），不传按计划余额算。 */
    settleInstallment: (id, amount) =>
      post(`/api/installments/${id}/settle`, amount ? { amount } : {}),
    toggleInstallment: (id) => post(`/api/installments/${id}/toggle`),

    /* ---------- 分期 · 单期金额与口径校准（2026-10-10）---------- */
    /* 设置某一期的本金 / 利息。**同一个入口按「该期有没有流水」分流**：
       已记账 ⇒ 改那一期已记流水的金额；未记账 ⇒ 写成单期覆盖值，
       参与后续期推算。所以「先按账单把整张排期表校准好、再逐期记账」做得到。 */
    setInstallmentPeriod: (id, period, body) =>
      put(`/api/installments/${id}/periods/${period}`, body || {}),
    /* 撤销某一期：已记账的删流水（进回收站可恢复），未记账的清覆盖值。
       进度 `paidPeriods` 随之回退 —— 它按「实际有几笔流水」算，不按计数器。 */
    clearInstallmentPeriod: (id, period) =>
      del(`/api/installments/${id}/periods/${period}`),
    /* 按指定的若干期**实测金额**拟合银行口径的推算参数。
       🚨 `dryRun: true` 只试算不落库：先看拟合出的有效年利率与**残差**再决定。
       残差必须展示给用户 —— 他要判断的正是「能不能完全对齐」。 */
    calibrateInstallment: (id, periods, dryRun) =>
      put(`/api/installments/${id}/calibration`, { periods, dryRun: !!dryRun }),
    /* 清除校准参数、一键还原成合同口径。手填的单期覆盖值**保留**
       （那是另一件事，混在一起清会连带丢掉用户逐期填的金额）。 */
    resetInstallmentCalibration: (id) => del(`/api/installments/${id}/calibration`),

    /* ---------- 折旧 ---------- */
    depreciations: (params) => get('/api/depreciations', params),
    createDepreciation: (body) => post('/api/depreciations', body),
    updateDepreciation: (id, body) => patch(`/api/depreciations/${id}`, body),
    deleteDepreciation: (id) => del(`/api/depreciations/${id}`),
    accrueDepreciation: (id, period) => post(`/api/depreciations/${id}/accrue`, { period }),
    toggleDepreciation: (id) => post(`/api/depreciations/${id}/toggle`),

    /* ---------- 定期交易 ---------- */
    recurring: (params) => get('/api/recurring', params),
    createRecurring: (body) => post('/api/recurring', body),
    updateRecurring: (id, body) => patch(`/api/recurring/${id}`, body),
    deleteRecurring: (id) => del(`/api/recurring/${id}`),
    executeRecurring: (id) => post(`/api/recurring/${id}/execute`),
    toggleRecurring: (id) => post(`/api/recurring/${id}/toggle`),
    skipRecurring: (id) => post(`/api/recurring/${id}/skip`),

    /* ---------- 收入分摊 ---------- */
    incomeShares: () => get('/api/income-share'),
    incomeShare: (id) => get(`/api/income-share/${id}`),
    createIncomeShare: (body) => post('/api/income-share', body),
    updateIncomeShare: (id, body) => patch(`/api/income-share/${id}`, body),
    deleteIncomeShare: (id) => del(`/api/income-share/${id}`),
    /** 手动立即执行本期摊销。**不传 body** ⇒ 执行最早那个未执行的期次，
     *  这正是「手动立即执行」按钮要的语义（见 core/actions/income_share.js）。 */
    executeIncomeShare: (id, period) => post(`/api/income-share/${id}/execute`,
      period ? { period } : {}),
    /** 提前终止。`refund=true` 时后端为剩余合同负债生成退款凭证。 */
    terminateIncomeShare: (id, body) => post(`/api/income-share/${id}/terminate`, body),

    /* ---------- 待办任务 ---------- */
    todoTasks: (params) => get('/api/todo/tasks', params),
    createTodoTask: (body) => post('/api/todo/tasks', body),
    updateTodoTask: (id, body) => patch(`/api/todo/tasks/${id}`, body),
    completeTodoTask: (id) => post(`/api/todo/tasks/${id}/complete`),
    cancelTodoTask: (id) => post(`/api/todo/tasks/${id}/cancel`),
    reopenTodoTask: (id) => post(`/api/todo/tasks/${id}/reopen`),
    deleteTodoTask: (id) => del(`/api/todo/tasks/${id}`),
    /* ---------- 通知 ---------- */
    todoNotifications: (params) => get('/api/todo/notifications', params),
    todoUnreadCount: () => get('/api/todo/notifications/unread_count'),
    markTodoNotificationRead: (id) => patch(`/api/todo/notifications/${id}/read`),
    markAllTodoNotificationsRead: () => post('/api/todo/notifications/read_all'),
    /* ---------- 待办规则 ---------- */
    todoRules: () => get('/api/todo/rules'),
    createTodoRule: (body) => post('/api/todo/rules', body),
    updateTodoRule: (id, body) => patch(`/api/todo/rules/${id}`, body),
    enableTodoRule: (id) => post(`/api/todo/rules/${id}/enable`),
    disableTodoRule: (id) => post(`/api/todo/rules/${id}/disable`),
    deleteTodoRule: (id) => del(`/api/todo/rules/${id}`),
    testTodoRule: (id) => post(`/api/todo/rules/${id}/test`),

    /* ---------- 电子衣柜（wardrobe 模块） ----------
     * 衣橱模型：一张照片 = 一张衣物卡片。槽位五分（上装 / 下装 / 外套 / 鞋子 / 配饰），
     * 类型挂槽位下（用户自建，在衣柜专属设置页维护），搭配 = 四位置（含外套）+ 可选配饰 0~N。
     * 🚨 与账本数据无关：衣物不是资产，关掉模块不影响任何账务口径。
     * ⚠️ 这些接口会被关停：`modules.wardrobe=false` 时后端不注册路由，这里会拿到
     *    404（不是 500）。调用方（registry 的 `guard`）必须先判
     *    `moduleEnabled('wardrobe')`，别指望 catch 兜底 —— 404 是正常姿态，不是故障。
     * 照片不走这里：用通用的 attachmentUpload('wardrobe', itemId) 上传，
     * 后端会落到云存储默认路径下的「电子衣柜」目录；上传成功后紧接着调
     * wardrobeNormalize 做抠图 + 统一尺寸。
     * 读取端点只留聚合快照 `wardrobe` 一个 —— 衣物 / 类型 / 搭配的明细都在
     * 快照里，前端的单列表 / 单详情 GET（wardrobeItems / wardrobeTypes /
     * wardrobeOutfits 等）2026-10-11 起删除（零调用）；后端端点保留
     * （smoke 测试与接口面完整性在用）。 */
    wardrobe: (params) => get('/api/wardrobe', params),
    createWardrobeItem: (body) => post('/api/wardrobe/items', body),
    updateWardrobeItem: (id, body) => patch(`/api/wardrobe/items/${id}`, body),
    deleteWardrobeItem: (id) => del(`/api/wardrobe/items/${id}`),
    /* 衣柜专属设置（照片统一规格）—— 只属于电子衣柜，不在全局设置中心 */
    wardrobeSettings: () => get('/api/wardrobe/settings'),
    updateWardrobeSettings: (body) => put('/api/wardrobe/settings', body),
    /* 照片规格化：自动抠图 + 统一为正方形白底（上传成功后紧接着调用一次） */
    wardrobeNormalize: (attId) => post(`/api/wardrobe/attachments/${attId}/normalize`),
    createWardrobeType: (body) => post('/api/wardrobe/types', body),
    updateWardrobeType: (id, body) => patch(`/api/wardrobe/types/${id}`, body),
    deleteWardrobeType: (id) => del(`/api/wardrobe/types/${id}`),
    createWardrobeOutfit: (body) => post('/api/wardrobe/outfits', body),
    updateWardrobeOutfit: (id, body) => patch(`/api/wardrobe/outfits/${id}`, body),
    deleteWardrobeOutfit: (id) => del(`/api/wardrobe/outfits/${id}`),

    /* ---------- 资产管理（assets 模块） ----------
     * 资产（汽车 / 房子 / 数码…）+ **可自定义的分类目录**。
     * 🚨 与账本数据无关：资产不是科目、购入价不生成流水，关掉模块不影响任何账务口径。
     * ⚠️ 这些接口会被关停：`modules.assets=false` 时后端不注册路由，这里会拿到
     *    404（不是 500）。调用方（registry 的 `guard`）必须先判
     *    `moduleEnabled('assets')`，别指望 catch 兜底 —— 404 是正常姿态，不是故障。
     * 附件不走这里：用通用的 attachmentUpload('asset', itemId) 上传，
     * 后端会落到云存储默认路径下的「资产管理」目录。 */
    assets: (params) => get('/api/assets', params),
    assetItem: (id) => get(`/api/assets/items/${id}`),
    createAssetItem: (body) => post('/api/assets/items', body),
    updateAssetItem: (id, body) => patch(`/api/assets/items/${id}`, body),
    deleteAssetItem: (id) => del(`/api/assets/items/${id}`),
    createAssetCategory: (body) => post('/api/assets/categories', body),
    updateAssetCategory: (id, body) => patch(`/api/assets/categories/${id}`, body),
    deleteAssetCategory: (id) => del(`/api/assets/categories/${id}`),
    /* ---------- 资产附件分组（合同 / 发票 / 保单…，每件资产各建一套） ----------
       ⚠️ 删除是**回落**不是删文件：后端把该组附件的 album_id 置空，它们回到
       「未分类」。所以确认文案要说清这一点，否则用户以为凭证一起没了。 */
    /* ---------- 流水关联规则（每件资产各自一套） ----------
       规则 = 条件（标签 / 分类 / 关键词，**全部满足**），命中的流水会被自动关联。
       `apply` 幂等且**只增不减**：用户手动解除过的流水不会被它加回来
       （后端 `asset_tx_links.excluded` 墓碑行记着这件事）。 */
    assetLinkRules: (itemId) => get(`/api/assets/items/${itemId}/rules`),
    createAssetLinkRule: (itemId, body) => post(`/api/assets/items/${itemId}/rules`, body),
    updateAssetLinkRule: (itemId, ruleId, body) =>
      patch(`/api/assets/items/${itemId}/rules/${ruleId}`, body),
    deleteAssetLinkRule: (itemId, ruleId) => del(`/api/assets/items/${itemId}/rules/${ruleId}`),
    applyAssetLinkRules: (itemId) => post(`/api/assets/items/${itemId}/rules/apply`, {}),

    assetAlbums: (itemId) => get(`/api/assets/items/${itemId}/albums`),
    createAssetAlbum: (itemId, body) => post(`/api/assets/items/${itemId}/albums`, body),
    updateAssetAlbum: (id, body) => patch(`/api/assets/albums/${id}`, body),
    deleteAssetAlbum: (id) => del(`/api/assets/albums/${id}`),
    /* 把附件挪到别的分组（albumId 传 null = 未分类）。
       ⚠️ 路径带 itemId 不是冗余：服务端要靠它校验「附件属于这件资产」+
       「目标分组也属于这件资产」，核心附件层做不了这个校验。 */
    /* ---------- 资产回收站（软删除，可恢复） ---------- */
    assetTrash: (params) => get('/api/assets/trash', params),
    restoreAssetItems: (ids) => post('/api/assets/trash/restore', { ids }),
    /* 彻底删除不可恢复；传 { all: true } 清空整个回收站。
       ⚠️ 附件的**物理文件不会**被删（云盘清理走专门任务），这里只硬删
       数据库里的资产 / 分组 / 关联行，并软删附件元数据 —— 与流水回收站同口径。 */
    purgeAssetItems: (body) => post('/api/assets/trash/purge', body),

    /* ---------- 资产 ↔ 流水 关联（**只读**账本：只写 asset_tx_links） ---------- */
    assetLinks: (itemId) => get(`/api/assets/items/${itemId}/links`),
    createAssetLinks: (itemId, txIds, note) =>
      post(`/api/assets/items/${itemId}/links`, { txIds, note: note || '' }),
    /* 解除关联。⚠️ 用的是 `del` + body —— 语义上是「删关联行」而不是「删流水」，
       流水本身一个字都不动（后端 services/links.py 里刻意不碰 transactions）。 */
    deleteAssetLinks: (itemId, linkIds) =>
      request('DELETE', `/api/assets/items/${itemId}/links`, { linkIds }),
    moveAssetAttachment: (itemId, attId, albumId) =>
      patch(`/api/assets/items/${itemId}/attachments/${attId}/album`, { albumId: albumId || null }),

    /* ---------- 对账 ---------- */
    reconciliations: (params) => get('/api/reconciliations', params),
    /* 完成一次「账单周期对账」：落逐笔核对标记 + 建/更新本期对账记录（幂等） */
    completeReconciliation: (body) => post('/api/reconciliations/complete', body),
    deleteReconciliation: (id) => del(`/api/reconciliations/${id}`),
    adjustReconciliation: (id) => post(`/api/reconciliations/${id}/adjust`),

    /* ---------- 操作日志（审计） ----------
     * 两个端点都是**只读**：日志由后端中间件在每次**成功的写请求**之后落一条
     * （`backend/app/services/audit.py::AuditMiddleware`），应用层没有写入入口 ——
     * 「手工补一条日志」等于允许伪造审计记录。
     *
     * 🚨 **页面不传 `scope`**：那一页只认当前账本，而后端的缺省值（`ledger`）
     * 正好就是它 ⇒ 不传 = 当前账本。账本与用户一律由服务端从**令牌**取，
     * 前端**不传任何 id**。
     *
     * 接口本身仍保留三档观察范围（供 `?scope=` 直连排查，**不是页面特性**）：
     *      mine   —— 我干过什么（只看人，跨账本）
     *      ledger —— 本账本上发生过什么（**缺省**，页面用的就是它）
     *      all    —— 这台机器上发生过什么（仅管理员）
     * 非管理员要 `all` 会被服务端**静默降级**成 `ledger`（不是 403），
     * 所以返回体里的 `scope` 才是**实际生效**的那一档。 */
    auditLogs: (params) => get('/api/audit/logs', params),
    auditOverview: (params) => get('/api/audit/overview', params),

    /* ---------- 设置 ---------- */
    settings: () => get('/api/settings'),
    updateSettings: (body) => patch('/api/settings', body),
    /* 按**已保存**的通知设置发一条 Bark 测试推送。前端固定「先保存、再测试」，
       否则测通了而保存失败，用户会以为已经配好。 */
    barkTest: () => post('/api/settings/bark/test', {}),

    /* ---------- 账本管理 ---------- */
    ledgers: () => get('/api/ledgers'),
    createLedger: (body) => post('/api/ledgers', body),
    updateLedger: (id, body) => patch(`/api/ledgers/${id}`, body),
    archiveLedger: (id) => post(`/api/ledgers/${id}/archive`),
    deleteLedger: (id) => del(`/api/ledgers/${id}`),
    setDefaultLedger: (id) => put(`/api/ledgers/default/${id}`),
    ledgerMembers: (id) => get(`/api/ledgers/${id}/members`),
    addLedgerMember: (id, body) => post(`/api/ledgers/${id}/members`, body),
    updateLedgerMember: (ledgerId, userId, body) => patch(`/api/ledgers/${ledgerId}/members/${userId}`, body),
    removeLedgerMember: (ledgerId, userId) => del(`/api/ledgers/${ledgerId}/members/${userId}`),

    /* ---------- 报表中心（reports，多面板；2026-10-20 由 ai_panel 更名并去 AI 化） ---------- */
    reports: () => get('/api/reports'),
    reportsWidgetData: (body) => post('/api/reports/widget_data', body),
    reportsCreatePanel: (body) => post('/api/reports/panels', body),
    reportsUpdatePanel: (panelId, body) => put(`/api/reports/panels/${panelId}`, body),
    reportsDeletePanel: (panelId) => del(`/api/reports/panels/${panelId}`),
    reportsSaveLayout: (panelId, body) => put(`/api/reports/panels/${panelId}/layout`, body),
    reportsClearLayout: (panelId, body) => del(`/api/reports/panels/${panelId}/layout`, body),
    reportsUpdateTimeRange: (panelId, body) => put(`/api/reports/panels/${panelId}/time_range`, body),

    /* ---------- AI 助手（ai_assistant 模块） ----------
     * 对话走 SSE 流式：用 fetch + ReadableStream 手动解析，
     * 不走上面的 request()（那是 JSON 一次性请求）。
     * ⚠️ 模块关停时后端不注册路由，这里拿到 404（不是 500）。
     *    调用方先判 moduleEnabled('ai_assistant')，别指望 catch 兜底。 */
    /* SSE 流式对话。返回一个 async generator，逐个 yield 解析后的事件对象。 */
    aiChatStream: (message, conversationId, { signal } = {}) => {
      const url = BASE + '/api/ai-assistant/chat';
      const token = getToken();
      return (async function* () {
        const resp = await fetch(url, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Accept': 'text/event-stream',
            ...(token ? { 'Authorization': `Bearer ${token}` } : {}),
          },
          body: JSON.stringify({ message, conversationId: conversationId || null }),
          signal,
        });
        if (!resp.ok) {
          const text = await resp.text();
          let detail = text;
          try { detail = JSON.parse(text).detail || text; } catch {}
          throw new ApiError(detail, resp.status, '/api/ai-assistant/chat');
        }
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split('\n');
          buffer = lines.pop() || '';
          for (const line of lines) {
            if (!line.startsWith('data: ')) continue;
            const data = line.slice(6).trim();
            if (!data || data === '[DONE]') continue;
            try { yield JSON.parse(data); } catch {}
          }
        }
      })();
    },
    aiConversations: () => get('/api/ai-assistant/conversations'),
    aiGetConversation: (id) => get(`/api/ai-assistant/conversations/${id}`),
    aiDeleteConversation: (id) => del(`/api/ai-assistant/conversations/${id}`),
    aiClearConversations: () => del('/api/ai-assistant/conversations'),
    aiTest: () => post('/api/ai-assistant/test'),
    /* 可选 Agent 框架清单（含每个框架需要的配置字段与本机可用性）。
       设置页据此**动态渲染**选择器 —— 前端不写死任何框架名。 */
    aiFrameworks: () => get('/api/ai-assistant/frameworks'),

    /* ---------- MCP 接入（views/mcp.js） ---------- */
    /** MCP 端点的**绝对**地址（含 origin）。页面要把它写进给用户复制的 YAML，
     *  而 YAML 里的 url 是给**另一个进程**（dsh）看的 —— 相对路径在那里没有意义。 */
    mcpEndpoint: () => new URL(BASE + MCP_PATH, location.href).href,
    /** 用当前登录态向本服务的 MCP 端点取一次工具清单（JSON-RPC 2.0 `tools/list`）。
     *
     *  为什么不用上面的 `request()`：有三件事它在设计上不管 ——
     *    ① 响应可能是 JSON 也可能是 SSE（见 `decodeMcpBody`）——
     *       本服务的端点在**没有 `MCP-Protocol-Version` 头**时走 SSE（旧协议线）；
     *    ② 规范要求 `Accept: application/json, text/event-stream`，
     *       只发 `application/json` 的实现会直接 406；
     *    ③ 有状态实现要先 `initialize` 拿 `Mcp-Session-Id`、后续请求回传它。
     *
     *  **顺序**：先发裸 `tools/list`（本服务是无状态的，一条就够，也正是任务书
     *  冻结的调用形态）；只有对面的报错明说「要先握手」时才退回握手那条路。
     *  反过来先握手不只是多两次往返 —— 握手会把协商出的协议版本带进后续请求，
     *  而「带版本头却不带 `_meta` 信封」在要求信封的实现上是 400。少走一步，
     *  就少一个只有换协议线时才炸的坑。
     *
     *  返回 `{ endpoint, tools, serverInfo, protocolVersion, session }`；
     *  失败抛 `McpError`（带 `status`，页面按状态码给不同的降级提示）。 */
    mcpToolsList: async () => {
      /** 单次 JSON-RPC 往返。返回 `{ status, raw, payload }`；
       *  连不上后端抛 McpError(0) —— 与 `request()` 的口径一致。 */
      const ctx = { sessionId: '', protocolVersion: '', seq: 0 };
      const rpc = async (method, params) => {
        const headers = {
          'Content-Type': 'application/json',
          /* 两个都要：只声明 JSON 会被要求 SSE 的服务端拒掉，反之亦然。 */
          'Accept': 'application/json, text/event-stream',
        };
        const token = getToken();
        if (token) headers['Authorization'] = `Bearer ${token}`;
        if (ctx.sessionId) headers['Mcp-Session-Id'] = ctx.sessionId;
        if (ctx.protocolVersion) headers['MCP-Protocol-Version'] = ctx.protocolVersion;

        const body = { jsonrpc: '2.0', id: ++ctx.seq, method };
        if (params !== undefined) body.params = params;

        let resp;
        try {
          resp = await fetch(BASE + MCP_PATH, { method: 'POST', headers, body: JSON.stringify(body) });
        } catch {
          throw new McpError(`无法连接后端服务（${BASE || '同源'}）`, 0);
        }
        /* 有状态实现把会话 id 放在响应头里；无状态实现不返回 —— 两种都不算错误。 */
        const sid = resp.headers.get('mcp-session-id');
        if (sid) ctx.sessionId = sid;

        const raw = await resp.text();
        const ctype = (resp.headers.get('content-type') || '').toLowerCase();
        return { status: resp.status, raw, payload: decodeMcpBody(raw, ctype, body.id) };
      };

      /** 凭证 / 路由这一层的失败 —— 它们**换条路走也没用**（401 不会因为先握手
       *  就变成 200），所以要当场带状态码报出去，让页面给对应的降级提示。 */
      const failForStatus = (status, what) => {
        if (status === 401 || status === 403) {
          throw new McpError(`MCP 端点拒绝了当前凭证（HTTP ${status}）`, status);
        }
        if (status === 404 || status === 405 || status === 501) {
          throw new McpError(`后端还没有提供 ${MCP_PATH}（HTTP ${status}）`, status);
        }
        if (status === 406) {
          throw new McpError('MCP 端点不接受本页声明的响应类型（HTTP 406）', status);
        }
        throw new McpError(`${what} 返回 HTTP ${status}`, status);
      };
      const TERMINAL = s => s === 401 || s === 403 || s === 404 || s === 405 || s === 406 || s === 501;

      const first = await rpc('tools/list', {});
      if (TERMINAL(first.status)) failForStatus(first.status, 'tools/list');

      /* 「要先握手」的判据只看两处：HTTP 400（有状态实现缺会话时的典型回答），
         或 JSON-RPC error 里点到了 session / initialize。**不**把任何其它错误
         当握手信号 —— 那会把「参数写错」「工具不存在」也拖进第二次往返，
         真正的错因反而被盖掉（第二次的报错和第一次不同，看着像新问题）。 */
      const needHandshake = first.status === 400
        || !!(first.payload && first.payload.error
              && /session|initiali[sz]e/i.test(String(first.payload.error.message || '')));

      let serverInfo = null;
      if (needHandshake) {
        const init = await rpc('initialize', {
          protocolVersion: MCP_PROTOCOL_VERSION,
          capabilities: {},
          clientInfo: { name: 'ledgerark-web', version: '1' },
        });
        if (TERMINAL(init.status)) failForStatus(init.status, 'initialize');
        if (init.payload && init.payload.result) {
          const info = init.payload.result;
          if (info.protocolVersion) ctx.protocolVersion = String(info.protocolVersion);
          serverInfo = info.serverInfo || null;
          /* 规范要求握手后补一条 initialized 通知（无 id、服务端不回包）。
             有的实现把它当必需，有的根本不看 —— 失败也不该挡住「取工具清单」。 */
          try { await rpc('notifications/initialized'); } catch { /* 忽略 */ }
        }
      }

      const listResp = needHandshake ? await rpc('tools/list', {}) : first;
      if (TERMINAL(listResp.status)) failForStatus(listResp.status, 'tools/list');
      if (!listResp.payload) {
        /* 非 JSON-RPC 响应体（404 的 HTML 页 / 网关页 / 空体）——
           把状态码带出去，让页面说「端点不存在」而不是「解析失败」。 */
        if (listResp.status >= 400) failForStatus(listResp.status, 'tools/list');
        throw new McpError('MCP 端点返回的不是 JSON-RPC 响应', listResp.status);
      }
      if (listResp.payload.error) {
        const e = listResp.payload.error;
        throw new McpError(`tools/list 失败：${(e && (e.message || e.code)) || JSON.stringify(e)}`,
          listResp.status);
      }

      const result = (listResp.payload.result) || {};
      const tools = (Array.isArray(result.tools) ? result.tools : []).map(t => {
        const props = (t && t.inputSchema && t.inputSchema.properties) || {};
        return {
          name: String((t && t.name) || ''),
          description: String((t && t.description) || ''),
          params: Object.keys(props),
          /* 多账本：工具级 `ledgerId` 参数可覆盖请求头（后端约定）——
             页面只是把**工具自己声明的** schema 摊出来，不猜、也不手写。 */
          takesLedger: Object.prototype.hasOwnProperty.call(props, 'ledgerId'),
        };
      });
      return {
        endpoint: new URL(BASE + MCP_PATH, location.href).href,
        tools,
        serverInfo,
        protocolVersion: ctx.protocolVersion,
        /* 有没有建立会话：有状态的实现会回 Mcp-Session-Id，这里顺手告诉页面，
           失败排查时「同一份配置在 dsh 里能用、这一页不能用」多半就出在这儿。 */
        session: !!ctx.sessionId,
      };
    },
  };
})();
