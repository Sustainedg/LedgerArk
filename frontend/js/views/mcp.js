/* ============================================================
 * 视图：MCP 配置 —— 把 LedgerArk 挂进各种 MCP 客户端的说明页。
 * ------------------------------------------------------------
 * 页面分四段：
 *   ① 接入配置 —— 本页宿主（DeepSeek Harness）**可整段复制**的 YAML + 当前 token 状态；
 *   ② 接入各客户端 —— Claude Code / Cursor / VS Code / Codex CLI / Gemini CLI
 *      的可切换列表，每个给配置位置、片段、复制按钮、来源、注意事项；
 *   ③ 可用工具 —— 运行时对本服务自己的 `/api/mcp` 发 `tools/list` 取回的清单（表格）；
 *   ④ 多账本   —— `X-Ledger-Id` 怎么指定账本、缺省落到哪个账本。
 *
 * 与「API 测试」是同一类**工具页**：不进设置面板，常驻左侧菜单底部
 * （位置由 catalog.js 的 VIEWS 声明决定）。无 module 字段 ⇒ 不随任何模块关停；
 * 无 guard ⇒ 任何登录用户可用。
 *
 * ⚠️ 工具清单**不在前端手写**，而是运行时读端点自己的 `tools/list`。
 *    理由与 api-test.js 读 `/openapi.json` 一字不差：手写的清单**必然漂移**
 *    （后端加一个工具，没人会记得回来同步这一页），而这个仓库已经为
 *    「文档里的清单与代码对不上」专门配了 backend/tests/check_doc_counts.py ——
 *    前端再抄一份，就是又埋一个连那个脚本都够不着的抄写点。
 *
 * ⚠️ 客户端片段同样是**抄来的**，但这里抄的是**各客户端官方文档**，所以纪律不同：
 *    · 全部集中在下面 `CLIENTS` **一个数据数组**里，由一个渲染函数循环产出
 *      （每个客户端手写一段 HTML 的话，加一个客户端就是复制粘贴，十份片段
 *      迟早各漂各的 —— 这正是本仓库反复在防的那类抄写点）；
 *    · 片段逐字照抄官方原文，**只把样例 URL 与 token 换成当前站点的值**；
 *      `text({ url, token })` 是唯一允许的改写口，schema 一个字都不许动；
 *    · 官方**没确认**的地方（JetBrains 的 headers、Zed 的绝对路径、Codex 字段
 *      取自仓库源码而非文档站）在页面上**保留不确定措辞**并给 source 链接 ——
 *      把「可能」写成「就是」，比不写更坏。
 *
 * ⚠️ token 在本页只展示**状态**（前缀 / 更新时间），不回显明文：
 *    完整明文现在可在「设置 · 用户」的 API Token 卡片里显示 / 复制（见
 *    frontend/js/views/settings/profile.js，后端加密存储后经 GET 下发），
 *    本页不复读它 —— 所以片段里写的是 `lat_你的token` 占位符。
 *    页面上另有一个**可选**输入框，让用户自己粘一次真 token 去替换所有片段里的
 *    占位符：那是用户主动交出来的，且**只活在本页内存**（不写 localStorage、
 *    不写库里），刷新即消失。
 *
 * ⚠️ 后端端点**可能还没上线**（本页与后端 ` /api/mcp` 是并行开发的）：
 *    取不到时给可诊断的降级提示（含 HTTP 状态码），既不抛未捕获异常、也不白屏 ——
 *    配置片段那几段不依赖它，照样能用。
 * ============================================================ */
import { API } from '../core/api.js';
import { getUser } from '../core/auth.js';
import { $, escapeHtml } from '../core/dom.js';
import { toast } from '../core/notify.js';
import { LEDGERS } from '../core/store.js';

/*: 明文 token 的占位符。前缀 `lat_` 是**故意留的** —— 后端只接受这个前缀的
   个人 API Token（或登录 JWT），占位符带上前缀，用户一眼就知道该换成什么。 */
const TOKEN_PLACEHOLDER = 'lat_你的token';

/*: 工具清单的内存缓存：切走页面再回来不重复握手；「刷新」按钮显式重取。
   与 api-test.js 的 CATALOG 同一套做法（连失败都不写成功缓存）。 */
