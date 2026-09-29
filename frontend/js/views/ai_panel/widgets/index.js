/* ============================================================
 * Widget 渲染器注册表
 * ------------------------------------------------------------
 * 每种 widgetType 对应一个渲染函数。
 * AI 只需选择类型和填参数，不需要生成代码。
 * ============================================================ */
import { renderKpiCard } from './kpi_card.js';
import { renderBarChart } from './bar_chart.js';
import { renderDonutChart } from './donut_chart.js';
import { renderDataTable } from './table.js';
import { renderTrendChart } from './trend_chart.js';
import { renderTextSummary } from './summary.js';

export const WIDGET_RENDERERS = {
  kpi_card: renderKpiCard,
  bar_chart: renderBarChart,
  donut_chart: renderDonutChart,
  data_table: renderDataTable,
  trend_chart: renderTrendChart,
  text_summary: renderTextSummary,
};

export function renderWidgetContent(item) {
  const renderer = WIDGET_RENDERERS[item.widgetType];
  if (!renderer) {
    return `<div class="empty">未知组件类型: ${item.widgetType}</div>`;
  }
  try {
    return renderer(item);
  } catch (e) {
    return `<div class="empty">渲染失败: ${e.message}</div>`;
  }
}