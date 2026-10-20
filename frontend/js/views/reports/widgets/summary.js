/* 文字摘要 Widget */
import { escapeHtml } from '../../../core/dom.js';

export function renderTextSummary(item) {
  const content = item.data?.content || item.content || '';
  return `
    <div class="text-summary-content">
      ${escapeHtml(content).replace(/\n/g, '<br>')}
    </div>
  `;
}