/* KPI 卡片 Widget */
import { num } from '../../../core/dom.js';

export function renderKpiCard(item) {
  const data = item.data || {};
  const value = data.value ?? '—';
  const subtitle = data.subtitle || item.subtitle || '';
  const trend = data.trend || item.trend;

  const trendHtml = trend !== undefined
    ? `<span class="kpi-trend ${trend >= 0 ? 'up' : 'down'}">${trend >= 0 ? '+' : ''}${num(trend)}%</span>`
    : '';

  return `
    <div class="kpi-card-content">
      <div class="kpi-value">${typeof value === 'number' ? num(value) : value}</div>
      ${subtitle ? `<div class="kpi-subtitle">${subtitle}</div>` : ''}
      ${trendHtml}
    </div>
  `;
}