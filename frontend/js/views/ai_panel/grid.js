/* ============================================================
 * 网格布局引擎封装（Gridstack.js）
 * ------------------------------------------------------------
 * 拖拽、缩放、碰撞检测、自动排列
 * 布局数据结构与 Gridstack 兼容：
 *   [{ id, x, y, w, h, widgetType, title, data }]
 * ============================================================ */
import { $ } from '../../core/dom.js';
import { API } from '../../core/api.js';
import { handleError } from '../../core/notify.js';
import { renderWidgetContent } from './widgets/index.js';

let grid = null;
let layoutData = [];
let widgetData = [];

export function initGrid(layout, widgets) {
  layoutData = layout || [];
  widgetData = widgets || [];

  const container = $('#ai-panel-grid');
  if (!container) return;

  if (typeof GridStack === 'undefined') {
    container.innerHTML = '<div class="empty">Gridstack.js 未加载，拖拽缩放功能不可用</div>';
    return;
  }

  GridStack.renderCB = (el, w) => {
    if (el && w?.content) el.innerHTML = w.content;
  };

  grid = GridStack.init({
    column: 12,
    cellHeight: 80,
    margin: 8,
    draggable: { handle: '.widget-header' },
    resizable: { handles: 'e,se,s,sw,w' },
    animate: true,
  }, container);

  grid.removeAll();

  for (const item of layoutData) {
    addWidgetToGrid(item);
  }

  grid.on('change', () => saveLayout());
  grid.on('dragstop', () => saveLayout());
  grid.on('resizestop', () => saveLayout());
}

function addWidgetToGrid(item) {
  if (!grid) return;

  const widgetHtml = renderWidgetContent(item);
  const el = document.createElement('div');
  el.className = 'ai-widget';
  el.innerHTML = `
    <div class="widget-header">
      <span class="widget-title">${item.title || ''}</span>
      <button class="widget-remove" data-wid="${item.id || ''}">&times;</button>
    </div>
    <div class="widget-body">${widgetHtml}</div>
  `;

  const gridItem = grid.addWidget({
    id: item.id,
    x: item.x,
    y: item.y,
    w: item.w || 4,
    h: item.h || 2,
    content: el.outerHTML,
  });

  if (gridItem) {
    const removeBtn = gridItem.querySelector('.widget-remove');
    if (removeBtn) {
      removeBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        const wid = removeBtn.dataset.wid;
        removeWidget(wid);
      });
    }
  }
}

export function addWidget(widget) {
  const id = widget.id || `w_${Date.now()}`;
  const item = {
    id,
    x: widget.layout?.x ?? 0,
    y: widget.layout?.y ?? 0,
    w: widget.layout?.w ?? 4,
    h: widget.layout?.h ?? 2,
    widgetType: widget.widgetType,
    title: widget.title,
    data: widget.data || {},
    metric: widget.metric,
    data_source: widget.data_source,
  };

  layoutData.push(item);
  widgetData.push(widget);

  if (grid) {
    addWidgetToGrid(item);
    saveLayout();
  } else {
    saveLayoutData();
  }
}

export function removeWidget(wid) {
  if (!grid || !wid) return;

  const items = grid.getGridItems();
  for (const item of items) {
    if (item.gridstackNode?.id === wid) {
      grid.removeWidget(item);
      break;
    }
  }

  layoutData = layoutData.filter(l => l.id !== wid);
  widgetData = widgetData.filter(w => w.id !== wid);
  saveLayout();
}

export function clearGrid() {
  if (grid) grid.removeAll();
  layoutData = [];
  widgetData = [];
}

export function renderWidgets(widgets) {
  widgetData = widgets || [];
}

async function saveLayout() {
  if (!grid) return;

  const items = grid.save();
  layoutData = items.map(item => {
    const existing = layoutData.find(l => l.id === item.id);
    return {
      ...existing,
      id: item.id,
      x: item.x,
      y: item.y,
      w: item.w,
      h: item.h,
    };
  });

  await saveLayoutData();
}

async function saveLayoutData() {
  try {
    await API.aiPanelSaveLayout({
      layout: layoutData,
      widgets: widgetData,
    });
  } catch (err) {
    handleError(err);
  }
}