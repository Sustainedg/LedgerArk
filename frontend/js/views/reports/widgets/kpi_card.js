/* KPI 卡片 Widget
 *
 * 渲染结构刻意与总览页的 `.kpi` 卡片同构（用户 2026-10-13 的要求）：
 *   卡片标题（分析报表的 header，样式降级成 `.kpi .label`）→ 大号等宽数字 → 次要说明 + 趋势
 * 语义色的口径也照抄总览页：**只有收支有颜色**（`.kpi.inc` / `.kpi.exp`），
 * 净资产 / 账户数 / 储蓄率一律走主文本色 —— 全都染色反而看不出重点。
 */
import { escapeHtml, num } from '../../../core/dom.js';

/* 指标 → 图标 path（与总览页 `.kpi .label svg` 同一套 14px 线性图标画法）。
 * 由 `grid.js` 取用后插在标题**前面**（在 `.widget-title` 之外 —— 编辑模式下标题是
 * contenteditable，图标放进去会被改写文本时抹掉）。 */
const METRIC_ICONS = {
  net_worth: '<path d="M12 2L2 7l10 5 10-5-10-5z"/><path d="M2 17l10 5 10-5M2 12l10 5 10-5"/>',
  month_income: '<path d="M12 19V5M5 12l7-7 7 7"/>',
  month_expense: '<path d="M12 5v14M19 12l-7 7-7-7"/>',
  account_count: '<path d="M21 18V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2z"/><path d="M3 10h18"/>',
  savings_rate: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  total_assets: '<path d="M12 3v18M6 8h11a3 3 0 0 1 0 6H8"/>',
  total_liabilities: '<path d="M4 7h16M4 12h16M4 17h10"/>',
};

export function metricIcon(metric) {
  const path = METRIC_ICONS[metric];
  return path
    ? `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">${path}</svg>`
    : '';
}

/* metric → 语义色；与总览页 `.kpi.inc` / `.kpi.exp` 一一对应 */
const METRIC_TONES = { month_income: 'inc', month_expense: 'exp' };

/* 组件协议里 `color` 是可选字段（`WIDGET_TYPES.kpi_card.optional`），但 prompt 从没
 * 告诉过 LLM 合法取值 ⇒ 只认这一小撮词，其它一律忽略（别让一个 `#ff0000` 透到样式上）。 */
const TONE_TOKENS = new Set(['inc', 'exp', 'warn', 'info', 'liab', 'gain', 'loss', 'grad']);

function pickTone(item) {
  if (TONE_TOKENS.has(item.color)) return item.color;
  return METRIC_TONES[item.metric] || '';
}

function formatValue(v, fmt) {
  if (v == null || v === '—') return v;
  const n = Number(v);
  if (isNaN(n)) return v;
  if (fmt === 'percent') return n.toFixed(1) + '%';
  if (fmt === 'decimal') return n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (fmt === 'currency') return '¥' + Math.round(n).toLocaleString();
  return Math.round(n).toLocaleString();
}

export function renderKpiCard(item) {
  const data = item.data || {};
  const settings = item.settings || {};
  const valueFormat = settings.valueFormat ?? 'integer';
  const showTrend = settings.showTrend ?? true;
  const unit = settings.unit ?? '';

  const value = data.value ?? '—';
  /* 说明行：用户手写的 item.subtitle 优先（编辑模式下可改，2026-10-25），
   * 后端 data.subtitle 只在取数失败时才有值（“数据加载失败”）—— 只做兜底展示。
   * span 一律渲染（空也渲染）：编辑模式要靠它当输入框挂点，
   * 视图模式下空行由 CSS（.is-empty）隐藏。 */
  const subtitle = item.subtitle || data.subtitle || '';
  const trend = showTrend ? (data.trend ?? item.trend) : undefined;
  const tone = pickTone(item);

  const displayValue = typeof value === 'number' ? formatValue(value, valueFormat) : value;

  const trendHtml = trend !== undefined && trend !== null
    ? `<span class="kpi-trend ${trend >= 0 ? 'up' : 'down'}">${trend >= 0 ? '↑' : '↓'} ${Math.abs(num(trend))}%</span>`
    : '';

  return `
    <div class="kpi-card-content${tone ? ` tone-${tone}` : ''}">
      <div class="kpi-value">${displayValue}${unit ? `<span class="kpi-unit">${unit}</span>` : ''}</div>
      <div class="kpi-foot">
        <span class="kpi-subtitle${subtitle ? '' : ' is-empty'}" data-wid="${item.id || ''}">${escapeHtml(subtitle)}</span>
        ${trendHtml}
      </div>
    </div>
  `;
}
