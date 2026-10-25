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
let mobileLayoutData = [];
/* 桌面布局在手机模式期间由这个变量持有（layoutData 会被手机坐标占用） */
let desktopLayoutBackup = [];
let widgetData = [];
let editMode = false;
let globalTimeRange = '6m';
let currentPanelId = null;
const chartInstances = new Map();

/* ---- 双布局模式（2026-10-20 移动端优化） --------------------------------
 * panelMode 只有两个值：
 *   'desktop' —— 12 列网格，读写 layout（桌面布局）
 *   'mobile'  —— 1 列网格，读写 mobileLayout（手机布局）
 * 手机上有两种进入方式：真机窄屏（matchMedia）自动进；桌面上开「手机预览」
 * 手动进（编辑模式里那个按钮）。两套布局各存各的，互不覆盖 —— saveLayoutData
 * 发请求时带 mobile 标志，后端按它决定写哪个字段。 */
let panelMode = 'desktop';

const MOBILE_QUERY = '(max-width: 680px)';

export function isMobileMode() {
  return panelMode === 'mobile';
}

function resolveMobileLayout(panel) {
  /* 手机布局缺失时派生一份（与后端 _derive_mobile_layout 同一套规则：
   * 桌面组件按 y→x 排序压成单列）。两端各写一份是因为前端可能在后端
   * 落库失败时也要能渲染，而迁移只发生在后端读面板那一次。 */
  if (Array.isArray(panel?.mobileLayout) && panel.mobileLayout.length) {
    return panel.mobileLayout;
  }
  const desktop = panel?.layout || [];
  return desktop
    .slice()
    .sort((a, b) => ((a.y || 0) - (b.y || 0)) || ((a.x || 0) - (b.x || 0)))
    .map((node, idx) => ({ ...node, w: 1, y: idx }));
}

export const TIME_RANGE_LABELS = { '30d': '30天', '90d': '90天', '6m': '6月', '1y': '1年', 'all': '全部' };
export const TIME_RANGES = ['30d', '90d', '6m', '1y', 'all'];
const TIME_RANGE_WIDGET_TYPES = ['bar_chart', 'trend_chart', 'donut_chart', 'data_table', 'calendar_heatmap'];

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
  calendar_heatmap: [
    { key: 'displayMode', label: '显示模式', type: 'select', options: [{ value: 'heatmap', label: '热力图' }, { value: 'calendar', label: '完整日历' }], default: 'heatmap' },
  ],
  text_summary: [],
};

/* 布局/组件数组按 id 去重（保留最后一份）。
 * 后端读取路径已自愈，这里是前端侧的防御 —— 两道闸的原因：
 * 老库的污染数据可能经任何一条没走 get_panels 的路径进来（备份回灌 /
 * 缓存），渲染几百个 Chart 实例会把页面直接冻死。 */
function dedupById(arr) {
  if (!Array.isArray(arr)) return arr;
  const seen = new Set();
  const kept = [];
  for (let i = arr.length - 1; i >= 0; i--) {
    const n = arr[i];
    if (!n || typeof n !== 'object') continue;
    const id = n.id;
    if (id == null || !seen.has(id)) {
      if (id != null) seen.add(id);
      kept.push(n);
    }
  }
  return kept.reverse();
}

