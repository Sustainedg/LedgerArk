/* ============================================================
 * 动作分片 · 投资分组勾选。
 *
 * 三个按钮是**三种语义**，不能合并 ——
 * 「清空」= 明确不纳入任何账户（`[]`），「回到未配置」= 从没设置过（`null`，
 * 投资页因此走引导态）。合成一个按钮的话，用户永远说不清自己想要哪个。
 * ============================================================ */
import {
  actInvestClearGroups,
  actInvestSaveGroups,
  actInvestUnsetGroups,
} from '../views/investment/settings.js';

export function buildInvestmentActions() {
  return {
    'invest-save-groups': actInvestSaveGroups,
    'invest-clear-groups': actInvestClearGroups,
    'invest-unset-groups': actInvestUnsetGroups,
  };
}