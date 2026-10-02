/* 柱状图 Widget — 使用 Chart.js */
function formatValue(v, fmt) {
  if (v == null) return '';
  if (fmt === 'decimal') return Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (fmt === 'currency') return '¥' + Number(v).toLocaleString();
  return Math.round(Number(v)).toLocaleString();
}

const valueLabelPlugin = {
  id: 'barValueLabels',
  afterDatasetsDraw(chart) {
    const opts = chart.options.plugins?.barValueLabels;
    if (!opts?.show) return;
    const fmt = opts.format || 'integer';
    const { ctx, chartArea } = chart;
    if (!chartArea) return;
    ctx.save();
    ctx.font = '10px sans-serif';
    ctx.fillStyle = '#666';
    ctx.textAlign = 'center';
    const { left, right } = chartArea;
    for (let i = 0; i < chart.data.datasets.length; i++) {
      const meta = chart.getDatasetMeta(i);
      const dsData = chart.data.datasets[i].data;
      meta.data.forEach((bar, idx) => {
        const val = dsData[idx] ?? 0;
        const text = formatValue(val, fmt);
        const textWidth = ctx.measureText(text).width;
        let xPos = bar.x;
        if (xPos - textWidth / 2 < left) xPos = left + textWidth / 2;
        if (xPos + textWidth / 2 > right) xPos = right - textWidth / 2;
        const yPos = Math.max(bar.y - 4, 10);
        ctx.fillText(text, xPos, yPos);
      });
    }
    ctx.restore();
  },
};

let _registered = false;
function ensurePluginRegistered() {
  if (_registered || typeof Chart === 'undefined') return;
  Chart.register(valueLabelPlugin);
  _registered = true;
}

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

  ensurePluginRegistered();

  const canvas = container.querySelector(`#chart-${item.id || ''}`);
  if (!canvas || typeof Chart === 'undefined') return null;

  const settings = item.settings || {};
  const showValues = settings.showValues ?? false;
  const valueFormat = settings.valueFormat ?? 'integer';
  const showLegend = settings.showLegend ?? false;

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
          display: showLegend || datasets.length > 1,
          position: 'bottom',
          labels: { font: { size: 10 }, boxWidth: 12 },
        },
        tooltip: {
          callbacks: {
            label: (ctx) => `${ctx.dataset.label}: ${formatValue(ctx.parsed.y, valueFormat)}`,
          },
        },
        barValueLabels: { show: showValues, format: valueFormat },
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
