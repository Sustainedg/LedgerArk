/* ============================================================
 * AI 助手：可拖动悬浮图标 + 聊天面板。
 * ------------------------------------------------------------
 * 悬浮按钮固定在右下角（位置可拖动，存 localStorage）。
 * 点击展开聊天面板：消息列表 + 输入框 + 流式渲染。
 * 未配置 LLM 时提示去设置页配置。
 * 模块关停时不渲染（由 initAiAssistant 判 moduleEnabled）。
 * ============================================================ */
import { API } from './api.js';
import { isLoggedIn } from './auth.js';
import { $, escapeHtml } from './dom.js';
import { handleError, toast } from './notify.js';
import { moduleEnabled } from './store.js';
import { navTo } from './router.js';

const FAB_POS_KEY = 'ai_fab_pos';
const FAB_STYLE_KEY = 'ai_fab_style';

/* ---------- 图标样式 ---------- */
/* 多种内置图标样式：用户可在聊天面板里切换。
   type=emoji 直接用 emoji 当图标；type=svg 用内联 SVG path。 */
const ICON_STYLES = [
  { id: 'robot', label: '机器人', type: 'svg', svg: '<path d="M12 2C8.13 2 5 5.13 5 9c0 1.74.66 3.31 1.73 4.5C5.66 14.69 5 16.26 5 18c0 2.21 1.79 4 4 4h6c2.21 0 4-1.79 4-4 0-1.74-.66-3.31-1.73-4.5C18.34 12.31 19 10.74 19 9c0-3.87-3.13-7-7-7z"/><circle cx="9" cy="10" r="1.2" fill="currentColor"/><circle cx="15" cy="10" r="1.2" fill="currentColor"/>' },
  { id: 'cat', label: '小猫', type: 'emoji', emoji: '🐱' },
  { id: 'panda', label: '熊猫', type: 'emoji', emoji: '🐼' },
  { id: 'fox', label: '小狐', type: 'emoji', emoji: '🦊' },
  { id: 'rabbit', label: '兔子', type: 'emoji', emoji: '🐰' },
  { id: 'bear', label: '小熊', type: 'emoji', emoji: '🐻' },
  { id: 'penguin', label: '企鹅', type: 'emoji', emoji: '🐧' },
  { id: 'owl', label: '猫头鹰', type: 'emoji', emoji: '🦉' },
  { id: 'star', label: '星星', type: 'emoji', emoji: '⭐' },
  { id: 'sparkles', label: '闪亮', type: 'emoji', emoji: '✨' },
  { id: 'crystal', label: '水晶', type: 'svg', svg: '<path d="M12 2L7 9l5 13 5-13z" fill="currentColor" opacity="0.3"/><path d="M12 2L7 9h10z" fill="currentColor" opacity="0.6"/><path d="M12 2L7 9l5 13 5-13z" fill="none" stroke="currentColor" stroke-width="1.5"/>' },
];

function getIconStyle() {
  try {
    const id = localStorage.getItem(FAB_STYLE_KEY);
    if (id) {
      const found = ICON_STYLES.find(s => s.id === id);
      if (found) return found;
    }
  } catch {}
  return ICON_STYLES[0]; // 默认机器人
}

function setIconStyle(id) {
  try { localStorage.setItem(FAB_STYLE_KEY, id); } catch {}
}

function renderIcon(style, size) {
  const sz = size || 24;
  if (style.type === 'emoji') {
    return '<span style="font-size:' + sz + 'px;line-height:1">' + style.emoji + '</span>';
  }
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="' + sz + '" height="' + sz + '">' + style.svg + '</svg>';
}

let fabEl = null;
let panelEl = null;
let messages = [];
let conversationId = null;
let isSending = false;
let abortController = null;
/* 「正在思考 / 正在调用工具」提示的当前阶段文案。
   空串 = 不显示（例如已经有正文在流式输出了，再挂个"思考中"就是噪音）。 */
let pendingStage = '';
/* 推理文本（DSH / 带 reasoning 的模型会下发 thinking 事件）。只在**本轮**累积，
   不入 messages —— 它不是对话内容，重建历史时不该被重放。 */
let thinkText = '';

