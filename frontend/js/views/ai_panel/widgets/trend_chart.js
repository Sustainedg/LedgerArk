/* 趋势折线图 Widget — 使用 Chart.js */
export function renderTrendChart(item) {
  const data = item.data || [];
  if (!Array.isArray(data) || data.length === 0) {
    return '<div class="empty">暂无数据</div>';
  }

  return `<div class="chart-container"><canvas id="chart-${item.id || ''}"></canvas></div>`;
}

export function initTrendChart(container, item) {
  const data = item.data || [];
  if (!Array.isArray(data) || data.length === 0) return null;

  const canvas = container.querySelector(`#chart-${item.id || ''}`);
  if (!canvas || typeof Chart === 'undefined') return null;

  const labels = data.map(d => d.label || '');
  const values = data.map(d => Number(d.value) || 0);

  const chart = new Chart(canvas, {
    type: 'line',
    data: {
      labels,
      datasets: [{
        label: item.title || '趋势',
        data: values,
        borderColor: '#6366f1',
        backgroundColor: 'rgba(99, 102, 241, 0.1)',
        borderWidth: 2,
        fill: true,
        tension: 0.3,
        pointRadius: 3,
        pointBackgroundColor: '#6366f1',
        pointHoverRadius: 5,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (ctx) => `${ctx.dataset.label}: ${ctx.parsed.y.toLocaleString()}`,
          },
        },
      },
      scales: {
        x: {
          grid: { display: false },
          ticks: { font: { size: 10 }, color: '#999' },
        },
        y: {
          grid: { color: 'rgba(0,0,0,0.05)' },
          ticks: {
            font: { size: 10 },
            color: '#999',
            callback: (v) => v >= 10000 ? (v / 10000).toFixed(1) + '万' : v.toLocaleString(),
          },
        },
      },
    },
  });

  return chart;
}
