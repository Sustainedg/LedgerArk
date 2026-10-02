/* 环形图 Widget — 使用 Chart.js */
export function renderDonutChart(item) {
  const data = item.data || [];
  if (!Array.isArray(data) || data.length === 0) {
    return '<div class="empty">暂无数据</div>';
  }

  return `<div class="chart-container"><canvas id="chart-${item.id || ''}"></canvas></div>`;
}

const DONUT_COLORS = [
  '#6366f1', '#22c55e', '#ef4444', '#f59e0b',
  '#3b82f6', '#8b5cf6', '#ec4899', '#14b8a6',
  '#f97316', '#84cc16',
];

export function initDonutChart(container, item) {
  const data = item.data || [];
  if (!Array.isArray(data) || data.length === 0) return null;

  const canvas = container.querySelector(`#chart-${item.id || ''}`);
  if (!canvas || typeof Chart === 'undefined') return null;

  const settings = item.settings || {};
  const showPercent = settings.showPercent ?? true;
  const showLegend = settings.showLegend ?? true;
  const cutoutPct = Math.round((Number(settings.cutout) || 0.5) * 100) + '%';

  const labels = data.map(d => d.label || '');
  const values = data.map(d => Number(d.value) || 0);
  const colors = data.map((_, i) => DONUT_COLORS[i % DONUT_COLORS.length]);

  const chart = new Chart(canvas, {
    type: 'doughnut',
    data: {
      labels,
      datasets: [{
        data: values,
        backgroundColor: colors,
        borderColor: '#fff',
        borderWidth: 2,
        hoverOffset: 8,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      cutout: cutoutPct,
      plugins: {
        legend: {
          display: showLegend,
          position: 'right',
          labels: {
            font: { size: 10 },
            boxWidth: 10,
            padding: 8,
          },
        },
        tooltip: {
          callbacks: {
            label: (ctx) => {
              const total = values.reduce((a, b) => a + b, 0);
              const pct = total > 0 ? (ctx.parsed / total * 100).toFixed(1) : 0;
              const base = `${ctx.label}: ${ctx.parsed.toLocaleString()}`;
              return showPercent ? `${base} (${pct}%)` : base;
            },
          },
        },
      },
    },
  });

  return chart;
}