let TOOLS = null;

/* ============================================================
 * 片段模板
 * ============================================================
 * 所有可复制文本都在这里生成，`text({ url, token })` 的 `url` 一律是
 * `API.mcpEndpoint()`（当前站点 origin + `/api/mcp`），`token` 默认是占位符
 * 或用户在本页输入框里粘的那个。**片段正文逐字照抄客户端官方文档**，
 * 只有这两处会被替换 —— 别再引入第三个变量，那是漂移的入口。
 * ============================================================ */

/** 生成 DSH 的 YAML。`extraLines` 用于「多账本」那段的加行版本 ——
 *  两处共用同一个生成器，免得主配置与示例各漂各的（示例里的 url / serverName
 *  与主配置不一致，用户照抄示例就挂不上，而且报错指向的是 dsh 那边，极难查）。
 *
 *  ⚠️ 所有片段里的地址都取 `API.mcpEndpoint()`，即**后端地址**而不是「浏览器地址」：
 *     同源部署（默认）时两者相同；独立部署（设了 `window.LEDGER_API_BASE`）时
 *     它是后端自己的 origin —— 而那正是该填进客户端配置的地址（客户端是另一个
 *     进程，它要能直接连上后端，跟用户从哪个域名打开页面无关）。 */
function buildYaml(token, extraLines = []) {
  return [
    'id: mcp-ledgerark',
    "name: '@deepseek-ai/dsh-mcp-client'",
    'config:',
    '  serverName: ledgerark',
    '  transport: streamable-http',
    `  url: ${API.mcpEndpoint()}`,
    '  headers:',
    `    Authorization: 'Bearer ${token}'`,
    ...extraLines,
  ].join('\n');
}

/* ------------------------------------------------------------
 * 客户端注册表（数据数组 —— 加客户端只改这里，不改渲染代码）
 * ------------------------------------------------------------
 * 每条：
 *   id      稳定标识（也用作 DOM 上的 data-* 值，别随显示名改）
 *   lbl     显示名
 *   group   'main' = 可切换列表里的主客户端
 *   where   配置文件路径 / 界面位置（按官方原文写；不确定的**照实说不确定**）
 *   snippets[{ label, text({url,token}) }]  可整段复制的片段
 *   note    注意事项（允许内嵌 <code> / <a>；我自己写的静态文本，不拼接用户输入）
 *   source  官方来源 { label, url }；没有官方页的写 null
 *
 * ⚠️ 片段**逐字**来自各客户端官方文档（值取日期 2026-10-21 UTC），
 *    只把样例 URL / token 换成当前站点的值。改这里之前先回去读官方文档 ——
 *    凭记忆「顺手改进 schema」会让用户复制走一段根本不被识别的配置。
 * ------------------------------------------------------------ */