export function initGrid(layout, widgets, timeRange, panelId, mobileLayout) {
  /* 参数 mobileLayout 与 widgets 一样是「面板数据的平行视图」：桌面 / 手机
   * 两套坐标都在手上，模式切换（预览开关 / 视口变化）时不用重新拉接口。 */
  mobileLayoutData = dedupById(mobileLayout);
  widgetData = dedupById(widgets);
  globalTimeRange = timeRange || '6m';
  currentPanelId = panelId || null;

  const container = $('#reports-grid');
  if (!container) return;

  if (typeof GridStack === 'undefined') {
    container.innerHTML = '<div class="empty">Gridstack.js 未加载，拖拽缩放功能不可用</div>';
    return;
  }

  /* 上一个面板渲染残留的 chart 实例先安全销毁（含热力图的 { applySize } 对象）。
   * 🚨 不清掉的话：切面板后旧 canvas 上还挂着 Chart，resize 事件继续往已不存在的
   * DOM 上画 —— 泄漏 + 控制台报错；而 heatmap 对象没有 destroy()，裸调会抛
   * TypeError（老代码 initGrid 重渲染就会炸）。 */
  destroyAllCharts();

  /* 上一个 GridStack 实例若还在（视图重渲染时 #reports-grid 被 innerHTML 换过内容，
   * 但容器元素本身可能复用），先拆掉再重建 —— destroy(false) 会留残留 DOM，
   * GridStack.init 的 auto 路径会把它们重新收编成「空白组件」（同 id 重复渲染）。 */
  if (grid) {
    grid.destroy(false);
    grid = null;
  }
  container.querySelectorAll('.grid-stack-item').forEach(el => el.remove());
  container.classList.remove('grid-stack-instance-regenerate');

  /* 真机窄屏自动进手机模式；桌面预览则由 setPanelMode() 显式切。
   * initGrid 每次渲染面板都会跑，这里以当前视口为准（预览开关在视图层管）。 */
  panelMode = window.matchMedia(MOBILE_QUERY).matches ? 'mobile' : 'desktop';
  desktopLayoutBackup = dedupById(layout);
  layoutData = panelMode === 'mobile'
    ? resolveMobileLayout({ layout: desktopLayoutBackup, mobileLayout: mobileLayoutData })
    : desktopLayoutBackup;

  GridStack.renderCB = (el, w) => {
    if (el && w?.content) el.innerHTML = w.content;
  };

  grid = GridStack.init({
    /* 手机模式 1 列：卡宽由列数决定，w>1 的桌面坐标被压回单列；
     * 桌面维持 12 列原样。 */
    column: panelMode === 'mobile' ? 1 : 12,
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
  grid.on('resizestop', () => { rerenderNonCanvasWidgets(); saveLayout(); });
}

/* resizestop 后重渲染非 Canvas 组件（calendar_heatmap 等 HTML/CSS 渲染器）：
 * Chart.js 的 canvas 自带 responsive:true 会自动 resize，但纯 HTML 组件
 * 的格子尺寸需要重新计算 —— render 刷新 HTML，init 按新容器尺寸算格子 px。 */
const NONCANVAS_RERENDER_TYPES = new Set(['calendar_heatmap']);

function rerenderNonCanvasWidgets() {
  if (!grid) return;
  for (const item of widgetData) {
    if (!NONCANVAS_RERENDER_TYPES.has(item.widgetType)) continue;
    const gridItems = grid.getGridItems();
    for (const gridEl of gridItems) {
      if (gridEl.gridstackNode?.id === item.id) {
        const body = gridEl.querySelector('.widget-body');
        if (body) {
          body.innerHTML = renderWidgetContent(item);
          /* 重新 init：按新容器尺寸计算格子像素（热力图模式） */
          initChartForWidget(gridEl, item);
        }
        break;
      }
    }
  }
}

export function setEditMode(enabled) {
  editMode = enabled;
  if (!grid) return;
  grid.setStatic(!enabled);

  const gridEl = $('#reports-grid');
  if (gridEl) applyEditableState(gridEl);
}

/* 编辑态的可编辑元素统一在这里挂/摘：标题（.widget-title）与 KPI 说明行
 * （.kpi-subtitle）。单独抽出来是因为组件内容会被重渲染（数据刷新 / 设置
 * 变更都会重建 .widget-body）—— 重建后 contenteditable 会丢，渲染完必须
 * 重挂一次，否则「编辑模式下刷个数据就再也点不进说明行」。 */
function applyEditableState(scope) {
  scope.querySelectorAll('.widget-title').forEach(el => {
    if (editMode) {
      el.setAttribute('contenteditable', 'true');
      el.classList.add('editable-title');
    } else {
      el.removeAttribute('contenteditable');
      el.classList.remove('editable-title');
    }
  });
  scope.querySelectorAll('.kpi-subtitle').forEach(el => {
    if (editMode) {
      el.setAttribute('contenteditable', 'true');
      el.classList.add('editable-subtitle');
      el.classList.remove('is-empty');
    } else {
      el.removeAttribute('contenteditable');
      el.classList.remove('editable-subtitle');
      /* 退出编辑后按实际内容恢复空标记（CSS 靠它隐藏空行） */
      if (!el.textContent.trim()) el.classList.add('is-empty');
    }
  });
}

/* ---- 模式切换：桌面 ⇄ 手机（真机视口或预览开关触发） ----
 * GridStack 的 column 数只能在 init 时定，运行期 grid.column(n) 会把新坐标
 * 直接写进当前 nodes —— 那正是「切个列数把桌面布局毁了」的事故路径。
 * 所以这里不复用实例，而是拆掉重建，且拆之前先把当前布局收进对应的
 * layoutData / mobileLayoutData 槽位。 */
export function setPanelMode(mode) {
  if (mode !== 'desktop' && mode !== 'mobile') return;
  if (mode === panelMode) return;

  /* 拆网格前收走当前坐标（若还在编辑态，用户未保存的拖拽也一并收进对应槽） */
  collectCurrentLayout();

  panelMode = mode;

  const container = $('#reports-grid');
  if (!container) return;

  /* 图表实例挂在 canvas 上，重建 DOM 前必须 destroy，否则 Chart.js 泄漏 + resize 报错。
   * 🚨 destroyAllCharts 用安全销毁：chartInstances 里不只有 Chart.js 实例 ——
   * calendar_heatmap 的 init 返回 { applySize } 这种普通对象，直接 .destroy()
   * 会抛 TypeError 把整个切换回调炸掉（「点手机预览没反应」的事故形态）。 */
  destroyAllCharts();

  if (grid) {
    /* 🚨 destroy(false) 只拆引擎节点，.grid-stack-item DOM 会**原样残留**在容器里
     * （gs-id / gs-x / gs-y / gs-w / gs-h 属性都还在）。而 GridStack.init 的 auto
     * 路径会把残留 DOM 重新收编成组件（_readAttr 读回 gs-id）—— 于是同一份
     * layoutData 被渲染两遍：残留卡 + 新添加卡，Chart 已销毁所以残留卡是空白。
     * 所以这里必须亲手把残留 DOM 清干净，再重建。 */
    grid.destroy(false);
    grid = null;
    container.querySelectorAll('.grid-stack-item').forEach(el => el.remove());
    container.classList.remove('grid-stack-instance-regenerate');
  }

  layoutData = panelMode === 'mobile'
    ? resolveMobileLayout({ layout: desktopLayoutBackup, mobileLayout: mobileLayoutData })
    : (desktopLayoutBackup || []);

  grid = GridStack.init({
    column: panelMode === 'mobile' ? 1 : 12,
    cellHeight: 80,
    margin: 8,
    draggable: { handle: '.widget-header' },
    resizable: { handles: 'e,se,s,sw,w' },
    animate: true,
    staticGrid: true,
  }, container);

  for (const item of layoutData) {
    addWidgetToGrid(item);
  }

  grid.on('change', () => saveLayout());
  grid.on('dragstop', () => saveLayout());
  grid.on('resizestop', () => { rerenderNonCanvasWidgets(); saveLayout(); });

  /* 编辑态跨模式保留（预览时通常正开着编辑模式） */
  if (editMode) setEditMode(true);
}

/* 当前网格坐标收进「当前模式对应的那个槽」。桌面模式写 layoutData、
 * 手机模式写 mobileLayoutData —— 之后无论怎么切，两份数据互不污染。 */
function collectCurrentLayout() {
  if (!grid) return;
  const items = grid.save();
  const collected = items.map(item => {
    const existing = layoutData.find(l => l.id === item.id)
      || mobileLayoutData.find(l => l.id === item.id);
    return {
      ...existing,
      id: item.id,
      x: item.x,
      y: item.y,
      w: item.w,
      h: item.h,
    };
  });
  if (panelMode === 'mobile') {
    mobileLayoutData = collected;
  } else {
    desktopLayoutBackup = collected;
    layoutData = collected;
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
  el.className = item.widgetType ? `reports-widget reports-widget-${item.widgetType}` : 'reports-widget';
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

    /* KPI 说明行：编辑模式下点进去直接改文字（与标题同一套 contenteditable
     * 交互）。与标题的差异：允许清空（空串是合法值 —— 用户删掉说明），
     * blur 即保存，Enter 收起键盘。 */
    const subtitleEl = gridItem.querySelector('.kpi-subtitle');
    if (subtitleEl) {
      subtitleEl.addEventListener('blur', () => {
        const wid = subtitleEl.dataset.wid;
        const newSubtitle = subtitleEl.textContent.trim();
        if (wid) {
          updateWidgetSubtitle(wid, newSubtitle);
        }
      });
      subtitleEl.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          subtitleEl.blur();
        }
      });
      subtitleEl.addEventListener('mousedown', (e) => {
        /* 编辑模式点说明行不应触发 GridStack 拖拽 */
        if (editMode) e.stopPropagation();
      });
    }

    initChartForWidget(gridItem, item);

    /* 编辑模式下新加的组件直接带上可编辑态（标题 / KPI 说明行），
     * 不然要退出再进一次编辑模式才点得进去。 */
    if (editMode) applyEditableState(gridItem);
  }
}

