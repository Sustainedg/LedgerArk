/* 柱状图 Widget — 使用 Chart.js */
export function renderBarChart(item) {
  const data = item.data || [];
  if (!Array.isArray(data) || data.length === 0) {
    return '<div class="empty">暂无数据</div>';
  }

  return `<div class="chart-container"><canvas id="chart-${item.id || ''}"></canvas></div>`;
}

export function initBarChart(container, item) {
  const data = item.data || [];
  if (!Array.isArray(data) || data.length === 0) return null;

  const canvas = container.querySelector(`#chart-${item.id || ''}`);
  if (!canvas || typeof Chart === 'undefined') return null;

  const labels = data.map(d => d.label || '');
  const hasIncome = data.some(d => d.income !== undefined);
  const hasExpense = data.some(d => d.expense !== undefined);

  const datasets = [];
  if (hasIncome) {
    datasets.push({
      label: '收入',
      data: data.map(d => Number(d.income) || 0),
      backgroundColor: 'rgba(34, 197, 94, 0.7)',
      borderColor: '#22c55e',
      borderWidth: 1,
      borderRadius: 4,
    });
  }
  if (hasExpense) {
    datasets.push({
      label: '支出',
      data: data.map(d => Number(d.expense) || 0),
      backgroundColor: 'rgba(239, 68, 68, 0.7)',
      borderColor: '#ef4444',
      borderWidth: 1,
      borderRadius: 4,
    });
  }

  const chart = new Chart(canvas, {
    type: 'bar',
    data: { labels, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: {
          display: datasets.length > 1,
          position: 'bottom',
          labels: { font: { size: 10 }, boxWidth: 12 },
        },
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