const CLIENTS = [
  /* ---------- 主客户端（可切换列表） ---------- */
  {
    id: 'claude-code',
    lbl: 'Claude Code',
    group: 'main',
    where: '项目级 &lt;项目根&gt;/.mcp.json；local 与 user 级存于 ~/.claude.json'
      + '（scope：local=当前项目、project=.mcp.json、user=全部项目）',
    snippets: [
      {
        label: '命令行（claude mcp add）',
        text: ({ url, token }) => `claude mcp add --transport http ledgerark ${url} \\
  --header "Authorization: Bearer ${token}"`,
      },
      {
        label: '配置文件（JSON）',
        text: ({ url, token }) => `{
  "mcpServers": {
    "ledgerark": {
      "type": "http",
      "url": "${url}",
      "headers": { "Authorization": "Bearer ${token}", "X-Ledger-Id": "your-ledger" }
    }
  }
}`,
      },
    ],
    note: '`type` 可写 `http` 或别名 `streamable-http`；'
      + '<b>只有 `url` 没有 `type` 是配置错误</b>。'
      + '<br>⚠️ 未确认：是否支持在一次 `mcp add` 里重复多个 `--header`（官方示例只出现一个）。',
    source: { label: 'code.claude.com/docs/en/mcp', url: 'https://code.claude.com/docs/en/mcp' },
  },
  {
    id: 'cursor',
    lbl: 'Cursor',
    group: 'main',
    where: '~/.cursor/mcp.json（全局）、&lt;项目&gt;/.cursor/mcp.json（项目级）',
    snippets: [
      {
        label: '配置文件（JSON —— 官方远程示例，无 type 字段）',
        text: ({ url, token }) => `{
  "mcpServers": {
    "ledgerark": {
      "url": "${url}",
      "headers": { "Authorization": "Bearer ${token}", "X-Ledger-Id": "your-ledger" }
    }
  }
}`,
      },
    ],
    note: '`headers` 支持 <code>${env:NAME}</code> 插值（可把 token 放进环境变量）。'
      + '<br>⚠️ 同页的传输表把远程认证标为 OAuth，但「Remote Server」示例与插值文档'
      + '明确承认静态 `headers` —— <b>两者并存，官方未说明优先级</b>。',
    source: { label: 'cursor.com/docs/mcp', url: 'https://cursor.com/docs/mcp' },
  },
  {
    id: 'vscode-copilot',
    lbl: 'VS Code / GitHub Copilot',
    group: 'main',
    where: '工作区 .vscode/mcp.json、用户 profile 的 mcp.json（顶层键 <b>servers</b>）；'
      + '另一套「便携」格式为 .mcp.json 或 $COPILOT_HOME/mcp-config.json'
      + '（缺省 ~/.copilot/mcp-config.json，顶层键 <b>mcpServers</b>）',
    snippets: [
      {
        label: '工作区 .vscode/mcp.json（顶层键 servers）',
        text: ({ url, token }) => `{
  "servers": {
    "ledgerark": {
      "type": "http",
      "url": "${url}",
      "headers": { "Authorization": "Bearer ${token}", "X-Ledger-Id": "your-ledger" }
    }
  }
}`,
      },
    ],
    note: '官方示例用 <code>${input:api-token}</code> 这种输入变量取值'
      + '（可以让编辑器弹输入框，token 不落在配置文件里）。'
      + '<br>⚠️ 两套格式的<b>顶层键不同</b>：'
      + '<code>.vscode/mcp.json</code> 用 <code>servers</code>，'
      + '便携格式用 <code>mcpServers</code> —— 复制时别串了。',
    source: {
      label: 'code.visualstudio.com/docs/agents/reference/mcp-configuration',
      url: 'https://code.visualstudio.com/docs/agents/reference/mcp-configuration',
    },
  },
  {
    id: 'codex-cli',
    lbl: 'Codex CLI',
    group: 'main',
    where: '~/.codex/config.toml，表名 mcp_servers',
    snippets: [
      {
        label: '配置文件（TOML）',
        text: ({ url, token }) => `[mcp_servers.ledgerark]
url = "${url}"
http_headers = { "X-Ledger-Id" = "your-ledger" }
bearer_token_env_var = "LEDGERARK_TOKEN"   # 该环境变量的值 = ${token}`,
      },
    ],
    note: '当前字段是 `url` + `http_headers` + `bearer_token_env_var`；'
      + '<b>`bearer_token` 已被官方明确拒绝</b>（源码报错原文：'
      + '<code>mcp_servers.{server_name} uses unsupported \'bearer_token\'; '
      + 'set \'bearer_token_env_var\'.</code>）。'
      + '所以 token 走<b>环境变量</b>，不写进配置文件。'
      + '<br>⚠️ 官方文档站 developers.openai.com 本次抓取<b>全部 403</b>，'
      + '上述字段取自<b>官方仓库源码</b> '
      + '<code>codex-rs/config/src/mcp_types.rs</code> 与 '
      + '<code>codex-rs/core/src/config/mod.rs</code> —— 不是文档页。',
    source: {
      label: 'raw.githubusercontent.com/openai/codex（mcp_types.rs）',
      url: 'https://raw.githubusercontent.com/openai/codex/main/codex-rs/config/src/mcp_types.rs',
    },
  },
  {
    id: 'gemini-cli',
    lbl: 'Gemini CLI',
    group: 'main',
    where: '~/.gemini/settings.json（user）、.gemini/settings.json（project）',
    snippets: [
      {
        label: '配置文件（JSON）',
        text: ({ url, token }) => `{
  "mcpServers": {
    "ledgerark": {
      "httpUrl": "${url}",
      "headers": { "Authorization": "Bearer ${token}", "X-Ledger-Id": "your-ledger" }
    }
  }
}`,
      },
      {
        label: '命令行',
        text: ({ url, token }) => `gemini mcp add --transport http --header "Authorization: Bearer ${token}" ledgerark ${url}`,
      },
    ],
    note: '⚠️ 字段名是判据：<b>Streamable HTTP 用 `httpUrl`；`url` 是 SSE</b>。'
      + '写成 `url` 会连成 SSE 而不是 HTTP —— 不报错，只是连法不对。',
    source: {
      label: 'github.com/google-gemini/gemini-cli（docs/tools/mcp-server.md）',
      url: 'https://github.com/google-gemini/gemini-cli/blob/main/docs/tools/mcp-server.md',
    },
  },
];

