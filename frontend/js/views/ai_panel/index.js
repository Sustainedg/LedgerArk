/* ============================================================
 * 视图：AI 动态分析面板
 * ------------------------------------------------------------
 * 面板区域（Gridstack.js 网格）+ AI 悬浮头像与对话框
 * ============================================================ */
import { $, escapeHtml } from '../../core/dom.js';
import { API } from '../../core/api.js';
import { DB } from '../../core/store.js';
import { handleError } from '../../core/notify.js';
import { initChat, toggleChat, sendChat } from './chat.js';
import { initGrid, renderWidgets, addWidget, clearGrid } from './grid.js';

let panelState = { layout: [], widgets: [] };
let chatInitialized = false;

export async function renderAiPanel(view) {
  const panelName = DB.settings?.aiPanelName || 'AI 分析';

  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">通过 AI 对话动态生成数据分析组件，拖拽缩放自定义排版。</div>
      <div class="row" style="gap:8px">
        <button class="btn" data-act="clear-panel">清空面板</button>
      </div>
    </div>
    <div id="ai-panel-grid" class="ai-panel-grid"></div>
    <div id="ai-chat-fab" class="ai-chat-fab" title="AI 对话">
      <svg viewBox="0 0 24 24" fill="currentColor" width="28" height="28">
        <path d="M12 2C6.48 2 2 6.48 2 12c0 1.54.36 2.99.97 4.29L1 23l6.71-1.97C9.01 21.64 10.46 22 12 22c5.52 0 10-4.48 10-10S17.52 2 12 2zm0 18c-1.3 0-2.54-.36-3.6-.99l-.36-.21-3.99 1.17 1.17-3.99-.21-.36C4.36 14.54 4 13.3 4 12c0-4.41 3.59-8 8-8s8 3.59 8 8-3.59 8-8 8z"/>
      </svg>
    </div>
    <div id="ai-chat-panel" class="ai-chat-panel" style="display:none">
      <div class="ai-chat-header">
        <span>${escapeHtml(panelName)}</span>
        <button class="ai-chat-close" data-act="close-chat">&times;</button>
      </div>
      <div class="ai-chat-messages" id="ai-chat-messages"></div>
      <div class="ai-chat-input-row">
        <input type="text" id="ai-chat-input" placeholder="输入你的分析需求..." />
        <button class="btn primary" data-act="send-chat">发送</button>
      </div>
    </div>
  `;

  try {
    panelState = await API.aiPanel();
  } catch (e) {
    panelState = { layout: [], widgets: [] };
  }

  initGrid(panelState.layout, panelState.widgets);
  renderWidgets(panelState.widgets);

  if (!chatInitialized) {
    initChat(panelState);
    chatInitialized = true;
  }

  const fab = $('#ai-chat-fab');
  if (fab) fab.addEventListener('click', () => toggleChat());

  const closeBtn = view.querySelector('[data-act="close-chat"]');
  if (closeBtn) closeBtn.addEventListener('click', () => toggleChat(false));

  // 发送：按钮点击 + 输入框回车。`chat.js::sendChat` 早就写好了，
  // 之前这里没接线，于是「发送」按钮点了没有任何反应（e2e 的静态校验
  // 就是为抓这类「模板里有、动作表里没有」而存在的，它抓到了）。
  const sendBtn = view.querySelector('[data-act="send-chat"]');
  const chatInput = $('#ai-chat-input');
  if (sendBtn) sendBtn.addEventListener('click', () => sendChat(chatInput?.value || ''));
  if (chatInput) {
    chatInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') sendChat(chatInput.value);
    });
  }

  const clearBtn = view.querySelector('[data-act="clear-panel"]');
  if (clearBtn) {
    clearBtn.addEventListener('click', async () => {
      if (!confirm('确定清空面板上所有组件？')) return;
      try {
        await API.aiPanelClearLayout();
        panelState = { layout: [], widgets: [] };
        clearGrid();
      } catch (err) {
        handleError(err);
      }
    });
  }
}