function initChartForWidget(gridItem, item) {
  const chart = initWidgetChart(gridItem, item);
  if (chart) {
    chartInstances.set(item.id, chart);
  }
}

/* 安全销毁：chartInstances 里 chartInstances.get(wid) 可能是 Chart.js 实例，
 * 也可能是 calendar_heatmap 的 { applySize } 普通对象 —— 只有 Chart.js 实例
 * 才有 destroy()。不分青红皂白调 .destroy() 会抛 TypeError，把点击回调
 * 整个炸掉（表现为「点了没反应」，且组件永远删不掉）。 */
function destroyChart(wid) {
  const chart = chartInstances.get(wid);
  if (chart) {
    try {
      if (typeof chart.destroy === 'function') chart.destroy();
    } catch (e) {
      console.warn('chart destroy 失败:', e);
    }
    chartInstances.delete(wid);
  }
}

function destroyAllCharts() {
  chartInstances.forEach((chart, wid) => destroyChart(wid));
  chartInstances.clear();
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
  /* 标题是共享字段：另一套布局里同名组件也要改，否则切模式后旧标题复活 */
  const other = (panelMode === 'mobile' ? desktopLayoutBackup : mobileLayoutData)
    .find(l => l.id === wid);
  if (other) other.title = newTitle;
  saveLayoutData();
}