/** 「多账本」卡里那段加行 YAML：不在 `CLIENTS` 里（它不是客户端片段），
 *  但同样受「token 输入框」影响，所以一并登记进填充表，走同一条填充逻辑。 */
const EXTRA_FILLS = {
  'dsh-ledger': ({ token }) => buildYaml(token, ["      X-Ledger-Id: 'led_你的账本ID'"]),
};

/** 本服务端**已实测**的协议兼容面（Lead 终验证据，别改成推测语气）。 */
const COMPAT_HTML = `
  <b>本服务端已实测</b>：<code>initialize</code> 对
  <code>2025-11-25</code> / <code>2025-06-18</code> / <code>2025-03-26</code> /
  <code>2024-11-05</code> 四个协议版本<b>都原样回显</b>且可用，
  现代线 <code>2026-07-28</code> 也已支持（<code>tools/list</code> 出 23 个工具）。
  ⇒ <b>凡是支持 Streamable HTTP（协议 ≥ 2025-03-26）的客户端都能直接接</b>；
  只支持 2024-11-05 那种<b>旧 SSE 双端点传输</b>的客户端不在本页覆盖范围内。
  <br>反代注意：应用侧已对 MCP 响应发 <code>X-Accel-Buffering: no</code>
  （nginx 认它、对该响应关缓冲），自建反代时别把它覆盖掉。
`;

/** 明确**未确认**的点已并入各客户端的 `note` 字段（保留不确定措辞，不写成肯定句）。
 *  把「可能」写成「就是」比不写更坏：用户会照着一段来路不明的 schema 去改客户端配置，
 *  然后以为是自己装错了。 */

/* ============================================================
 * 片段填充与渲染
 * ============================================================ */

/** `key → 文本` 全表。填充与复制都读它 —— **一处生成、两处消费**，
 *  免得「页面上显示的和复制到剪贴板的不是同一段」（那类 bug 没人会当场发现）。 */
function fillTexts(ctx) {
  const out = {};
  for (const c of CLIENTS) c.snippets.forEach((s, i) => { out[`${c.id}#${i}`] = s.text(ctx); });
  for (const [k, fn] of Object.entries(EXTRA_FILLS)) out[k] = fn(ctx);
  return out;
}

/** 一个客户端的主体：配置位置 + 片段（含复制按钮）+ 注意事项 + 来源。
 *  主客户端与「更多客户端」共用这一份 —— 两个区块的区别只有外层容器与是否切换。 */
function clientBodyHTML(c) {
  return `
    <div class="muted small" style="line-height:1.8;margin-top:6px">
      <b>配置位置</b>：${c.where}
    </div>
    ${c.snippets.map((s, i) => `
      <div class="field" style="margin-top:8px">
        <label>${escapeHtml(s.label)}</label>
        <pre class="api-resp" data-mcp-fill="${escapeHtml(`${c.id}#${i}`)}"></pre>
        <div class="row" style="gap:8px;margin-top:6px;align-items:center">
          <button class="btn sm" data-mcp-copy="${escapeHtml(`${c.id}#${i}`)}">复制</button>
        </div>
      </div>`).join('')}
    <div class="muted small" style="line-height:1.85;margin-top:4px">${c.note}</div>
    ${c.source
      ? `<div class="muted small" style="margin-top:4px">来源：
           <a href="${escapeHtml(c.source.url)}" target="_blank" rel="noopener">${escapeHtml(c.source.label)}</a>
         </div>`
      : '<div class="muted small" style="margin-top:4px">来源：本页宿主客户端自己的配置契约（无外部文档页）。</div>'}
  `;
}

