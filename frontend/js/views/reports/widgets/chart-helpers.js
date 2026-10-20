/* ============================================================
 * 图表 Widget 共用工具 —— bar / trend / donut 三型提取的公共逻辑。
 * ------------------------------------------------------------
 * 原先 bar_chart.js 与 trend_chart.js 各自手写一份 formatValue、
 * 值标签插件、渲染桩与 scales 配置；本模块收拢为单一来源。
 * ============================================================ */

/** 数值 → 标签文本。``fmt`` 取 ``integer`` / ``decimal`` / ``currency``。 */
export function formatValue(v, fmt) {
  if (v == null) return '';
  if (fmt === 'decimal') return Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (fmt === 'currency') return '¥' + Number(v).toLocaleString();
  return Math.round(Number(v)).toLocaleString();
}

/** 检查 widget data 是否非空数组。 */
export function hasChartData(item) {
  const data = item.data || [];
  return Array.isArray(data) && data.length > 0;
}

/** 图表容器的 HTML 桩（``<canvas>``）。三型共用。 */
export function chartContainerHTML(item) {
  return `<div class="chart-container"><canvas id="chart-${item.id || ''}"></canvas></div>`;
}

/** 空数据占位。 */
export const EMPTY_CHART_HTML = '<div class="empty">暂无数据</div>';

/** 从容器里取 canvas，附带 Chart.js 可用性检查。
 *  返回 ``null`` 表示无法初始化（调用方直接 return null）。 */
export function resolveCanvas(container, item) {
  if (!hasChartData(item)) return null;
  const canvas = container.querySelector(`#chart-${item.id || ''}`);
  if (!canvas || typeof Chart === 'undefined') return null;
  return canvas;
}

/** 创建值标签插件（在柱 / 点上方绘制数值文本）。
 *  ``id`` 是 Chart.js 插件唯一标识；``yOffset`` 是文本距柱顶 / 点的像素偏移。 */
export function makeValueLabelPlugin(id, yOffset = 4) {
  return {
    id,
    afterDatasetsDraw(chart) {
      const opts = chart.options.plugins?.[id];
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
        meta.data.forEach((el, idx) => {
          const val = dsData[idx] ?? 0;
          const text = formatValue(val, fmt);
          const textWidth = ctx.measureText(text).width;
          let xPos = el.x;
          if (xPos - textWidth / 2 < left) xPos = left + textWidth / 2;
          if (xPos + textWidth / 2 > right) xPos = right - textWidth / 2;
          const yPos = Math.max(el.y - yOffset, 10);
          ctx.fillText(text, xPos, yPos);
        });
      }
      ctx.restore();
    },
  };
}

const _registeredPlugins = new Set();
/** 注册 Chart.js 插件（幂等，按 id 去重）。 */
export function ensurePluginRegistered(plugin) {
  if (_registeredPlugins.has(plugin.id) || typeof Chart === 'undefined') return;
  Chart.register(plugin);
  _registeredPlugins.add(plugin.id);
}

/** 柱 / 折线共用的 x/y scales 配置（万级缩写 + 统一字号 / 网格）。 */
export function defaultScales() {
  return {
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
  };
}