/* KPI 说明行（subtitle）：编辑模式下用户手写的指标说明。
 * 与 title 同为「共享非坐标字段」—— syncSharedFields 会把它同步进三处
 * （当前布局 / 桌面备份 / 手机布局），后端 _sync_widget_ids 落库时同样
 * 带上，切端 / 刷新都不丢。空串合法（清空说明）。 */
function updateWidgetSubtitle(wid, newSubtitle) {
  const dataIdx = widgetData.findIndex(w => w.id === wid);
  if (dataIdx < 0) return;
  widgetData[dataIdx].subtitle = newSubtitle;
  syncSharedFields(wid, { subtitle: newSubtitle });
  saveLayoutData();
}

/* 把 wid 的非坐标字段（title/settings/time_range/data…）同步进两套布局。
 * 坐标（x/y/w/h）不动 —— 那是两套布局各自的地盘。 */
function syncSharedFields(wid, patch) {
  for (const arr of [layoutData, desktopLayoutBackup, mobileLayoutData]) {
    const idx = arr.findIndex(l => l.id === wid);
    if (idx >= 0) Object.assign(arr[idx], patch);
  }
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
  /* settings 两套布局共享：另一套里的同名组件同步改（坐标不动） */
  syncSharedFields(wid, { settings });

  const gridItems = grid.getGridItems();
  for (const gridEl of gridItems) {
    if (gridEl.gridstackNode?.id === wid) {
      destroyChart(wid);
      const body = gridEl.querySelector('.widget-body');
      if (body) body.innerHTML = renderWidgetContent(widgetData[dataIdx]);
      initChartForWidget(gridEl, widgetData[dataIdx]);
      /* 设置弹窗改完重渲染 —— 同 refreshWidgetData：重挂可编辑态 */
      if (editMode) applyEditableState(gridEl);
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
    const resp = await API.reportsWidgetData({ widget: widgetReq });
    if (!resp.ok) return;

    const newWidget = resp.widget;
    newWidget.id = wid;
    newWidget.time_range = timeRange;
    widgetData[idx] = newWidget;

    /* time_range / data 也是共享字段：两套布局同步（切模式后图表不至于
     * 还是旧时间范围的缓存数据） */
    syncSharedFields(wid, { time_range: timeRange, data: newWidget.data });

    const gridItems = grid.getGridItems();
    for (const gridEl of gridItems) {
      if (gridEl.gridstackNode?.id === wid) {
        destroyChart(wid);
        const body = gridEl.querySelector('.widget-body');
        if (body) body.innerHTML = renderWidgetContent(newWidget);
        initChartForWidget(gridEl, newWidget);
        /* 重渲染换掉了整个 body —— KPI 说明行的 contenteditable 随旧 DOM 丢了，
         * 编辑模式下重挂一次（标题在 header 里不受影响，一起挂也无妨）。 */
        if (editMode) applyEditableState(gridEl);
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
    w: widget.layout?.w ?? widget.w ?? (panelMode === 'mobile' ? 1 : 4),
    h: widget.layout?.h ?? widget.h ?? 2,
    widgetType: widget.widgetType,
    title: widget.title,
    data: widget.data || {},
    metric: widget.metric,
    data_source: widget.data_source,
    time_range: widget.time_range || globalTimeRange,
  };

  layoutData.push(item);
  /* 新组件两套布局都要登记（id 配对 / 数据共享，坐标各自合适）：
   * 手机那套压成单列追加；桌面那套（当前若是手机模式）按模板默认宽度登记，
   * 用户切回桌面时它就在网格末尾等着，不用重新「添加」。 */
  mobileLayoutData.push({ ...item, w: 1, y: mobileLayoutData.length });
  if (panelMode === 'mobile') {
    desktopLayoutBackup.push({ ...item, w: widget.layout?.w ?? widget.w ?? 4,
      x: widget.layout?.x ?? undefined, y: widget.layout?.y ?? undefined });
  }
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

  /* 删除是全局语义：三处（当前布局 / 桌面备份 / 手机布局）都要清，
   * 否则切个模式被删的组件又复活 */
  layoutData = layoutData.filter(l => l.id !== wid);
  desktopLayoutBackup = desktopLayoutBackup.filter(l => l.id !== wid);
  mobileLayoutData = mobileLayoutData.filter(l => l.id !== wid);
  widgetData = widgetData.filter(w => w.id !== wid);
  saveLayout();
}

export function clearGrid(mobileOnly = false) {
  destroyAllCharts();
  if (grid) grid.removeAll();
  if (mobileOnly) {
    /* 只清手机布局：组件清单 / 桌面布局不动（清空手机布局后由 rebuildGrid 派生新默认） */
    mobileLayoutData = [];
  } else {
    layoutData = [];
    mobileLayoutData = [];
    widgetData = [];
    desktopLayoutBackup = [];
  }
}

/* 按当前模式与内存数据原地重建网格（清空手机布局后派生新默认时用）。
 * 与 setPanelMode 的区别：不切换模式，只把「当前模式应显示的布局」重新挂上。 */
export function rebuildGrid() {
  if (!grid) return;
  destroyAllCharts();
  grid.removeAll();

  layoutData = panelMode === 'mobile'
    ? resolveMobileLayout({ layout: desktopLayoutBackup, mobileLayout: mobileLayoutData })
    : (desktopLayoutBackup || []);

  for (const item of layoutData) {
    addWidgetToGrid(item);
  }
}

export function renderWidgets(widgets) {
  widgetData = widgets || [];
}

async function saveLayout() {
  if (!grid) return;

  const items = grid.save();
  const target = items.map(item => {
    const existing = layoutData.find(l => l.id === item.id)
      || mobileLayoutData.find(l => l.id === item.id);
    return {
      ...existing,
      id: item.id,
      x: item.x,
      y: item.y,
      w: item.w,
      h: item.h,
    };
  });

  /* 🚨 mode 守卫 —— 双布局互不影响的最后一道闸：
   * 手机模式下网格坐标写进 mobileLayoutData（发请求时 mobile: true），
   * 桌面坐标原样躺在 desktopLayoutBackup 里一个字节都不动；反之亦然。
   * GridStack 列数切换 / 碰撞重排都会触发 'change' —— 那正是当年
   * 「响应式降列把桌面布局写坏」的事故形态，这里按当前模式分流后，
   * 任何一端都不可能覆盖另一端。 */
  if (panelMode === 'mobile') {
    mobileLayoutData = target;
  } else {
    layoutData = target;
    desktopLayoutBackup = target;
  }

  await saveLayoutData();
}

async function saveLayoutData() {
  if (!currentPanelId) return;
  try {
    await API.reportsSaveLayout(currentPanelId, {
      layout: panelMode === 'mobile' ? mobileLayoutData : layoutData,
      widgets: widgetData,
      mobile: panelMode === 'mobile',
    });
  } catch (err) {
    handleError(err);
  }
}
