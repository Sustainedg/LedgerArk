/* 日历热力图 Widget —— 两种日历视图模式
 *
 * 模式一 ``heatmap``（默认）：GitHub 式热力图，每天一个小色块，
 *   颜色深浅 = 当日支出强度（相对 maxExpense 的 5 档），悬停显示明细。
 *
 * 模式二 ``calendar``：完整月历视图，按月分块，每格内直接显示
 *   收入（绿色）和支出（红色）金额，信息密度更高。
 *
 * 纯 HTML/CSS 渲染（不用 Chart.js）。
 * 数据由后端 ``daily_income_expense`` 数据源提供：
 *   { days: [{date, income, expense, net}], maxExpense }
 */
import { escapeHtml } from '../../../core/dom.js';

const WEEKDAY_LABELS = ['一', '二', '三', '四', '五', '六', '日'];
const WEEKDAY_LABELS_SHORT = ['一', '二', '三', '四', '五', '六', '日'];
const MONTH_LABELS = ['1月', '2月', '3月', '4月', '5月', '6月', '7月', '8月', '9月', '10月', '11月', '12月'];

/** 支出强度 → 5 档颜色 class（0 = 无支出，4 = 最深） */
function intensityLevel(expense, maxExpense) {
  if (!expense || !maxExpense) return 0;
  const ratio = expense / maxExpense;
  if (ratio < 0.2) return 1;
  if (ratio < 0.4) return 2;
  if (ratio < 0.7) return 3;
  return 4;
}

function formatMoney(v) {
  const n = Number(v) || 0;
  return n.toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: 2 });
}

/** 紧凑金额：万以上缩写 */
function formatMoneyCompact(v) {
  const n = Number(v) || 0;
  if (Math.abs(n) >= 10000) return (n / 10000).toFixed(1) + '万';
  return n.toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: 0 });
}

export function renderCalendarHeatmap(item) {
  const data = item.data || {};
  const days = data.days || [];
  if (!Array.isArray(days) || days.length === 0) {
    return '<div class="empty">暂无数据</div>';
  }

  const settings = item.settings || {};
  const displayMode = settings.displayMode || 'heatmap';

  if (displayMode === 'calendar') {
    return renderFullCalendar(days);
  }
  return renderHeatmap(days, data);
}

/* init：DOM 插入后测量容器，给热力图格子设置内联像素尺寸。
 * render 返回的 HTML 用 CSS class 定位，init 在这里按容器实际宽高算出
 * 格子 px 并写进 CSS 变量 --cal-cell-size，样式里用 var0) 取值。
 * 这样 resizestop → rerender → init 链路就能让格子随组件缩放。 */
export function initCalendarHeatmap(container, item) {
  if (!container) return null;
  const settings = item.settings || {};
  if ((settings.displayMode || 'heatmap') !== 'heatmap') return null;

  const content = container.querySelector('.calendar-heatmap-content');
  if (!content) return null;

  function applySize() {
    const rect = content.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return;

    /* 可用高度：减去图例行（约 18px）和 gap（8px） */
    const legendH = 18;
    const gap = 8;
    const availH = rect.height - legendH - gap;
    const availW = rect.width;

    /* 星期标签列宽约 3% 宽度，最小 18px */
    const weekdayColW = Math.max(18, availW * 0.04);
    const gridW = availW - weekdayColW - 6;  /* 减 margin */

    /* 月份标签行高约 14px */
    const monthRowH = 14;
    const gridH = availH - monthRowH - 4;

    /* 格子尺寸：受宽度和高度双重约束
     * 宽度方向：numWeeks 列，每列 1 个格子 + gap
     * 高度方向：7 行，每行 1 个格子 + gap */
    const numWeeks = content.querySelectorAll('.cal-col').length;
    if (numWeeks === 0) return;

    const gapPx = 2;
    const cellByW = (gridW - (numWeeks - 1) * gapPx) / numWeeks;
    const cellByH = (gridH - 6 * gapPx) / 7;
    const cellSize = Math.max(6, Math.min(cellByW, cellByH));

    content.style.setProperty('--cal-cell-size', cellSize + 'px');
    content.style.setProperty('--cal-gap', gapPx + 'px');
    content.style.setProperty('--cal-weekday-w', weekdayColW + 'px');
  }

  /* 立即执行一次，再延迟一次（Gridstack 动画期间尺寸还在变） */
  applySize();
  requestAnimationFrame(applySize);

  return { applySize };
}

