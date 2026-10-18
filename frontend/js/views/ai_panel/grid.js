/* ============================================================
 * 网格布局引擎封装（Gridstack.js）
 * ------------------------------------------------------------
 * 拖拽、缩放、碰撞检测、自动排列
 * 布局数据结构与 Gridstack 兼容：
 *   [{ id, x, y, w, h, widgetType, title, data }]
 *
 * 编辑模式：默认 static=true（不可拖拽缩放），切换到编辑模式后启用
 * 全局时间范围：替代 per-widget 时间选择，切换后刷新所有支持时间范围的组件
 * ============================================================ */
import { $ } from '../../core/dom.js';
import { API } from '../../core/api.js';
import { handleError } from '../../core/notify.js';
import { renderWidgetContent, initWidgetChart, metricIcon } from './widgets/index.js';

let grid = null;
let layoutData = [];
let widgetData = [];
let editMode = false;
let globalTimeRange = '6m';
let currentPanelId = null;
const chartInstances = new Map();

export const TIME_RANGE_LABELS = { '30d': '30天', '90d': '90天', '6m': '6月', '1y': '1年', 'all': '全部' };
export const TIME_RANGES = ['30d', '90d', '6m', '1y', 'all'];
const TIME_RANGE_WIDGET_TYPES = ['bar_chart', 'trend_chart', 'donut_chart', 'data_table'];

const WIDGET_SETTINGS_SCHEMA = {
  bar_chart: [
    { key: 'showValues', label: '显示数值', type: 'checkbox', default: false },
    { key: 'valueFormat', label: '数值格式', type: 'select', options: [{ value: 'integer', label: '整数' }, { value: 'decimal', label: '小数' }, { value: 'currency', label: '货币' }], default: 'integer' },
    { key: 'showLegend', label: '显示图例', type: 'checkbox', default: false },
  ],
  trend_chart: [
    { key: 'showValues', label: '显示数值', type: 'checkbox', default: false },
    { key: 'showFill', label: '填充区域', type: 'checkbox', default: true },
    { key: 'lineTension', label: '线条曲度', type: 'select', options: [{ value: '0.4', label: '平滑' }, { value: '0', label: '直线' }], default: '0.4' },
  ],
  donut_chart: [
    { key: 'showPercent', label: '显示百分比', type: 'checkbox', default: true },
    { key: 'showLegend', label: '显示图例', type: 'checkbox', default: true },
    { key: 'cutout', label: '环形大小', type: 'select', options: [{ value: '0.3', label: '小' }, { value: '0.5', label: '中' }, { value: '0.7', label: '大' }], default: '0.5' },
  ],
  kpi_card: [
    { key: 'showTrend', label: '显示趋势', type: 'checkbox', default: true },
    { key: 'valueFormat', label: '数值格式', type: 'select', options: [{ value: 'integer', label: '整数' }, { value: 'decimal', label: '小数' }, { value: 'currency', label: '货币' }, { value: 'percent', label: '百分比' }], default: 'integer' },
    { key: 'unit', label: '单位', type: 'input', default: '' },
  ],
  data_table: [
    { key: 'limit', label: '行数限制', type: 'input', default: '10' },
  ],
  text_summary: [],
};

export function initGrid(layout, widgets, timeRange, panelId) {
  layoutData = layout || [];
  widgetData = widgets || [];
  globalTimeRange = timeRange || '6m';
  currentPanelId = panelId || null;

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
    staticGrid: true,
  }, container);

  grid.removeAll();

  for (const item of layoutData) {
    addWidgetToGrid(item);
  }

  grid.on('change', () => saveLayout());
  grid.on('dragstop', () => saveLayout());
  grid.on('resizestop', () => saveLayout());
}

