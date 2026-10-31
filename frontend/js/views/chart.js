/* ============================================================
 * 科目管理视图（企业账本左侧菜单入口）
 * ------------------------------------------------------------
 * 与设置页的「科目管理」标签共用同一套渲染逻辑
 * （views/settings/chart.js），这里只负责套上页面外壳
 * （标题栏 + 容器），然后把渲染委托过去。
 * ============================================================ */
import { mountSetChart } from '../views/settings/chart.js';

export function renderChart(view) {
  view.innerHTML = `
    <header class="page-head">
      <h2 class="page-title">科目管理</h2>
      <span class="muted small">管理企业科目的编码、名称、层级与启停</span>
    </header>
    <div id="chart-container"></div>`;
  mountSetChart(document.getElementById('chart-container'));
}
