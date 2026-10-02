/* ============================================================
 * AI 全局浮动聊天组件
 * ------------------------------------------------------------
 * 从 ai_panel 视图中提取出来的全局入口：
 *   - FAB（悬浮头像按钮）在任何页面都可见
 *   - 聊天面板（对话气泡 + 输入框）
 *   - 聊天记录 localStorage 持久化
 *
 * 模块化约束：
 *   - 通过 moduleEnabled('ai_panel') 控制显示/隐藏
 *   - 组件代码仍属于 ai_panel 模块目录
 *   - 不引入对其他模块的依赖
 * ============================================================ */
import { $, escapeHtml } from '../../core/dom.js';
import { API } from '../../core/api.js';
import { handleError } from '../../core/notify.js';
import { moduleEnabled } from '../../core/store.js';

const CHAT_STORAGE_KEY = 'ai_panel_chat_history';
const MAX_HISTORY = 50;

let chatOpen = false;
let initialized = false;
let panelState = { layout: [], widgets: [] };

export function initGlobalChat() {
  if (initialized) return;
  if (!moduleEnabled('ai_panel')) return;
  initialized = true;

  const fab = document.createElement('div');
  fab.id = 'ai-chat-fab';
  fab.className = 'ai-chat-fab';
  fab.title = 'AI 对话';
  fab.innerHTML = `
    <svg viewBox="0 0 24 24" fill="currentColor" width="28" height="28">
      <path d="M12 2C6.48 2 2 6.48 2 12c0 1.54.36 2.99.97 4.29L1 23l6.71-1.97C9.01 21.64 10.46 22 12 22c5.52 0 10-4.48 10-10S17.52 2 12 2zm0 18c-1.3 0-2.54-.36-3.6-.99l-.36-.21-3.99 1.17 1.17-3.99-.21-.36C4.36 14.54 4 13.3 4 12c0-4.41 3.59-8 8-8s8 3.59 8 8-3.59 8-8 8z"/>
    </svg>
  `;

  const panel = document.createElement('div');
  panel.id = 'ai-chat-panel';
  panel.className = 'ai-chat-panel';
  panel.style.display = 'none';

  const panelName = (panelState?.name) || 'AI 分析';

  panel.innerHTML = `
    <div class="ai-chat-header">
      <span>${escapeHtml(panelName)}</span>
      <button class="ai-chat-close" id="ai-chat-close-btn">&times;</button>
    </div>
    <div class="ai-chat-messages" id="ai-chat-messages"></div>
    <div class="ai-chat-input-row">
      <input type="text" id="ai-chat-input" placeholder="输入你的分析需求..." />
      <button class="btn primary" id="ai-chat-send-btn">发送</button>
    </div>
  `;

  document.body.appendChild(fab);
  document.body.appendChild(panel);

  fab.addEventListener('click', () => toggleChat());
  panel.querySelector('#ai-chat-close-btn').addEventListener('click', () => toggleChat(false));

  const input = panel.querySelector('#ai-chat-input');
  const sendBtn = panel.querySelector('#ai-chat-send-btn');

  sendBtn.addEventListener('click', () => {
    const msg = input.value.trim();
    if (msg) sendChat(msg);
  });

  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      const msg = input.value.trim();
      if (msg) sendChat(msg);
    }
  });

  loadChatHistory();
}

export function setPanelState(state) {
  panelState = state || { layout: [], widgets: [] };
  const headerSpan = document.querySelector('#ai-chat-panel .ai-chat-header span');
  if (headerSpan && panelState.name) {
    headerSpan.textContent = panelState.name;
  }
}

export function toggleChat(force) {
  const panel = $('#ai-chat-panel');
  const fab = $('#ai-chat-fab');
  if (!panel || !fab) return;

  chatOpen = typeof force === 'boolean' ? force : !chatOpen;
  panel.style.display = chatOpen ? 'flex' : 'none';
  fab.style.display = chatOpen ? 'none' : 'flex';

  if (chatOpen) {
    const input = $('#ai-chat-input');
    if (input) input.focus();
  }
}

export async function sendChat(message) {
  if (!message.trim()) return;

  if (message.trim() === '/clear') {
    clearChatHistory();
    return;
  }

  appendMessage('user', message);
  saveChatHistory();

  const input = $('#ai-chat-input');
  if (input) input.value = '';

  appendMessage('assistant', 'AI 正在分析...', true);

  try {
    const currentWidgets = panelState?.widgets || [];
    const resp = await API.aiPanelChat({
      message,
      panel_id: panelState?.panelId || null,
      context: {
        current_widgets: currentWidgets,
        panel_name: panelState?.name || 'AI 分析',
      },
    });

    removeLoadingMessage();

    appendMessage('assistant', resp.reply || '(无回复)');
    saveChatHistory();

    if (resp.widgets && resp.widgets.length > 0) {
      const { setWidgetPool, getWidgetPool } = await import('./widget-picker.js');
      const currentPool = getWidgetPool();
      const newPool = [...currentPool, ...resp.widgets];
      setWidgetPool(newPool);

      if (panelState) {
        panelState.widgetPool = newPool;
      }

      appendMessage('assistant', `已生成 ${resp.widgets.length} 个组件，点击"添加组件"按钮查看并添加到面板。`);
      saveChatHistory();
    }
  } catch (err) {
    removeLoadingMessage();
    appendMessage('assistant', '抱歉，分析失败：' + (err.message || err));
    saveChatHistory();
    handleError(err);
  }
}

function appendMessage(role, content, isLoading = false) {
  const messages = $('#ai-chat-messages');
  if (!messages) return;

  const cls = role === 'user' ? 'ai-chat-msg-user' : 'ai-chat-msg-ai';
  const bubble = document.createElement('div');
  bubble.className = `ai-chat-msg ${cls}`;
  if (isLoading) bubble.id = 'ai-chat-loading';
  bubble.innerHTML = escapeHtml(content);
  messages.appendChild(bubble);
  messages.scrollTop = messages.scrollHeight;
}

function removeLoadingMessage() {
  const loading = $('#ai-chat-loading');
  if (loading) loading.remove();
}

function loadChatHistory() {
  try {
    const raw = localStorage.getItem(CHAT_STORAGE_KEY);
    if (!raw) return;
    const history = JSON.parse(raw);
    if (!Array.isArray(history)) return;

    const messages = $('#ai-chat-messages');
    if (!messages) return;

    messages.innerHTML = '';
    for (const msg of history) {
      const cls = msg.role === 'user' ? 'ai-chat-msg-user' : 'ai-chat-msg-ai';
      const bubble = document.createElement('div');
      bubble.className = `ai-chat-msg ${cls}`;
      bubble.innerHTML = escapeHtml(msg.content);
      messages.appendChild(bubble);
    }
    messages.scrollTop = messages.scrollHeight;
  } catch {
    /* localStorage 不可用或数据损坏，忽略 */
  }
}

function clearChatHistory() {
  localStorage.removeItem(CHAT_STORAGE_KEY);
  const messages = $('#ai-chat-messages');
  if (messages) messages.innerHTML = '';
}

function saveChatHistory() {
  try {
    const messages = $('#ai-chat-messages');
    if (!messages) return;

    const bubbles = messages.querySelectorAll('.ai-chat-msg');
    const history = [];
    for (const b of bubbles) {
      if (b.id === 'ai-chat-loading') continue;
      history.push({
        role: b.classList.contains('ai-chat-msg-user') ? 'user' : 'assistant',
        content: b.textContent,
      });
      if (history.length >= MAX_HISTORY) break;
    }
    localStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify(history));
  } catch {
    /* localStorage 不可用，忽略 */
  }
}