const mainClients = () => CLIENTS.filter(c => c.group === 'main');

function clientsCardHTML() {
  const main = mainClients();
  return `
    <div class="card" id="mcp-clients-card" style="margin-top:14px">
      <div class="card-h">
        <h3>接入各客户端</h3>
        <span class="muted small">选一个，复制它的配置</span>
      </div>
      <div class="muted small" style="line-height:1.9">${COMPAT_HTML}</div>

      <div class="row" id="mcp-client-tabs" style="gap:6px;flex-wrap:wrap;margin-top:10px">
        ${main.map((c, i) => `<button type="button" class="chip${i === 0 ? ' on' : ''}"
           data-mcp-tab="${escapeHtml(c.id)}">${escapeHtml(c.lbl)}</button>`).join('')}
      </div>

      <div id="mcp-client-panels" style="margin-top:12px">
        ${main.map((c, i) => `<div data-mcp-panel="${escapeHtml(c.id)}"${i === 0 ? '' : ' hidden'}>
           ${clientBodyHTML(c)}</div>`).join('')}
      </div>
    </div>`;
}

/** 复制到剪贴板。优先用异步 Clipboard API，失败退回 `execCommand`。
 *
 *  为什么两个都要：Clipboard API **只在安全上下文**（https / localhost）可用，
 *  而这个项目大量部署在局域网 http 上（自建服务）。那种环境下
 *  `navigator.clipboard` 直接是 `undefined` —— 只用它，「复制」这一类按钮
 *  在那类部署里会**永远失败**，还只弹一句「复制失败」。
 *  （`execCommand` 已被标记废弃，但它仍是 http 页面下唯一能用的路子。） */
async function copyText(text) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* 落到下面的兜底 */ }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    /* 必须留在文档里才能选中复制，所以挪到视口外而不是 display:none。 */
    ta.style.position = 'fixed';
    ta.style.top = '-1000px';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return ok;
  } catch { return false; }
}

/* ============================================================
 * token 状态（只读状态，不碰明文）
 * ============================================================ */

function tokenStatusHTML(st) {
  if (!st.hasToken) {
    return `<span class="badge warn">未生成</span>
      <span class="muted small">还没有个人 API Token —— 先去
        <a href="#/settings/profile">设置 · 用户</a>生成一个，再把片段里的
        ${escapeHtml(TOKEN_PLACEHOLDER)} 换掉。</span>`;
  }
  const updated = st.updatedAt ? new Date(st.updatedAt).toLocaleString('zh-CN') : '';
  return `<span class="badge success">已生成</span>
    <span class="muted small">前缀 <code>${escapeHtml(st.prefix || 'lat_')}…</code>
      ${updated ? ` · 最后更新 ${escapeHtml(updated)}` : ''}
      · 这里只显示状态；完整 token 可在 <a href="#/settings/profile">设置 · 用户</a>
      显示 / 复制（本页不回显明文）。</span>`;
}

async function paintTokenStatus(el) {
  try {
    el.innerHTML = tokenStatusHTML(await API.apiTokenStatus());
  } catch (err) {
    /* 状态取不到不该挡住整页：配置片段与工具清单都不依赖它。 */
    el.innerHTML = `<span class="badge warn">状态读取失败</span>
      <span class="muted small">${escapeHtml(err.message || String(err))}</span>`;
  }
}

/* ============================================================
 * 工具清单（运行时 tools/list）
 * ============================================================ */

function toolsTableHTML(tools) {
  return `<div class="table-wrap"><table class="table">
    <thead><tr><th style="width:32%">工具</th><th>说明</th></tr></thead>
    <tbody>
      ${tools.map(t => `
        <tr>
          <td>
            <code style="font-family:var(--font-num);word-break:break-all">${escapeHtml(t.name)}</code>
            ${t.takesLedger ? '<span class="badge" title="该工具自带可选 ledgerId 参数，可覆盖 X-Ledger-Id">账本参数</span>' : ''}
          </td>
          <td class="muted" style="line-height:1.6">
            ${escapeHtml(t.description || '（该工具没有提供说明）')}
            ${t.params.length ? `<div class="muted small" style="margin-top:2px">参数：${escapeHtml(t.params.join('、'))}</div>` : ''}
          </td>
        </tr>`).join('')}
    </tbody>
  </table></div>`;
}

