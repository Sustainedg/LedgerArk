/* ============================================================
 * AI 对话框组件
 * ------------------------------------------------------------
 * 浮动头像 + 对话气泡，与现有 modal.js 弹窗机制兼容
 * ============================================================ */
import { $, escapeHtml } from '../../core/dom.js';
import { API } from '../../core/api.js';
import { handleError } from '../../core/notify.js';

let panelState = null;
let chatOpen = false;

export function initChat(state) {
  panelState = state;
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

  appendMessage('user', message);

  const input = $('#ai-chat-input');
  if (input) input.value = '';

  appendMessage('assistant', 'AI 正在分析...', true);

  try {
    const currentWidgets = panelState?.widgets || [];
    const resp = await API.aiPanelChat({
      message,
      context: {
        current_widgets: currentWidgets,
        panel_name: panelState?.name || 'AI 分析',
      },
    });

    removeLoadingMessage();

    appendMessage('assistant', resp.reply || '(无回复)');

    if (resp.widgets && resp.widgets.length > 0) {
      const { addWidget, renderWidgets } = await import('./grid.js');
      for (const w of resp.widgets) {
        addWidget(w);
      }
      if (panelState) {
        panelState.widgets = [...(panelState.widgets || []), ...resp.widgets];
      }
    }
  } catch (err) {
    removeLoadingMessage();
    appendMessage('assistant', '抱歉，分析失败：' + (err.message || err));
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