export function setEditMode(enabled) {
  editMode = enabled;
  if (!grid) return;
  grid.setStatic(!enabled);

  const gridEl = $('#ai-panel-grid');
  if (gridEl) {
    gridEl.querySelectorAll('.widget-title').forEach(el => {
      if (enabled) {
        el.setAttribute('contenteditable', 'true');
        el.classList.add('editable-title');
      } else {
        el.removeAttribute('contenteditable');
        el.classList.remove('editable-title');
      }
    });
  }
}

export function isEditMode() {
  return editMode;
}

export function getGlobalTimeRange() {
  return globalTimeRange;
}

export function setGlobalTimeRange(range) {
  globalTimeRange = range;
}

export async function refreshAllWidgets() {
  const timeRangeWidgets = widgetData.filter(w =>
    TIME_RANGE_WIDGET_TYPES.includes(w.widgetType)
  );

  for (const widget of timeRangeWidgets) {
    await refreshWidgetData(widget.id, globalTimeRange);
  }
}

function addWidgetToGrid(item) {
  if (!grid) return;

  const widgetHtml = renderWidgetContent(item);
  const el = document.createElement('div');
  /* 带上类型类名：卡片样式按类型分化（KPI 的标题要降级成 `.kpi .label` 那样的小字标签，
     图表 / 表格的标题仍是小节标题），所以样式需要一个挂点。 */
  el.className = item.widgetType ? `ai-widget ai-widget-${item.widgetType}` : 'ai-widget';
  /* 图标放标题**外面** —— 标题在编辑模式下是 contenteditable，
     放进去会在改写文本时被一起抹掉。 */
  const iconHtml = item.widgetType === 'kpi_card' ? metricIcon(item.metric) : '';
  el.innerHTML = `
    <div class="widget-header">
      ${iconHtml ? `<span class="widget-icon">${iconHtml}</span>` : ''}
      <span class="widget-title" data-wid="${item.id || ''}">${item.title || ''}</span>
      <div class="widget-controls">
        <button class="widget-settings-btn" data-wid="${item.id || ''}" title="设置">
          <svg viewBox="0 0 24 24" fill="currentColor" width="14" height="14">
            <path d="M19.14 12.94c.04-.3.06-.61.06-.94 0-.32-.02-.64-.07-.94l2.03-1.58c.18-.14.23-.41.12-.61l-1.92-3.32c-.12-.22-.37-.29-.59-.22l-2.39.96c-.5-.38-1.03-.7-1.62-.94l-.36-2.54c-.04-.24-.24-.41-.48-.41h-3.84c-.24 0-.43.17-.47.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96c-.22-.08-.47 0-.59.22L2.74 8.87c-.12.21-.08.47.12.61l2.03 1.58c-.05.3-.09.63-.09.94s.02.64.07.94l-2.03 1.58c-.18.14-.23.41-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .44-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32c.12-.22.07-.47-.12-.61l-2.01-1.58zM12 15.6c-1.98 0-3.6-1.62-3.6-3.6s1.62-3.6 3.6-3.6 3.6 1.62 3.6 3.6-1.62 3.6-3.6 3.6z"/>
          </svg>
        </button>
      </div>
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

    const settingsBtn = gridItem.querySelector('.widget-settings-btn');
    if (settingsBtn) {
      settingsBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        const wid = settingsBtn.dataset.wid;
        openWidgetSettings(wid);
      });
    }

    const titleEl = gridItem.querySelector('.widget-title');
    if (titleEl) {
      titleEl.addEventListener('blur', () => {
        const wid = titleEl.dataset.wid;
        const newTitle = titleEl.textContent.trim();
        if (wid && newTitle) {
          updateWidgetTitle(wid, newTitle);
        }
      });
      titleEl.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          titleEl.blur();
        }
      });
      titleEl.addEventListener('mousedown', (e) => {
        if (editMode) e.stopPropagation();
      });
    }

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

function updateWidgetTitle(wid, newTitle) {
  const layoutIdx = layoutData.findIndex(l => l.id === wid);
  if (layoutIdx >= 0) {
    layoutData[layoutIdx].title = newTitle;
  }
  const dataIdx = widgetData.findIndex(w => w.id === wid);
  if (dataIdx >= 0) {
    widgetData[dataIdx].title = newTitle;
  }
  saveLayoutData();
}

function openWidgetSettings(wid) {
  const widget = widgetData.find(w => w.id === wid);
  if (!widget) return;

  const schema = WIDGET_SETTINGS_SCHEMA[widget.widgetType] || [];
  if (!schema.length) return;

  const currentSettings = widget.settings || {};

  const overlay = document.createElement('div');
  overlay.className = 'widget-settings-overlay';

  const formHtml = schema.map(field => {
    const val = currentSettings[field.key] ?? field.default;
    if (field.type === 'checkbox') {
      return `
        <label class="widget-settings-row">
          <span>${field.label}</span>
          <input type="checkbox" data-key="${field.key}" ${val ? 'checked' : ''} />
        </label>
      `;
    }
    if (field.type === 'select') {
      return `
        <label class="widget-settings-row">
          <span>${field.label}</span>
          <select data-key="${field.key}">
            ${field.options.map(opt => `<option value="${opt.value}" ${opt.value == val ? 'selected' : ''}>${opt.label}</option>`).join('')}
          </select>
        </label>
      `;
    }
    if (field.type === 'input') {
      return `
        <label class="widget-settings-row">
          <span>${field.label}</span>
          <input type="text" data-key="${field.key}" value="${val}" />
        </label>
      `;
    }
    return '';
  }).join('');

  overlay.innerHTML = `
    <div class="widget-settings-modal">
      <div class="widget-settings-header">
        <span>组件设置 - ${widget.title || ''}</span>
        <button class="widget-settings-close">&times;</button>
      </div>
      <div class="widget-settings-body">
        ${formHtml}
      </div>
      <div class="widget-settings-footer">
        <button class="btn primary" id="widget-settings-save">保存</button>
      </div>
    </div>
  `;

  document.body.appendChild(overlay);

  overlay.querySelector('.widget-settings-close').addEventListener('click', () => overlay.remove());
  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) overlay.remove();
  });

  overlay.querySelector('#widget-settings-save').addEventListener('click', () => {
    const newSettings = {};
    overlay.querySelectorAll('[data-key]').forEach(input => {
      const key = input.dataset.key;
      if (input.type === 'checkbox') {
        newSettings[key] = input.checked;
      } else {
        newSettings[key] = input.value;
      }
    });

    applyWidgetSettings(wid, newSettings);
    overlay.remove();
  });
}

function applyWidgetSettings(wid, settings) {
  const dataIdx = widgetData.findIndex(w => w.id === wid);
  if (dataIdx < 0) return;

  widgetData[dataIdx].settings = settings;

  const layoutIdx = layoutData.findIndex(l => l.id === wid);
  if (layoutIdx >= 0) {
    layoutData[layoutIdx].settings = settings;
  }

  const gridItems = grid.getGridItems();
  for (const gridEl of gridItems) {
    if (gridEl.gridstackNode?.id === wid) {
      destroyChart(wid);
      const body = gridEl.querySelector('.widget-body');
      if (body) body.innerHTML = renderWidgetContent(widgetData[dataIdx]);
      initChartForWidget(gridEl, widgetData[dataIdx]);
      break;
    }
  }

  saveLayoutData();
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
    w: widget.layout?.w ?? widget.w ?? 4,
    h: widget.layout?.h ?? widget.h ?? 2,
    widgetType: widget.widgetType,
    title: widget.title,
    data: widget.data || {},
    metric: widget.metric,
    data_source: widget.data_source,
    time_range: widget.time_range || globalTimeRange,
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
  if (!currentPanelId) return;
  try {
    await API.aiPanelSaveLayout(currentPanelId, {
      layout: layoutData,
      widgets: widgetData,
    });
  } catch (err) {
    handleError(err);
  }
}