/* ---------- 悬浮图标 ---------- */
function getDefaultPos() {
  return { x: window.innerWidth - 80, y: window.innerHeight - 80 };
}

function getSavedPos() {
  try {
    const s = localStorage.getItem(FAB_POS_KEY);
    if (s) {
      const pos = JSON.parse(s);
      // 校验位置在视口内，否则丢弃（窗口缩小后旧位置可能越界）
      if (pos && typeof pos.x === 'number' && typeof pos.y === 'number'
          && pos.x > 0 && pos.y > 0
          && pos.x < window.innerWidth && pos.y < window.innerHeight) {
        return pos;
      }
      localStorage.removeItem(FAB_POS_KEY);
    }
  } catch {}
  return null;
}

function savePos(pos) {
  try { localStorage.setItem(FAB_POS_KEY, JSON.stringify(pos)); } catch {}
}

function createFab() {
  if (fabEl) return;
  const root = $('#ai-fab-root');
  if (!root) return;
  const savedPos = getSavedPos();
  const hasSavedPos = !!savedPos;
  const style = getIconStyle();
  root.innerHTML =
    '<button class="ai-fab" id="ai-fab" title="AI 助手" aria-label="AI 助手">' +
    renderIcon(style, 26) +
    '</button>';
  fabEl = $('#ai-fab');
  // 只有用户拖动过才用 left/top 覆盖 CSS 默认的 right/bottom
  if (hasSavedPos) {
    fabEl.style.left = savedPos.x + 'px';
    fabEl.style.top = savedPos.y + 'px';
    fabEl.style.right = 'auto';
    fabEl.style.bottom = 'auto';
  }
  const pos = hasSavedPos ? savedPos : { x: window.innerWidth - 80, y: window.innerHeight - 80 };

  let dragging = false;
  let dragStart = null;
  let mouseDownPos = null;

  fabEl.addEventListener('mousedown', (e) => {
    const rect = fabEl.getBoundingClientRect();
    mouseDownPos = { x: e.clientX, y: e.clientY };
    dragStart = { x: e.clientX - rect.left, y: e.clientY - rect.top };
  });

  document.addEventListener('mousemove', (e) => {
    if (!dragStart || !mouseDownPos) return;
    const dx = Math.abs(e.clientX - mouseDownPos.x);
    const dy = Math.abs(e.clientY - mouseDownPos.y);
    if (dx > 4 || dy > 4) dragging = true;
    if (dragging) {
      const newX = Math.max(0, Math.min(window.innerWidth - 56, e.clientX - dragStart.x));
      const newY = Math.max(0, Math.min(window.innerHeight - 56, e.clientY - dragStart.y));
      fabEl.style.left = newX + 'px';
      fabEl.style.top = newY + 'px';
      fabEl.style.right = 'auto';
      fabEl.style.bottom = 'auto';
    }
  });

  document.addEventListener('mouseup', () => {
    if (dragging) {
      savePos({ x: parseInt(fabEl.style.left), y: parseInt(fabEl.style.top) });
    } else if (mouseDownPos) {
      togglePanel();
    }
    dragging = false;
    dragStart = null;
    mouseDownPos = null;
  });
}

/* ---------- 聊天面板 ---------- */
function isPanelOpen() {
  return panelEl && panelEl.style.display !== 'none';
}

function togglePanel() {
  if (isPanelOpen()) closePanel();
  else openPanel();
}

function openPanel() {
  if (!panelEl) createPanel();
  panelEl.style.display = 'flex';
  if (!conversationId) loadLastConversation();
  scrollToEnd();
  setTimeout(() => {
    const input = panelEl.querySelector('#ai-input');
    if (input) input.focus();
  }, 100);
}

function closePanel() {
  if (panelEl) panelEl.style.display = 'none';
}

