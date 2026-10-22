/* ============================================================
 * Widget 渲染器注册表
 * ------------------------------------------------------------
 * 每种 widgetType 对应一个渲染描述对象：
 *   { render(item) -> html, init?(container, item) -> void }
 *
 * 图表类型（bar_chart / trend_chart / donut_chart）需要 init：
 * render 返回含 <canvas> 的 HTML，init 在 DOM 插入后创建 Chart.js 实例。
 * 非图表类型只需 render，返回纯 HTML。
 * ============================================================ */
import { renderKpiCard, metricIcon } from './kpi_card.js';
import { renderBarChart, initBarChart } from './bar_chart.js';
import { renderDonutChart, initDonutChart } from './donut_chart.js';
import { renderDataTable } from './table.js';
import { renderTrendChart, initTrendChart } from './trend_chart.js';
import { renderTextSummary } from './summary.js';
import { renderCalendarHeatmap, initCalendarHeatmap } from './calendar_heatmap.js';

export const WIDGET_RENDERERS = {
  kpi_card: { render: renderKpiCard },
  bar_chart: { render: renderBarChart, init: initBarChart },
  donut_chart: { render: renderDonutChart, init: initDonutChart },
  data_table: { render: renderDataTable },
  trend_chart: { render: renderTrendChart, init: initTrendChart },
  text_summary: { render: renderTextSummary },
  calendar_heatmap: { render: renderCalendarHeatmap, init: initCalendarHeatmap },
};

export const WIDGET_CATEGORIES = {
  chart: {
    label: '数据图表',
    icon: '📊',
    types: ['bar_chart', 'trend_chart', 'donut_chart', 'calendar_heatmap'],
  },
  metric: {
    label: '数字指标',
    icon: '🔢',
    types: ['kpi_card'],
  },
  table: {
    label: '数据表格',
    icon: '📋',
    types: ['data_table'],
  },
  text: {
    label: '文字摘要',
    icon: '📝',
    types: ['text_summary'],
  },
};

export const WIDGET_TEMPLATES = {
  bar_chart: {
    title: '收支对比柱状图',
    icon: '📊',
    data_source: 'monthly_income_expense',
    defaults: { w: 6, h: 3 },
  },
  trend_chart: {
    title: '净资产趋势',
    icon: '📈',
    data_source: 'net_worth_trend',
    defaults: { w: 6, h: 3 },
  },
  donut_chart: {
    title: '支出分类占比',
    icon: '🍩',
    data_source: 'expense_by_category',
    defaults: { w: 4, h: 3 },
  },
  calendar_heatmap: {
    title: '收支日历图',
    icon: '📅',
    data_source: 'daily_income_expense',
    defaults: { w: 8, h: 4 },
  },
  kpi_card: {
    title: '关键指标',
    icon: '🔢',
    metric: 'net_worth',
    defaults: { w: 3, h: 2 },
  },
  data_table: {
    title: '最近交易',
    icon: '📋',
    data_source: 'recent_transactions',
    defaults: { w: 6, h: 3 },
  },
  text_summary: {
    title: '分析摘要',
    icon: '📝',
    content: '',
    defaults: { w: 4, h: 2 },
  },
};

/* 供 grid.js 给 kpi_card 的标题配图标（渲染器内部用的映射，不经过 widgetType 注册表） */
export { metricIcon };

export function renderWidgetContent(item) {
  const spec = WIDGET_RENDERERS[item.widgetType];
  if (!spec) {
    return `<div class="empty">未知组件类型: ${item.widgetType}</div>`;
  }
  try {
    return spec.render(item);
  } catch (e) {
    return `<div class="empty">渲染失败: ${e.message}</div>`;
  }
}

export function initWidgetChart(container, item) {
  const spec = WIDGET_RENDERERS[item.widgetType];
  if (!spec || !spec.init) return null;
  try {
    return spec.init(container, item);
  } catch (e) {
    console.error('Chart 初始化失败:', e);
    return null;
  }
}
