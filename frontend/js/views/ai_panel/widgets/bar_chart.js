/* 柱状图 Widget — 复用 charts.js 的 monthlyBarsSVG */
import { num } from '../../../core/dom.js';

export function renderBarChart(item) {
  const data = item.data || [];
  if (!Array.isArray(data) || data.length === 0) {
    return '<div class="empty">暂无数据</div>';
  }

  const maxVal = Math.max(...data.map(d => Math.max(num(d.income), num(d.expense))), 1);
  const barWidth = 100 / data.length;

  const bars = data.map(d => {
    const incomeH = (num(d.income) / maxVal) * 100;
    const expenseH = (num(d.expense) / maxVal) * 100;
    return `
      <div class="bar-group" style="width:${barWidth}%">
        <div class="bar-pair">
          <div class="bar bar-income" style="height:${incomeH}%" title="收入: ${num(d.income)}"></div>
          <div class="bar bar-expense" style="height:${expenseH}%" title="支出: ${num(d.expense)}"></div>
        </div>
        <div class="bar-label">${d.label || ''}</div>
      </div>
    `;
  }).join('');

  return `
    <div class="bar-chart-content">
      <div class="bar-chart-bars">${bars}</div>
      <div class="bar-chart-legend">
        <span class="legend-item"><span class="dot dot-income"></span>收入</span>
        <span class="legend-item"><span class="dot dot-expense"></span>支出</span>
      </div>
    </div>
  `;
}