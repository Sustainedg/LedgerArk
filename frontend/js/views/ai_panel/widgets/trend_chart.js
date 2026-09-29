/* 趋势折线图 Widget */
import { num } from '../../../core/dom.js';

export function renderTrendChart(item) {
  const data = item.data || [];
  if (!Array.isArray(data) || data.length === 0) {
    return '<div class="empty">暂无数据</div>';
  }

  const values = data.map(d => num(d.value));
  const maxVal = Math.max(...values, 1);
  const minVal = Math.min(...values, 0);
  const range = maxVal - minVal || 1;

  const points = data.map((d, i) => {
    const x = (i / (data.length - 1 || 1)) * 100;
    const y = 100 - ((num(d.value) - minVal) / range) * 80 - 10;
    return `${x},${y}`;
  }).join(' ');

  const labels = data.map((d, i) => {
    if (data.length > 12 && i % Math.ceil(data.length / 6) !== 0) return '';
    const x = (i / (data.length - 1 || 1)) * 100;
    return `<text x="${x}" y="98" font-size="6" text-anchor="middle">${d.label || ''}</text>`;
  }).join('');

  return `
    <div class="trend-chart-content">
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" class="trend-svg">
        <polyline points="${points}" fill="none" stroke="var(--accent, #6366f1)" stroke-width="1.5" />
        ${labels}
      </svg>
    </div>
  `;
}