function createPanel() {
  const root = $('#ai-fab-root');
  if (!root) return;
  const panelDiv = document.createElement('div');
  panelDiv.className = 'ai-panel';
  panelDiv.innerHTML =
    '<div class="ai-panel-header">' +
    '<div class="ai-panel-title">AI 助手</div>' +
    '<div class="ai-panel-actions">' +
    '<button class="ai-icon-btn" id="ai-icon-picker" title="切换图标"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="16" height="16"><circle cx="12" cy="12" r="9"/><path d="M8 14s1.5 2 4 2 4-2 4-2"/><circle cx="9" cy="9" r="1" fill="currentColor"/><circle cx="15" cy="9" r="1" fill="currentColor"/></svg></button>' +
    '<button class="ai-icon-btn" id="ai-new-chat" title="新对话"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="16" height="16"><path d="M12 5v14M5 12h14"/></svg></button>' +
    '<button class="ai-icon-btn" id="ai-settings" title="AI 设置"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="16" height="16"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg></button>' +
    '<button class="ai-icon-btn" id="ai-close" title="关闭"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="16" height="16"><path d="M18 6L6 18M6 6l12 12"/></svg></button>' +
    '</div></div>' +
    '<div class="ai-icon-picker-popup" id="ai-icon-picker-popup" style="display:none"></div>' +
    '<div class="ai-messages" id="ai-messages"></div>' +
    '<div class="ai-input-area">' +
    '<textarea class="ai-input" id="ai-input" placeholder="输入消息，按 Enter 发送…" rows="1"></textarea>' +
    '<button class="ai-send-btn" id="ai-send" title="发送"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="18" height="18"><path d="M22 2L11 13M22 2l-7 20-4-9-9-4z"/></svg></button>' +
    '</div>';
  root.appendChild(panelDiv);
  panelEl = panelDiv;

  panelEl.querySelector('#ai-close').addEventListener('click', closePanel);
  panelEl.querySelector('#ai-new-chat').addEventListener('click', startNewChat);
  panelEl.querySelector('#ai-settings').addEventListener('click', async () => {
    closePanel();
    /* ⚠️ 必须用 navTo（改内存状态 + 重绘 + 写规范 hash）。
       早先写成 setUrl('settings/ai') 是错的：setUrl 直接把参数交给
       history.pushState，它要的是**完整 hash**（'#/settings/ai'）；
       少了 '#/' 会被当成相对路径，地址栏变成 http://host/settings/ai
       （整页 404），而且 pushState 不派发 hashchange ⇒ 视图也不会切。 */
    await navTo('settings', { tab: 'ai' });
  });
  // 图标样式选择器
  panelEl.querySelector('#ai-icon-picker').addEventListener('click', (e) => {
    e.stopPropagation();
    toggleIconPicker();
  });
  const input = panelEl.querySelector('#ai-input');
  const sendBtn = panelEl.querySelector('#ai-send');
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });
  input.addEventListener('input', () => {
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 120) + 'px';
  });
  sendBtn.addEventListener('click', () => { if (isSending) stopGeneration(); else sendMessage(); });

  renderMessages();
}

/* ---------- 消息渲染 ---------- */
function renderMessages() {
  const container = panelEl.querySelector('#ai-messages');
  if (!container) return;
  if (messages.length === 0 && !isSending) {
    container.innerHTML =
      '<div class="ai-welcome">' +
      '<div class="ai-welcome-icon">AI</div>' +
      '<div class="ai-welcome-title">你好，我是 AI 助手</div>' +
      '<div class="ai-welcome-desc">可以帮你查账、记账、修改设置、操作报表中心。<br>试试问我：「本月收支情况」「记一笔午餐支出 35 元」</div>' +
      '</div>';
    return;
  }
  container.innerHTML = messages.map(m => renderMessage(m)).join('') + renderPending();
  scrollToEnd();
}

/** 当前是否已有正文在流式输出（决定要不要继续显示「思考中」那行）。 */
function hasStreamingText() {
  const last = messages[messages.length - 1];
  return !!(last && last.role === 'assistant' && String(last.content || '').trim());
}

/** 「正在思考 / 正在调用工具」提示 —— **一闪；有正文时自动让位**。
 *
 *  这是纯 UI 状态，不进 `messages`：它不该被当成一条消息落库 / 重放。 */
function renderPending() {
  if (!isSending) return '';
  const stage = pendingStage || (messages.length ? '' : '正在思考…');
  const think = thinkText
    ? '<details class="ai-think"><summary>思考过程</summary><div class="ai-think-body">'
      + escapeHtml(thinkText.slice(-2000)) + '</div></details>'
    : '';
  // 已有正文在流式输出时，只留推理折叠（若有），不再挂"思考中"那行
  if (!stage && !think) return '';
  const dots = '<span class="ai-dots"><i></i><i></i><i></i></span>';
  return '<div class="ai-msg ai-msg-pending">'
    + '<div class="ai-msg-bubble">' + dots
    + (stage ? '<span class="ai-pending-text">' + escapeHtml(stage) + '</span>' : '')
    + '</div>' + think + '</div>';
}

