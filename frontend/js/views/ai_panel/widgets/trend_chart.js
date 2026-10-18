/* 趋势折线图 Widget — 使用 Chart.js */
import {
  chartContainerHTML, EMPTY_CHART_HTML, resolveCanvas,
  makeValueLabelPlugin, ensurePluginRegistered, defaultScales,
} from './chart-helpers.js';

const trendValuePlugin = makeValueLabelPlugin('trendValueLabels', 8);

export function renderTrendChart(item) {
  const data = item.data || [];
  if (!Array.isArray(data) || data.length === 0) {
    return EMPTY_CHART_HTML;
  }

  return chartContainerHTML(item);
}

export function initTrendChart(container, item) {
  const canvas = resolveCanvas(container, item);
  if (!canvas) return null;

  ensurePluginRegistered(trendValuePlugin);

  const data = item.data || [];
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
      scales: defaultScales(),
    },
  });

  return chart;
}
