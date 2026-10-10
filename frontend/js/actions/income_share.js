/* ============================================================
 * 动作分片：收入分摊（8 个动作）。
 *
 * 全站只有一个 click 委托（见 actions.js），这里是本模块的那一张表。
 * 有一件事在这里说清楚：**弹窗里的「执行」也走这张表**，
 * 而不是在 openShareDetail 里挂监听 —— 那样每开一次弹窗就多一个处理器，
 * 点几次之后一次点击会触发好几遍。
 * ============================================================ */
import { API } from '../core/api.js';
import { num } from '../core/dom.js';
import { toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { INCOMESHARES } from '../core/store.js';
import { openShareDetail } from '../views/income_share/detail.js';
import { openShareForm, openShareTerminateForm } from '../forms/income-share.js';

/** 从快照里找计划，找不到就说明页面数据已过期（刷新一下就好）。 */
const findPlan = id => ((INCOMESHARES && INCOMESHARES.plans) || []).find(p => p.id === id);

/**
 * @param {object} ctx 全站动作上下文（见 actions.js）：`id` = ``data-id``、
 *        `act` = **被点击的那个元素**、`guard` = 错误包装。
 *        期号要从 ``act.dataset.period`` 读—— 全站只有一个 click 委托，
 *        handler 不会被传入任何参数（见 actions.js 末尾那句 ``handler()``），
 *        想拿元素只能从 ctx 里取。
 */
export function buildIncomeShareActions({ id, act, guard }) {
  /** 执行某一期并重开明细弹窗。
   *
   * ⚠️ 统一「重新拉数 → 重开弹窗」而不是就地改 DOM：本模块的期数状态要看
   * 流水、凭证编号要按顺序现算，都是后端算出来的。前端补一手就多一份口径。
   *
   * @param {string|undefined} period 省略 = 执行「最早那个未执行的期」
   *        （提前结账时用户要的就是这一期，而不是「今天对应的那一期」）
   */
  const execute = async (period, reopen) => {
    return guard(async () => {
      await API.executeIncomeShare(id, period ? Number(period) : undefined);
      toast('已生成摊销凭证', 'success');
      await reload();
      if (reopen) await openShareDetail(id);
    });
  };

  return {
    'new-share': async () => openShareForm(),
    'edit-share': async () => openShareForm(id),

    'share-detail': async () => openShareDetail(id),

    /* 列表页的「立即执行下一期」：不重开弹窗，刷新列表即可 */
    'share-execute': async () => execute(undefined, false),

    /* 弹窗里的「立即执行下一期」：执行完停在原地重开，用户能接着补 */
    'share-execute-reopen': async () => execute(undefined, true),

    /* 期数表里某一行的「执行」：补任意一期，不只是下一期 */
    'share-execute-period': async () => execute(act.dataset.period, true),

    'share-terminate': async () => openShareTerminateForm(id),

    'del-share': async () => guard(async () => {
      const plan = findPlan(id);
      const name = plan ? plan.name : '该计划';
      const remain = plan ? num(plan.liabilityBalance) : 0;
      /* 有剩余负债时后端会拒绝删除，所以先在界面说清楚原因——
         否则用户点了只看到一句「请先提前终止」，不知道下一步该做什么。 */
      const extra = remain > 0
        ? `\n\n该计划还有 ${remain} 元未摊销的合同负债。直接删除会让这笔负债失去来源，`
          + '需要先「提前终止」并决定是否退款。'
        : '';
      if (!confirm(`确定删除分摊计划「${name}」？${extra}\n\n已记账的收款 / 摊销凭证会全部保留。`)) return;
      await API.deleteIncomeShare(id);
      await reload();
      toast('已删除计划（已记账凭证保留）', 'success');
    }),
  };
}
