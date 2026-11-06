// AI生成
/* ============================================================
 * 增量重算的**范围提示**（任务拆解 T14 / 架构 §9.2、§9.3）。
 * ------------------------------------------------------------
 * 纪律（不要为了「好看」打破它）：
 *   1. 范围与原因**只读**后端 `recompute` 信封 —— 前端**绝不自行推算**
 *      哪一段被重算（§9.3）。本文件里没有任何月份算术，只有字符串拼接。
 *   2. 原因码 → 中文的映射表必须与后端 `schemas.contracts.RecomputeReason`
 *      的闭集**逐项一一对应**（§4.5）。缺一项或写错一个字，
 *      `frontend/tests/e2e_test.py` 的静态断言就会红 —— 它是三处抄写点的机器守卫。
 *   3. 本模块**零依赖**：不 import 任何东西，纯函数好测（node 里直接跑）。
 * ============================================================ */

/* 局部重算的业务码 + 全量重算的原因码，共 12 项（与后端枚举同序）。 */
export const REASON_LABELS = {
  /* ---- 局部（local）---- */
  tx_changed: '流水变更',
  batch_changed: '批量流水变更',
  linkage_changed: '关联业务变更',
  closing_changed: '结账状态变更',
  /* ---- 全量（global）---- */
  base_currency_changed: '基准币种变更',
  cost_method_changed: '成本结转方法变更',
  opening_balance_changed: '期初余额变更',
  account_structure_changed: '科目结构变更',
  fx_rate_changed: '历史汇率改写',
  boundary_unresolvable: '无法界定影响范围',
  checkpoint_invalid: '边界快照失效',
  maintenance_forced: '人工全量重算',
};

/** 原因码 → 中文（未知码原样回显，绝不吞掉一个陌生码）。 */
export function reasonLabel(reason) {
  if (!reason) return '未知原因';
  return REASON_LABELS[reason] || String(reason);
}

/**
 * 把后端 `recompute` 信封渲染成一句人话。
 *
 * * `local`  → 「本次重算范围：2026-06 至 2026-11」
 * * `global` → 「本次为全账重算（原因：基准币种变更），将重算全部历史」
 * * 失败     → 「重算未完成（期间）：原因 —— 账务结果仍是操作前的完整状态」
 *
 * 失败态优先：校验失败时整笔事务已回滚，`kind` 只表示「原本打算算多大」，
 * 用户最需要知道的是「这次没算成、账没被动过」。
 */
export function formatRecompute(report) {
  if (!report || typeof report !== 'object') return '';
  const failed = report.failedAt;
  if (failed) {
    const period = failed.period || '未知期间';
    return `重算未完成（${period}）：${reasonLabel(failed.reason)} —— 账务结果仍是操作前的完整状态`;
  }
  if (report.kind === 'global') {
    return `本次为全账重算（原因：${reasonLabel(report.reason)}），将重算全部历史`;
  }
  return `本次重算范围：${report.fromPeriod} 至 ${report.toPeriod}`;
}

/** 是否是「值得打断用户」的全量重算（提示用 warn，局部用 info）。 */
export function isGlobalRecompute(report) {
  return Boolean(report && report.kind === 'global' && !report.failedAt);
}