/** 取一次工具清单。`force` 为真时重发请求，「刷新」按钮用它。 */
async function loadTools(force) {
  if (TOOLS && !force && !TOOLS.error) return TOOLS;
  try {
    TOOLS = { ...(await API.mcpToolsList()), error: '' };
  } catch (err) {
    /* 失败**不缓存成成功**，但把 error 留下 —— 下次进页面会再试一次
       （与 api-test.js 的 openapi 清单同一口径）。 */
    TOOLS = { tools: [], error: (err && err.message) || String(err), status: err && err.status };
  }
  return TOOLS;
}

/** 降级提示。按 HTTP 状态码分了几种「人话」——
 *  尤其 404：那是**端点还没上线**，不是前端坏了，必须让用户看得出区别，
 *  否则这一页会像「功能故障」而不是「等后端发布」。 */
function toolsErrorHTML(res) {
  const status = res.status;
  let hint = '可点「刷新」重试。';
  if (status === 404 || status === 405 || status === 501) {
    hint = '后端还没有提供这个端点（当前版本未上线 MCP）。上面的配置片段仍然有效，端点一上线这里就会自动出现工具清单。';
  } else if (status === 401 || status === 403) {
    hint = '凭证被拒绝。先确认「设置 · 用户」里的 API Token 状态，或重新登录一次再刷新。';
  } else if (status === 0) {
    hint = '连不上后端服务。';
  }
  return `<div class="empty" style="text-align:left;line-height:1.8">
    取不到工具清单：${escapeHtml(res.error)}<br>
    <span class="muted small">${escapeHtml(hint)}</span>
  </div>`;
}

/* ============================================================
 * 多账本
 * ============================================================ */

/** 账本 ID 速查表。**运行时**取当前登录态可见的账本（store 里的 LEDGERS，
 *  与顶栏「账本切换」是同一份数据）—— 不手写任何 id：id 是随机串，
 *  抄进页面就等于抄进一个必然过期的东西。 */
function ledgerListHTML() {
  const list = (LEDGERS || []).filter(l => !l.isArchived);
  if (!list.length) {
    return `<div class="muted small">账本列表还没加载出来 —— 在顶部「账本切换」里切一次账本再回来，这里就会列出各账本 ID。</div>`;
  }
  const currentId = getUser()?.defaultLedgerId || '';
  return `<div class="table-wrap"><table class="table">
    <thead><tr><th>账本</th><th style="width:38%">账本 ID（填进 X-Ledger-Id）</th></tr></thead>
    <tbody>
      ${list.map(l => `
        <tr>
          <td>${escapeHtml(l.name || '')}
            ${l.id === currentId ? '<span class="badge">默认</span>' : ''}</td>
          <td><code style="font-family:var(--font-num);word-break:break-all">${escapeHtml(l.id)}</code></td>
        </tr>`).join('')}
    </tbody>
  </table></div>`;
}

/* ============================================================
 * 页面
 * ============================================================ */

