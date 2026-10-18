/* ============================================================
 * 展示层格式化：日期、金额、数量、价格。
 *
 * 金额一律按最小单位（×100）进出，这里只负责显示。
 * ============================================================ */
import { escapeHtml, num } from '../core/dom.js';
import { DB, curByCode } from '../core/store.js';

export const fmtDate = d => {
  const x = new Date(d);
  if (isNaN(x)) return d;
  return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}`;
};

export const fmtMD = d => {
  const x = new Date(d);
  if (isNaN(x)) return d;
  return `${x.getMonth() + 1}月${x.getDate()}日`;
};

/**
 * 月份标题：`2026-09` 或 `2026-09-13` → `2026 年 9 月`。
 * 目前用在资产详情页「关联流水」的按月折叠组标题上。
 *
 * ⚠️ **纯字符串切分，不走 `new Date()`**：折叠分组键就是日期的前 7 位，
 *    用 `new Date('2026-09')` 会按 UTC 解析，在东八区偏成 8 月 —— 月份标题会莫
 *    名其妙地少一个月。（`fmtDate` 传进来的是完整日期所以没事，这里两个形态都要接。）
 */
export const fmtYM = d => {
  const m = /^(\d{4})-(\d{2})/.exec(String(d || ''));
  return m ? `${m[1]} 年 ${Number(m[2])} 月` : String(d || '');
};
/** 日期+时间（回收站要显示「删除于 2026-09-14 12:30」）。 */

export const fmtDateTime = d => {
  if (!d) return '—';
  const x = new Date(d);
  if (isNaN(x)) return String(d);
  return `${fmtDate(x)} ${String(x.getHours()).padStart(2, '0')}:${String(x.getMinutes()).padStart(2, '0')}`;
};

export const todayStr = () => fmtDate(new Date());

/* 壁纸上传用的客户端图像压缩（纯图像处理，不含业务逻辑） */

export function fmtMoney(amt, code, showSign) {
  const c = curByCode(code);
  const sign = amt < 0 ? '-' : (showSign && amt > 0 ? '+' : '');
  const v = Math.abs(num(amt)).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${sign}${c.symbol}${v}`;
}

export const fmtBase = (amt, opts = {}) => fmtMoney(amt, DB.settings.baseCurrency, opts.sign);

/** **不带货币符号**的金额数字（账户详情页「数量」列用它）：``12,345.67``。
 *
 *  千分位与两位小数与 :func:`fmtMoney` 同一口径，只是不拼符号 —— 现金那一行的「数量」
 *  就是它的**原币金额**（货币是「价格为 1 的标的」），符号已经由同行的「本币价值」给出。
 *  负数保留减号：余额透支 / 负债科目要看得出来。
 */
export const fmtAmount = (amt, dp = 2) =>
  num(amt).toLocaleString('zh-CN', { minimumFractionDigits: dp, maximumFractionDigits: dp });

export function fmtSigned(amt, code) {
  const c = curByCode(code);
  const sign = amt > 0 ? '+' : (amt < 0 ? '-' : '');
  return `${sign}${c.symbol}${Math.abs(num(amt)).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}
/** 带正负号的本位币金额：+¥1,200.00 / -¥46.40 */

export const fmtBaseSigned = amt => fmtSigned(amt, DB.settings.baseCurrency);

/** 数量 / 单价这类可能带很多小数的数字：先按精度四舍五入，再去掉尾随的 0。
 *  精度与后端一致 —— 数量是 ``qty_minor``（×1e8）、单价是 ``_micro``（×1e6）。 */

export const trimNum = (v, dp) => {
  const f = Math.pow(10, dp);
  return String(Math.round(num(v) * f) / f);
};

export const fmtQty = q => trimNum(q, 8);

export const fmtPrice = v => trimNum(v, 6);

/** 小数 → 百分比字符串。``v=0.1234`` → ``"12.34%"``；``null`` / ``undefined`` → ``"—"``。
 *  ``digits`` 控制小数位（默认 2）。投资收益率视图共用，原先各文件手写一份
 *  且位数不一致（有的 toFixed(1)、有的 toFixed(2)）。 */
export const fmtRate = (v, digits = 2) =>
  (v === null || v === undefined) ? '—' : `${(num(v) * 100).toFixed(digits)}%`;

/**
 * 已实现汇兑损益的展示片段。后端一律「正 = 收益、负 = 损失」，前端只负责上色与措辞。
 * 金额为 0 或缺省时不输出任何内容（按中间价成交本来就没有损益）。
 */

export function fxPnlTag(value, prefix = '汇兑损益') {
  if (value === null || value === undefined || value === '') return '';
  const v = num(value);
  if (!v) return '';
  const kind = v > 0 ? 'gain' : 'loss';
  const label = v > 0 ? '汇兑收益' : '汇兑损失';
  return `<span class="fx-pnl ${kind}">${prefix ? escapeHtml(prefix) + ' ' : ''}${label} ${fmtBaseSigned(v)}</span>`;
}

export function fmtBytes(n) {
  let x = num(n);
  if (!(x > 0)) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  let i = 0;
  while (x >= 1024 && i < units.length - 1) { x /= 1024; i++; }
  return `${i === 0 ? x : x.toFixed(1)} ${units[i]}`;
}

/** 驱动项里那行「它连的是哪儿」。 */
