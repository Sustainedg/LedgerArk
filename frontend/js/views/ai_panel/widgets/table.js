/* 数据表格 Widget */
import { escapeHtml, num } from '../../../core/dom.js';

export function renderDataTable(item) {
  const data = item.data || {};
  const rows = data.rows || [];
  const columns = data.columns || (rows.length > 0 ? Object.keys(rows[0]) : []);

  if (rows.length === 0) {
    return '<div class="empty">暂无数据</div>';
  }

  const headerHtml = columns.map(c => `<th>${escapeHtml(c)}</th>`).join('');
  const bodyHtml = rows.map(r =>
    `<tr>${columns.map(c => `<td>${escapeHtml(String(r[c] ?? ''))}</td>`).join('')}</tr>`
  ).join('');

  return `
    <div class="data-table-content">
      <table class="widget-table">
        <thead><tr>${headerHtml}</tr></thead>
        <tbody>${bodyHtml}</tbody>
      </table>
    </div>
  `;
}