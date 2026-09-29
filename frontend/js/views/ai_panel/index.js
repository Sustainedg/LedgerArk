/* ============================================================
 * 视图：AI 动态分析面板
 * ------------------------------------------------------------
 * 面板区域（Gridstack.js 网格）
 * AI 悬浮头像与对话框已提取到 global-chat.js，由 app.js 全局挂载
 * ============================================================ */
import { API } from '../../core/api.js';
import { handleError } from '../../core/notify.js';
import { initGrid, renderWidgets, clearGrid } from './grid.js';
import { setPanelState, sendChat } from './global-chat.js';

let panelState = { layout: [], widgets: [] };

export async function renderAiPanel(view) {
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">通过 AI 对话动态生成数据分析组件，拖拽缩放自定义排版。</div>
      <div class="row" style="gap:8px">
        <button class="btn" data-act="clear-panel">清空面板</button>
      </div>
    </div>
    <div id="ai-panel-grid" class="ai-panel-grid"></div>
  `;

  try {
    panelState = await API.aiPanel();
  } catch (e) {
    panelState = { layout: [], widgets: [] };
  }

  initGrid(panelState.layout, panelState.widgets);
  renderWidgets(panelState.widgets);

  setPanelState(panelState);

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
        setPanelState(panelState);
      } catch (err) {
        handleError(err);
      }
    });
  }
}
