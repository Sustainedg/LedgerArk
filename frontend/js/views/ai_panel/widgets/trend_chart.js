/* 趋势折线图 Widget — 使用 Chart.js */
function formatValue(v, fmt) {
  if (v == null) return '';
  if (fmt === 'decimal') return Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (fmt === 'currency') return '¥' + Number(v).toLocaleString();
  return Math.round(Number(v)).toLocaleString();
}

const trendValuePlugin = {
  id: 'trendValueLabels',
  afterDatasetsDraw(chart) {
    const opts = chart.options.plugins?.trendValueLabels;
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
      meta.data.forEach((pt, idx) => {
        const val = dsData[idx] ?? 0;
        const text = formatValue(val, fmt);
        const textWidth = ctx.measureText(text).width;
        let xPos = pt.x;
        if (xPos - textWidth / 2 < left) xPos = left + textWidth / 2;
        if (xPos + textWidth / 2 > right) xPos = right - textWidth / 2;
        const yPos = Math.max(pt.y - 8, 10);
        ctx.fillText(text, xPos, yPos);
      });
    }
    ctx.restore();
  },
};

let _registered = false;
function ensurePluginRegistered() {
  if (_registered || typeof Chart === 'undefined') return;
  Chart.register(trendValuePlugin);
  _registered = true;
}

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

  ensurePluginRegistered();

  const canvas = container.querySelector(`#chart-${item.id || ''}`);
  if (!canvas || typeof Chart === 'undefined') return null;

  const settings = item.settings || {};
  const showValues = settings.showValues ?? false;
  const showFill = settings.showFill ?? true;
  const lineTension = settings.lineTension != null ? Number(settings.lineTension) : 0.3;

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
        backgroundColor: showFill ? 'rgba(99, 102, 241, 0.1)' : 'transparent',
        borderWidth: 2,
        fill: showFill,
        tension: lineTension,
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
        trendValueLabels: { show: showValues, format: 'integer' },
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