function renderMessage(m) {
  if (m.role === 'user') {
    return '<div class="ai-msg ai-msg-user"><div class="ai-msg-bubble">' + escapeHtml(m.content) + '</div></div>';
  }
  if (m.role === 'assistant') {
    const content = m.content || '';
    if (!content && m.tool_calls) return '';
    return '<div class="ai-msg ai-msg-ai"><div class="ai-msg-bubble">' + escapeHtml(content) + '</div></div>';
  }
  if (m.role === 'tool') {
    return renderToolResult(m);
  }
  return '';
}

const TOOL_LABELS = {
  get_dashboard: '获取总览', get_accounts: '查询账户', get_transactions: '查询流水',
  get_trial_balance: '试算平衡', get_account_overview: '账户概览',
  create_transaction: '记账', create_voucher: '创建凭证',
  get_settings: '读取设置', update_settings: '修改设置', toggle_module: '切换模块',
  get_report_panels: '查询面板', create_report_panel: '创建面板',
  add_report_widget: '添加组件', delete_report_panel: '删除面板',
};

function renderToolResult(m) {
  let result;
  try { result = JSON.parse(m.content); } catch { return ''; }
  const label = TOOL_LABELS[m.name] || m.name || '';
  const ok = result.success !== false;
  const summary = result.summary || result.error || '';
  return '<div class="ai-msg ai-msg-tool ' + (ok ? '' : 'failed') + '">' +
    '<div class="ai-tool-icon">' + (ok ? '✓' : '✗') + '</div>' +
    '<div class="ai-tool-text"><span class="ai-tool-name">' + escapeHtml(label) + '</span>' +
    (summary ? '<span class="ai-tool-summary">' + escapeHtml(summary) + '</span>' : '') +
    '</div></div>';
}

function scrollToEnd() {
  const container = panelEl.querySelector('#ai-messages');
  if (container) container.scrollTop = container.scrollHeight;
}

function appendMessage(m) {
  messages.push(m);
  renderMessages();
}

function appendContentDelta(delta) {
  let last = messages[messages.length - 1];
  if (!last || last.role !== 'assistant' || last._toolPhase) {
    last = { role: 'assistant', content: '' };
    messages.push(last);
  }
  last.content = (last.content || '') + delta;
  renderMessages();
}

/* ---------- 发送消息 ---------- */
async function sendMessage() {
  if (isSending) return;
  const input = panelEl.querySelector('#ai-input');
  if (!input) return;
  const text = input.value.trim();
  if (!text) return;
  input.value = '';
  input.style.height = 'auto';

  appendMessage({ role: 'user', content: text });
  isSending = true;
  pendingStage = '正在思考…';   // 立即给出等待反馈（不等第一个字节）
  thinkText = '';
  updateSendButton();
  renderMessages();

  abortController = new AbortController();
  try {
    const stream = API.aiChatStream(text, conversationId, { signal: abortController.signal });
    for await (const event of stream) {
      handleSSEEvent(event);
    }
  } catch (err) {
    if (err.name === 'AbortError') {
      appendMessage({ role: 'assistant', content: '（已停止）' });
    } else {
      appendMessage({ role: 'assistant', content: '出错了：' + (err.message || err) });
      handleError(err);
    }
  } finally {
    isSending = false;
    pendingStage = '';
    thinkText = '';
    abortController = null;
    updateSendButton();
    renderMessages();
  }
}

/** 用户点「停止」：中断本次流。已收到的部分内容保留。 */
function stopGeneration() {
  if (abortController) {
    try { abortController.abort(); } catch { /* ignore */ }
  }
}

