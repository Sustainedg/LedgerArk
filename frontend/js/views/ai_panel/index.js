/* ============================================================
 * 视图：AI 动态分析面板（多面板支持）
 * ------------------------------------------------------------
 * 顶部工具栏：全局日期选择 | 编辑模式 | 添加组件 | 清空面板
 * 面板区域（Gridstack.js 网格）
 * AI 悬浮头像与对话框已提取到 global-chat.js，由 app.js 全局挂载
 * ============================================================ */
import { $ } from '../../core/dom.js';
import { API } from '../../core/api.js';
import { handleError } from '../../core/notify.js';
import {
  initGrid, renderWidgets, clearGrid,
  setEditMode, isEditMode, getGlobalTimeRange, setGlobalTimeRange,
  refreshAllWidgets, addWidget,
} from './grid.js';
import { setPanelState } from './global-chat.js';
import { openWidgetPicker, closeWidgetPicker, setWidgetPool, setCurrentPanelId } from './widget-picker.js';

const TIME_RANGES = ['30d', '90d', '6m', '1y', 'all'];
const TIME_RANGE_LABELS = { '30d': '30天', '90d': '90天', '6m': '6月', '1y': '1年', 'all': '全部' };

let currentPanelId = null;
let currentPanel = null;

export async function renderAiPanel(view, panelId) {
  currentPanelId = panelId || 'default';

  const globalRange = currentPanel?.globalTimeRange || '6m';

  view.innerHTML = `
    <div class="ai-panel-toolbar">
      <div class="ai-panel-toolbar-left">
        <div class="ai-panel-global-range" id="ai-panel-global-range">
          ${TIME_RANGES.map(r => `
            <button class="ai-range-btn ${r === globalRange ? 'active' : ''}" data-range="${r}">
              ${TIME_RANGE_LABELS[r]}
            </button>
          `).join('')}
        </div>
      </div>
      <div class="ai-panel-toolbar-right">
        <button class="btn" data-act="add-widget">添加组件</button>
        <button class="btn" data-act="toggle-edit" id="ai-panel-edit-btn">编辑模式</button>
        <button class="btn" data-act="clear-panel">清空面板</button>
      </div>
    </div>
    <div id="ai-panel-grid" class="ai-panel-grid"></div>
  `;

  try {
    const resp = await API.aiPanel();
    const panels = resp.panels || [];
    currentPanel = panels.find(p => p.id === currentPanelId) || panels[0] || null;
    if (currentPanel) {
      currentPanelId = currentPanel.id;
    }
  } catch (e) {
    currentPanel = null;
  }

  if (!currentPanel) {
    view.innerHTML = '<div class="empty">面板数据加载失败</div>';
    return;
  }

  setWidgetPool(currentPanel.widgetPool || []);
  setCurrentPanelId(currentPanelId);
  setGlobalTimeRange(currentPanel.globalTimeRange || '6m');

  initGrid(currentPanel.layout, currentPanel.widgets, currentPanel.globalTimeRange, currentPanelId);
  renderWidgets(currentPanel.widgets);

  setPanelState({
    layout: currentPanel.layout,
    widgets: currentPanel.widgets,
    widgetPool: currentPanel.widgetPool,
    name: currentPanel.name,
    panelId: currentPanelId,
  });

  bindToolbarEvents(view);
}

function bindToolbarEvents(view) {
  const rangeContainer = view.querySelector('#ai-panel-global-range');
  if (rangeContainer) {
    rangeContainer.addEventListener('click', async (e) => {
      const btn = e.target.closest('.ai-range-btn');
      if (!btn) return;
      const range = btn.dataset.range;

      view.querySelectorAll('.ai-range-btn').forEach(b => b.classList.toggle('active', b === btn));
      setGlobalTimeRange(range);

      try {
        await API.aiPanelUpdateTimeRange(currentPanelId, { time_range: range });
      } catch (err) {
        handleError(err);
      }

      refreshAllWidgets();
    });
  }

  const editBtn = view.querySelector('[data-act="toggle-edit"]');
  if (editBtn) {
    editBtn.addEventListener('click', () => {
      const newMode = !isEditMode();
      setEditMode(newMode);
      editBtn.textContent = newMode ? '退出编辑' : '编辑模式';
      editBtn.classList.toggle('active', newMode);
      const gridEl = $('#ai-panel-grid');
      if (gridEl) gridEl.classList.toggle('edit-mode', newMode);
    });
  }

  const addBtn = view.querySelector('[data-act="add-widget"]');
  if (addBtn) {
    addBtn.addEventListener('click', () => {
      openWidgetPicker((widget) => {
        addWidget(widget);
      });
    });
  }

  const clearBtn = view.querySelector('[data-act="clear-panel"]');
  if (clearBtn) {
    clearBtn.addEventListener('click', async () => {
      if (!confirm('确定清空面板上所有组件？')) return;
      try {
        await API.aiPanelClearLayout(currentPanelId);
        currentPanel = { ...currentPanel, layout: [], widgets: [] };
        clearGrid();
        setPanelState({
          layout: [],
          widgets: [],
          widgetPool: currentPanel.widgetPool,
          name: currentPanel.name,
          panelId: currentPanelId,
        });
      } catch (err) {
        handleError(err);
      }
    });
  }
}
