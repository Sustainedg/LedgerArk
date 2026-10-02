/* KPI 卡片 Widget */
import { num } from '../../../core/dom.js';

function formatValue(v, fmt) {
  if (v == null || v === '—') return v;
  const n = Number(v);
  if (isNaN(n)) return v;
  if (fmt === 'percent') return n.toFixed(1) + '%';
  if (fmt === 'decimal') return n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (fmt === 'currency') return '¥' + Math.round(n).toLocaleString();
  return Math.round(n).toLocaleString();
}

export function renderKpiCard(item) {
  const data = item.data || {};
  const settings = item.settings || {};
  const valueFormat = settings.valueFormat ?? 'integer';
  const showTrend = settings.showTrend ?? true;
  const unit = settings.unit ?? '';

  const value = data.value ?? '—';
  const subtitle = data.subtitle || item.subtitle || '';
  const trend = showTrend ? (data.trend || item.trend) : undefined;

  const trendHtml = trend !== undefined
    ? `<span class="kpi-trend ${trend >= 0 ? 'up' : 'down'}">${trend >= 0 ? '+' : ''}${num(trend)}%</span>`
    : '';

  const displayValue = typeof value === 'number' ? formatValue(value, valueFormat) : value;

  return `
    <div class="kpi-card-content">
      <div class="kpi-value">${displayValue}${unit ? `<span class="kpi-unit">${unit}</span>` : ''}</div>
      ${subtitle ? `<div class="kpi-subtitle">${subtitle}</div>` : ''}
      ${trendHtml}
    </div>
  `;
}