function handleSSEEvent(event) {
  switch (event.type) {
    case 'conversation_id':
      conversationId = event.id;
      break;
    case 'status':
      // 进度事件（DSH 会发 turn_start / step_start 等）—— 只用来刷新等待文案
      if (!hasStreamingText()) pendingStage = '正在思考…';
      renderMessages();
      break;
    case 'thinking':
      // 推理文本：给个折叠块，不打断正文
      thinkText += (event.text || '');
      pendingStage = '正在思考…';
      renderMessages();
      break;
    case 'content_delta':
      pendingStage = '';           // 正文来了，收起"思考中"
      appendContentDelta(event.content);
      break;
    case 'tool_start':
      pendingStage = '正在调用工具：' + (TOOL_LABELS[event.name] || event.name || '') + '…';
      messages.push({ role: 'tool', name: event.name, content: JSON.stringify({ success: true, summary: '执行中…' }), _pending: true });
      renderMessages();
      break;
    case 'tool_result': {
      const idx = messages.findIndex(m => m._pending);
      if (idx >= 0) {
        messages[idx] = { role: 'tool', name: event.name, content: JSON.stringify(event.result) };
      } else {
        messages.push({ role: 'tool', name: event.name, content: JSON.stringify(event.result) });
      }
      pendingStage = '正在思考…';   // 工具回来了，等模型继续
      renderMessages();
      break;
    }
    case 'error':
      appendMessage({ role: 'assistant', content: '⚠️ ' + event.message });
      break;
    case 'done':
      break;
  }
}

/* 发送 / 停止 是**同一个按钮**：空闲时是「发送」，生成中变成「停止」（方形图标）。
   这样不占额外空间，也让「生成中」这件事在按钮上一眼可见。 */
const SEND_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="18" height="18"><path d="M22 2L11 13M22 2l-7 20-4-9-9-4z"/></svg>';
const STOP_ICON = '<svg viewBox="0 0 24 24" fill="currentColor" width="16" height="16"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>';

function updateSendButton() {
  const btn = panelEl.querySelector('#ai-send');
  if (!btn) return;
  btn.disabled = false;                       // 生成中不禁用：那一下正好用来「停止」
  btn.classList.toggle('sending', isSending);
  btn.title = isSending ? '停止生成' : '发送';
  btn.innerHTML = isSending ? STOP_ICON : SEND_ICON;
}

/* ---------- 会话管理 ---------- */
async function loadLastConversation() {
  try {
    const res = await API.aiConversations();
    const convs = res.conversations || [];
    if (convs.length > 0) {
      const conv = await API.aiGetConversation(convs[0].id);
      conversationId = conv.id;
      messages = conv.messages || [];
      renderMessages();
    }
  } catch { /* 静默 */ }
}

function startNewChat() {
  conversationId = null;
  messages = [];
  renderMessages();
}

/* ---------- 图标样式选择器 ---------- */
function toggleIconPicker() {
  const popup = panelEl.querySelector('#ai-icon-picker-popup');
  if (!popup) return;
  if (popup.style.display !== 'none') {
    popup.style.display = 'none';
    return;
  }
  const currentStyle = getIconStyle();
  popup.innerHTML = '<div class="ai-icon-picker-grid">' +
    ICON_STYLES.map(s => {
      const active = s.id === currentStyle.id ? ' active' : '';
      return '<button class="ai-icon-option' + active + '" data-icon-id="' + s.id + '" title="' + s.label + '">' +
        renderIcon(s, 28) + '<span class="ai-icon-option-label">' + s.label + '</span>' +
        '</button>';
    }).join('') +
    '</div>';
  popup.style.display = '';
  popup.querySelectorAll('.ai-icon-option').forEach(btn => {
    btn.addEventListener('click', () => {
      const id = btn.dataset.iconId;
      setIconStyle(id);
      popup.style.display = 'none';
      rebuildFabIcon();
    });
  });
}

function rebuildFabIcon() {
  if (!fabEl) return;
  const style = getIconStyle();
  fabEl.innerHTML = renderIcon(style, 26);
}

/* ---------- 初始化 ---------- */
export function initAiAssistant() {
  if (!isLoggedIn()) return;
  if (!moduleEnabled('ai_assistant')) return;
  createFab();
}

export function destroyAiAssistant() {
  if (abortController) abortController.abort();
  const root = $('#ai-fab-root');
  if (root) root.innerHTML = '';
  fabEl = null;
  panelEl = null;
  messages = [];
  conversationId = null;
}
