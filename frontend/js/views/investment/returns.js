/* ============================================================
 * 投资 · 收益率统计
 *
 * 口径说明（也是这一页最容易被人误解的地方）：
 *   累计收益  = 期末资产 + 累计撤出 − 累计投入
 *   收益率    = 累计收益 / 累计投入       （没投入过 ⇒ 无定义，显示「—」而不是 0）
 *
 * 「投入 / 撤出」只看**跨过范围边界**的钱：范围外转入 = 投入，转出去 = 撤出。
 * 范围**内部**的买入、账户互转都不算 —— 否则同一笔钱会被计成两次投入，
 * 分母凭空翻倍、收益率腰斩，而且不报任何错。
 *
 * 最下面那张恒等式对账是**故意露出来的**：它把收益按两种算法各算一遍
 * （现金流法 vs 损益分解法），差额 `gap` 超过 1 分钱就说明某一笔流水的分类错了。
 * 藏起来的话，用户只会觉得「收益率不太对」，永远查不到根因。
 * ============================================================ */
import { escapeHtml, num } from '../../core/dom.js';
import { fmtBase, fmtBaseSigned } from '../../core/format.js';
import { INVESTMENT } from '../../core/store.js';

export function renderInvestReturns(body) {
  const r = (INVESTMENT && INVESTMENT.returns) || {};
  const rec = r.reconcile || {};
  const rate = r.returnRate;
  const balanced = rec.balanced === true;

  body.innerHTML = `
    <div class="grid grid-4" style="margin-bottom:14px">
      <div class="kpi"><div class="label">累计投入</div><div class="v">${fmtBase(num(r.contributed))}</div><div class="sub">跨过范围边界转入</div></div>
      <div class="kpi"><div class="label">累计撤出</div><div class="v">${fmtBase(num(r.withdrawn))}</div><div class="sub">转出到范围外</div></div>
      <div class="kpi"><div class="label">期末资产</div><div class="v">${fmtBase(num(r.vEnd))}</div><div class="sub">现金 + 持仓市值</div></div>
      <div class="kpi ${num(r.profit) >= 0 ? 'inc' : 'exp'}">
        <div class="label">累计收益</div>
        <div class="v">${fmtBaseSigned(num(r.profit))}</div>
        <div class="sub">${rate === null || rate === undefined
          ? '尚未投入 · 收益率无定义'
          : `收益率 ${(num(rate) * 100).toFixed(2)}%`}</div>
      </div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div style="font-weight:700;margin-bottom:8px">收益率怎么算出来的</div>
      <div class="muted small">
        收益 = 期末资产 + 累计撤出 − 累计投入 = ${fmtBase(num(r.vEnd))} + ${fmtBase(num(r.withdrawn))} − ${fmtBase(num(r.contributed))}
        = <b>${fmtBaseSigned(num(r.profit))}</b>
        ${rate === null || rate === undefined
          ? '<br>累计投入为 0 时「收益率」没有定义 —— 这里显示「—」而不是 0%，因为 0% 会被读成「不赚不赔」。'
          : `<br>收益率 = 累计收益 ÷ 累计投入 = ${fmtBaseSigned(num(r.profit))} ÷ ${fmtBase(num(r.contributed))} = <b>${(num(rate) * 100).toFixed(2)}%</b>`}
      </div>
      <div class="muted small" style="margin-top:8px">
        ⚠️ 这是<b>累计口径</b>（也叫总成本收益率），不是年化 / 内部收益率（IRR）：
        它不区分「三年前投的」和「上周投的」。要算时间加权收益得看 XIRR，本版本还没有。
      </div>
    </div>

    <div class="card">
      <div class="between" style="margin-bottom:8px">
        <div style="font-weight:700">恒等式对账</div>
        <span class="badge ${balanced ? '' : 'exp'}">${balanced ? '已平' : '有差异'}</span>
      </div>
      <div class="muted small" style="margin-bottom:8px">
        同一笔收益用两种算法各算一遍，差额应当小于 1 分钱：
      </div>
      <table class="tbl"><tbody>
        <tr><td>① 现金流法（期末 + 撤出 − 投入）</td><td class="right">${fmtBaseSigned(num(rec.left))}</td></tr>
        <tr><td>② 损益分解（已实现 + 未实现 + 收益 − 费用 − 汇兑）</td><td class="right">${fmtBaseSigned(num(rec.right))}</td></tr>
        <tr><td><b>差额 ① − ②</b></td><td class="right"><b>${fmtBaseSigned(num(rec.gap))}</b></td></tr>
      </tbody></table>
      ${balanced
        ? `<div class="muted small" style="margin-top:8px">
            两法一致。多币种现金的<b>未实现</b>汇兑变动会让这个差额稳定地不为 0（那是真实信息，
            不是算错），差值本身也一并显示在这里，不藏。
          </div>`
        : `<div class="notice warn" style="margin-top:8px">
            差额超过 ${escapeHtml(String(rec.gap))} —— 通常意味着有某笔流水被分错了类
            （比如范围内的买入被当成投入）。请检查最近与投资账户相关的流水。
          </div>`}
    </div>
  `;
}
