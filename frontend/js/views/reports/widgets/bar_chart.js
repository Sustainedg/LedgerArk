/* 柱状图 Widget — 使用 Chart.js */
import {
  formatValue, chartContainerHTML, EMPTY_CHART_HTML, resolveCanvas,
  makeValueLabelPlugin, ensurePluginRegistered, defaultScales,
} from './chart-helpers.js';

const valueLabelPlugin = makeValueLabelPlugin('barValueLabels', 4);

export function renderBarChart(item) {
  const data = item.data || [];
  if (!Array.isArray(data) || data.length === 0) {
    return EMPTY_CHART_HTML;
  }

  return chartContainerHTML(item);
}

export function initBarChart(container, item) {
  const canvas = resolveCanvas(container, item);
  if (!canvas) return null;

  ensurePluginRegistered(valueLabelPlugin);

  const data = item.data || [];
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
      scales: defaultScales(),
    },
  });

  return chart;
}
