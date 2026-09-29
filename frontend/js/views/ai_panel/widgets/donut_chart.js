/* 环形图 Widget */
import { num } from '../../../core/dom.js';

export function renderDonutChart(item) {
  const data = item.data || [];
  if (!Array.isArray(data) || data.length === 0) {
    return '<div class="empty">暂无数据</div>';
  }

  const total = data.reduce((sum, d) => sum + num(d.value), 0) || 1;
  let offset = 0;
  const radius = 40;
  const circumference = 2 * Math.PI * radius;

  const segments = data.map((d, i) => {
    const pct = num(d.value) / total;
    const dash = pct * circumference;
    const seg = `
      <circle cx="50" cy="50" r="${radius}" fill="none"
        stroke="var(--donut-color-${i}, hsl(${i * 60}, 70%, 50%))"
        stroke-width="16"
        stroke-dasharray="${dash} ${circumference - dash}"
        stroke-dashoffset="${-offset}"
        transform="rotate(-90 50 50)"
      />
    `;
    offset += dash;
    return seg;
  }).join('');

  const legend = data.map((d, i) => `
    <span class="legend-item">
      <span class="dot" style="background:hsl(${i * 60}, 70%, 50%)"></span>
      ${d.label || ''}: ${num(d.value)}
    </span>
  `).join('');

  return `
    <div class="donut-chart-content">
      <svg viewBox="0 0 100 100" class="donut-svg">${segments}</svg>
      <div class="donut-legend">${legend}</div>
    </div>
  `;
}