/* ============================================================
 * 模式一：热力图（GitHub 式）
 * ============================================================ */
function renderHeatmap(days, data) {
  const maxExpense = Number(data.maxExpense) || 0;

  const dayMap = new Map();
  for (const d of days) {
    dayMap.set(d.date, d);
  }

  const sortedDates = days.map(d => d.date).sort();
  const startDate = new Date(sortedDates[0] + 'T00:00:00');
  const endDate = new Date(sortedDates[sortedDates.length - 1] + 'T00:00:00');

  const startDow = (startDate.getDay() + 6) % 7;
  const gridStart = new Date(startDate);
  gridStart.setDate(gridStart.getDate() - startDow);

  const endDow = (endDate.getDay() + 6) % 7;
  const gridEnd = new Date(endDate);
  gridEnd.setDate(gridEnd.getDate() + (6 - endDow));

  const weeks = [];
  let cur = new Date(gridStart);
  while (cur <= gridEnd) {
    const week = [];
    for (let i = 0; i < 7; i++) {
      const dateStr = cur.toISOString().slice(0, 10);
      const dayData = dayMap.get(dateStr);
      const inRange = cur >= startDate && cur <= endDate;
      week.push({
        date: dateStr,
        data: dayData,
        inRange,
        level: dayData ? intensityLevel(dayData.expense, maxExpense) : 0,
      });
      cur.setDate(cur.getDate() + 1);
    }
    weeks.push(week);
  }

  const monthLabels = [];
  let lastMonth = -1;
  for (const week of weeks) {
    const month = new Date(week[0].date + 'T00:00:00').getMonth();
    monthLabels.push(month === lastMonth ? '' : MONTH_LABELS[month]);
    lastMonth = month;
  }

  const cellsHtml = weeks.map(week => {
    const colHtml = week.map(cell => {
      if (!cell.inRange) {
        return '<div class="cal-cell cal-cell-empty"></div>';
      }
      const level = cell.level;
      const d = cell.data;
      const tooltip = d
        ? `${cell.date}｜收入 ${formatMoney(d.income)}｜支出 ${formatMoney(d.expense)}｜净 ${formatMoney(d.net)}`
        : `${cell.date}｜无流水`;
      return `<div class="cal-cell cal-cell-l${level}" data-tooltip="${escapeHtml(tooltip)}"></div>`;
    }).join('');
    return `<div class="cal-col">${colHtml}</div>`;
  }).join('');

  const weekdayHtml = WEEKDAY_LABELS.map((label, i) => {
    return `<div class="cal-weekday">${i % 2 === 1 ? label : ''}</div>`;
  }).join('');

  const monthLabelHtml = monthLabels.map(m =>
    `<div class="cal-month-label">${escapeHtml(m)}</div>`
  ).join('');

  const legendHtml = [0, 1, 2, 3, 4].map(l =>
    `<div class="cal-legend-cell cal-cell-l${l}"></div>`
  ).join('');

  return `
    <div class="calendar-heatmap-content">
      <div class="cal-scroll">
        <div class="cal-month-row">${monthLabelHtml}</div>
        <div class="cal-grid">
          <div class="cal-weekdays">${weekdayHtml}</div>
          <div class="cal-cells">${cellsHtml}</div>
        </div>
      </div>
      <div class="cal-legend">
        <span class="cal-legend-text">少</span>
        ${legendHtml}
        <span class="cal-legend-text">多</span>
      </div>
    </div>
  `;
}