export async function mountMcp(view) {
  view.innerHTML = `
    <div id="mcp-page">
    <div class="card" id="mcp-conf-card">
      <div class="card-h">
        <h3>接入配置</h3>
        <span class="muted small" id="mcp-token-status">读取中…</span>
      </div>

      <div class="muted small" style="line-height:1.9">
        把下面这段贴进 DeepSeek Harness 的配置（由
        <code>@deepseek-ai/dsh-mcp-client</code> 插件负责连接），它就会以
        <b>Streamable HTTP</b> 连上本服务的
        <code>${escapeHtml(API.mcpEndpoint())}</code>，
        用<b>你当前的登录凭证</b>调账本工具 —— 不引入第二套凭证，
        撤销「设置 · 用户」里的 API Token 即等于断开 MCP。
        其它客户端（Claude Code / Cursor / VS Code / Codex / Gemini…）
        见下面「接入各客户端」。
        <br>所有片段里的地址取的是<b>本实例的后端地址</b>；同源部署时它就等于你访问的站点地址，
        独立部署时是后端自己的 origin（客户端是另一个进程，要连的是后端）。
      </div>

      <div class="field" style="margin-top:10px">
        <label>DeepSeek Harness 配置（YAML）</label>
        <pre class="api-resp" id="mcp-yaml" data-mcp-fill="dsh#0"></pre>
        <div class="row" style="gap:8px;margin-top:8px;align-items:center">
          <button class="btn primary" id="mcp-copy-yaml" data-mcp-copy="dsh#0">复制配置</button>
          <span class="muted small">
            复制后请把 <code>${escapeHtml(TOKEN_PLACEHOLDER)}</code> 换成你在
            <a href="#/settings/profile">设置 · 用户</a>生成的真实 token ——
            完整明文可在那边显示 / 复制，本页只展示状态、不回显明文。
          </span>
        </div>
      </div>

      <div class="field" style="margin-top:10px">
        <label>可选：把上面所有片段里的占位符换成你刚生成的 token</label>
        <input class="input" id="mcp-token-input" type="text" autocomplete="off"
               spellcheck="false" style="font-family:monospace"
               placeholder="${escapeHtml(TOKEN_PLACEHOLDER)}（留空 = 所有片段都用占位符）">
        <div class="muted small" style="margin-top:6px;line-height:1.85">
          粘进来后，本页<b>所有</b>片段里的 <code>${escapeHtml(TOKEN_PLACEHOLDER)}</code>
          会当场换成它，好让你直接复制走 —— 但它是<b>明文</b>，且
          <b>只活在这个页面的内存里</b>：不写 localStorage、不写数据库、刷新即消失。
          粘贴前请确认屏幕边上没人。
        </div>
      </div>
    </div>

    ${clientsCardHTML()}

    <div class="card" style="margin-top:14px">
      <div class="card-h">
        <h3>可用工具</h3>
        <span class="muted small" id="mcp-tools-meta">读取中…</span>
      </div>
      <div id="mcp-tools"><div class="empty">正在向本服务的 /api/mcp 取 tools/list…</div></div>
      <div class="row" style="gap:8px;margin-top:10px;align-items:center">
        <button class="btn sm" id="mcp-tools-reload">刷新</button>
        <span class="muted small">
          清单来自运行时 <code>tools/list</code>（本页真的发了一次 JSON-RPC 请求），
          <b>不是前端写死的</b> —— 后端增删工具，这里跟着变。
        </span>
      </div>
    </div>

    <div class="card" style="margin-top:14px">
      <div class="card-h">
        <h3>多账本</h3>
        <span class="muted small">X-Ledger-Id</span>
      </div>
      <div class="muted small" style="line-height:1.9">
        一个用户可以有多本账。请求头 <code>X-Ledger-Id: &lt;账本 ID&gt;</code>
        指定这次调用落在哪本账上；<b>不传就用你的默认账本</b>。
        账本 ID 见下表（与顶栏「账本切换」是同一份数据）。
      </div>
      <div style="margin-top:10px">${ledgerListHTML()}</div>
      <div class="field" style="margin-top:10px">
        <label>要在配置里固定账本，就在 headers 下加一行</label>
        <pre class="api-resp" id="mcp-yaml-ledger" data-mcp-fill="dsh-ledger"></pre>
        <div class="muted small" style="margin-top:6px;line-height:1.8">
          整段配置只认一本账；要按工具调用逐次切换，用工具自带的
          <code>ledgerId</code> 参数覆盖请求头（哪一个工具有这个参数，看上面表格里带
          「账本参数」标记的行）。越权账本后端会拒绝。
        </div>
      </div>
    </div>
    </div>
  `;

  /* —— 交互绑定 ——
     监听的元素都在本次渲染新建的 DOM 上：本视图每次进入都会整块重画，
     挂到 `view` 上会随每次渲染**累积**一份监听器（api-test.js 里踩过同一个坑）。 */
  const statusEl = $('#mcp-token-status');
  const toolsEl = $('#mcp-tools');
  const toolsMeta = $('#mcp-tools-meta');
  const tokenInput = $('#mcp-token-input');
  const tabsEl = $('#mcp-client-tabs');
  const panelsEl = $('#mcp-client-panels');

  /** 当前渲染上下文：URL 永远取站点自己的端点；token 取输入框里那个（空 = 占位符）。 */
  const currentCtx = () => {
    const typed = (tokenInput.value || '').trim();
    return { url: API.mcpEndpoint(), token: typed || TOKEN_PLACEHOLDER };
  };

  /** 把所有 `[data-mcp-fill]` 重填一遍。token 输入框与首次渲染都走这里 ——
      片段文本只有一个来源（`fillTexts`），页面上显示的与复制到的不会分岔。 */
  const paintSnippets = () => {
    const texts = fillTexts(currentCtx());
    for (const pre of view.querySelectorAll('[data-mcp-fill]')) {
      const t = texts[pre.dataset.mcpFill];
      if (t !== undefined) pre.textContent = t;
    }
  };

  const paintTools = () => {
    if (!TOOLS) return;
    if (TOOLS.error) {
      toolsMeta.textContent = '读取失败';
      toolsEl.innerHTML = toolsErrorHTML(TOOLS);
      return;
    }
    const tools = TOOLS.tools;
    const server = TOOLS.serverInfo || {};
    toolsMeta.textContent = `${tools.length} 个工具`
      + (server.name ? ` · ${server.name}${server.version ? ' ' + server.version : ''}` : '')
      + (TOOLS.protocolVersion ? ` · 协议 ${TOOLS.protocolVersion}` : '');
    toolsEl.innerHTML = tools.length
      ? toolsTableHTML(tools)
      : '<div class="empty">端点在 tools/list 里没有返回任何工具。</div>';
  };

  const refreshTools = async (force) => {
    if (!(TOOLS && !force && !TOOLS.error)) {
      toolsMeta.textContent = '读取中…';
      toolsEl.innerHTML = '<div class="empty">正在向本服务的 /api/mcp 取 tools/list…</div>';
    }
    await loadTools(force);
    paintTools();
  };

  const copyByKey = async (key) => {
    const text = fillTexts(currentCtx())[key];
    if (!text) return;
    const ok = await copyText(text);
    toast(ok
      ? '已复制 —— 记得把里面的占位符 / your-ledger 换成真实值'
      : '复制失败，请手动选中上面的片段复制', ok ? 'info' : 'error');
  };

  /* 复制按钮**用事件委托**（现在有十几个片段，各挂一次监听既啰嗦又容易漏新的），
     但委托宿主必须是**本次渲染新建的容器** —— 挂 `view` 上会随每次进页面累积监听器。 */
  const onCopyClick = (e) => {
    const btn = e.target.closest('[data-mcp-copy]');
    if (btn) copyByKey(btn.dataset.mcpCopy);
  };
  $('#mcp-conf-card').addEventListener('click', onCopyClick);
  panelsEl.addEventListener('click', onCopyClick);

  /* 客户端切换：**所有面板一次性渲染好**，切换只改 hidden ——
     换来的是切 tab 不重排、不重填片段，也让「每个客户端的片段都在页面上」
     这件事可以被一条静态断言直接验完（不用逐个点击）。 */
  tabsEl.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-mcp-tab]');
    if (!btn) return;
    for (const b of tabsEl.querySelectorAll('[data-mcp-tab]')) b.classList.toggle('on', b === btn);
    for (const p of panelsEl.querySelectorAll('[data-mcp-panel]')) {
      p.hidden = p.dataset.mcpPanel !== btn.dataset.mcpTab;
    }
  });

  tokenInput.addEventListener('input', paintSnippets);

  $('#mcp-tools-reload').addEventListener('click', () => refreshTools(true));

  /* 先填片段（纯本地、不依赖网络），token 状态与工具清单在后台拉、
     到了再各自填进去 —— 后端端点缺失时页面依旧完整可用。 */
  paintSnippets();
  paintTokenStatus(statusEl);
  refreshTools(false);
}

/* registry 里的条目名一律 `render*`（与 api-test / changelog 等同款），
   而任务书点名的入口是 `mountMcp` —— **实现只有一份，两个名字指向同一个函数**，
   不是两套代码（写两遍迟早会漂）。 */
export const renderMcp = mountMcp;