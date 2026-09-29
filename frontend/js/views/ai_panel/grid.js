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
import { renderWidgetContent, initWidgetChart } from './widgets/index.js';

let grid = null;
let layoutData = [];
let widgetData = [];
const chartInstances = new Map();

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
      <div class="widget-controls"></div>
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

    initWidgetControls(gridItem, item);
    initChartForWidget(gridItem, item);
  }
}

function initChartForWidget(gridItem, item) {
  const chart = initWidgetChart(gridItem, item);
  if (chart) {
    chartInstances.set(item.id, chart);
  }
}

function destroyChart(wid) {
  const chart = chartInstances.get(wid);
  if (chart) {
    chart.destroy();
    chartInstances.delete(wid);
  }
}

function initWidgetControls(gridItem, item) {
  const controlsContainer = gridItem.querySelector('.widget-controls');
  if (!controlsContainer) return;

  const timeRanges = ['30d', '90d', '6m', '1y', 'all'];
  const timeRangeLabels = { '30d': '30天', '90d': '90天', '6m': '6月', '1y': '1年', 'all': '全部' };

  const hasTimeRange = ['bar_chart', 'trend_chart', 'donut_chart', 'data_table'].includes(item.widgetType);
  if (!hasTimeRange) return;

  const currentRange = item.time_range || item.period || '6m';

  const btnGroup = document.createElement('div');
  btnGroup.className = 'widget-range-group';

  for (const range of timeRanges) {
    const btn = document.createElement('button');
    btn.className = `widget-range-btn ${range === currentRange ? 'active' : ''}`;
    btn.textContent = timeRangeLabels[range];
    btn.dataset.range = range;
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const wid = item.id;
      refreshWidgetData(wid, range);
    });
    btnGroup.appendChild(btn);
  }

  controlsContainer.appendChild(btnGroup);
}

async function refreshWidgetData(wid, timeRange) {
  const idx = widgetData.findIndex(w => w.id === wid);
  if (idx < 0) return;

  const oldWidget = widgetData[idx];
  const widgetReq = {
    ...oldWidget,
    time_range: timeRange,
  };
  delete widgetReq.data;
  delete widgetReq.layout;

  try {
    const resp = await API.aiPanelWidgetData({ widget: widgetReq });
    if (!resp.ok) return;

    const newWidget = resp.widget;
    newWidget.id = wid;
    newWidget.time_range = timeRange;
    widgetData[idx] = newWidget;

    const layoutIdx = layoutData.findIndex(l => l.id === wid);
    if (layoutIdx >= 0) {
      layoutData[layoutIdx].time_range = timeRange;
      layoutData[layoutIdx].data = newWidget.data;
    }

    const gridItems = grid.getGridItems();
    for (const gridEl of gridItems) {
      if (gridEl.gridstackNode?.id === wid) {
        destroyChart(wid);
        const body = gridEl.querySelector('.widget-body');
        if (body) body.innerHTML = renderWidgetContent(newWidget);
        initChartForWidget(gridEl, newWidget);
        const btns = gridEl.querySelectorAll('.widget-range-btn');
        btns.forEach(b => b.classList.toggle('active', b.dataset.range === timeRange));
        break;
      }
    }

    saveLayoutData();
  } catch (err) {
    handleError(err);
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
    time_range: widget.time_range || widget.period || '6m',
  };

  layoutData.push(item);
  widgetData.push({ ...widget, id, time_range: item.time_range });

  if (grid) {
    addWidgetToGrid(item);
    saveLayout();
  } else {
    saveLayoutData();
  }
}

export function removeWidget(wid) {
  if (!grid || !wid) return;

  destroyChart(wid);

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
  chartInstances.forEach(chart => chart.destroy());
  chartInstances.clear();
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
