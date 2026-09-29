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
import { renderKpiCard } from './kpi_card.js';
import { renderBarChart, initBarChart } from './bar_chart.js';
import { renderDonutChart, initDonutChart } from './donut_chart.js';
import { renderDataTable } from './table.js';
import { renderTrendChart, initTrendChart } from './trend_chart.js';
import { renderTextSummary } from './summary.js';

export const WIDGET_RENDERERS = {
  kpi_card: { render: renderKpiCard },
  bar_chart: { render: renderBarChart, init: initBarChart },
  donut_chart: { render: renderDonutChart, init: initDonutChart },
  data_table: { render: renderDataTable },
  trend_chart: { render: renderTrendChart, init: initTrendChart },
  text_summary: { render: renderTextSummary },
};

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