/* ============================================================
 * 模式二：当月日历（每格显示收入 / 支出金额）
 * ============================================================
 * 只显示当前月份，一个 7 列网格：
 *   ┌── 2026年10月 ──┐
 *   │ 一 二 三 四 五 六 日
 *   │        1  2  3  4  5
 *   │  6  7  8  9 10 11 12
 *   │ ...每格内：日期 + 收入(绿) + 支出(红)
 */
function renderFullCalendar(days) {
  const dayMap = new Map();
  for (const d of days) {
    dayMap.set(d.date, d);
  }

  /* 取最后一天所在月份（= 当前月份，因为数据按时间范围拉取，最新日期就是「今天」） */
  const sortedDates = days.map(d => d.date).sort();
  const lastDate = new Date(sortedDates[sortedDates.length - 1] + 'T00:00:00');
  const year = lastDate.getFullYear();
  const month = lastDate.getMonth() + 1;  /* +1 */
  const ym = `${year}-${String(month).padStart(2, '0')}`;

  /* 该月第一天和最后一天 */
  const firstDay = new Date(year, month - 1, 1);
  const lastDay = new Date(year, month, 0);  /* day 0 = 上月最后一天 = 本月最后一天 */

  /* 对齐到周一起始 */
  const startDow = (firstDay.getDay() + 6) % 7;
  const totalDays = lastDay.getDate();
  const totalCells = Math.ceil((startDow + totalDays) / 7) * 7;

  const cells = [];
  for (let i = 0; i < totalCells; i++) {
    const dayNum = i - startDow + 1;
    if (dayNum < 1 || dayNum > totalDays) {
      cells.push(null);
    } else {
      const dateStr = `${ym}-${String(dayNum).padStart(2, '0')}`;
      cells.push({
        day: dayNum,
        date: dateStr,
        data: dayMap.get(dateStr),
      });
    }
  }

  /* 分成周 */
  const weeks = [];
  for (let i = 0; i < cells.length; i += 7) {
    weeks.push(cells.slice(i, i + 7));
  }

  const weekdayHeaderHtml = WEEKDAY_LABELS_SHORT.map(w =>
    `<div class="fcal-dow">${w}</div>`
  ).join('');

  const weeksHtml = weeks.map(week => {
    const rowHtml = week.map(cell => {
      if (!cell) {
        return '<div class="fcal-cell fcal-cell-blank"></div>';
      }
      const d = cell.data;
      if (!d || (Number(d.income) === 0 && Number(d.expense) === 0)) {
        return `<div class="fcal-cell"><div class="fcal-day">${cell.day}</div></div>`;
      }
      const incomeHtml = Number(d.income) > 0
        ? `<div class="fcal-income">+${formatMoneyCompact(d.income)}</div>`
        : '';
      const expenseHtml = Number(d.expense) > 0
        ? `<div class="fcal-expense">-${formatMoneyCompact(d.expense)}</div>`
        : '';
      const tooltip = `${cell.date}｜收入 ${formatMoney(d.income)}｜支出 ${formatMoney(d.expense)}｜净 ${formatMoney(d.net)}`;
      return `<div class="fcal-cell fcal-cell-active" data-tooltip="${escapeHtml(tooltip)}">
        <div class="fcal-day">${cell.day}</div>
        ${incomeHtml}
        ${expenseHtml}
      </div>`;
    }).join('');
    return `<div class="fcal-week">${rowHtml}</div>`;
  }).join('');

  const monthTitle = `${year}年${MONTH_LABELS[month - 1]}`;

  return `
    <div class="calendar-full-content">
      <div class="fcal-month-block">
        <div class="fcal-month-title">${escapeHtml(monthTitle)}</div>
        <div class="fcal-dow-row">${weekdayHeaderHtml}</div>
        ${weeksHtml}
      </div>
    </div>
  `;
}