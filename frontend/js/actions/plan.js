/* ============================================================
 * 动作分片 · 分期 / 折旧 / 定期交易。
 *
 * 三个模块形状几乎一样（列表 + 新增/编辑/删除 + 各自的「本期动作」），
 * 放一起便于对照；放三个文件也没错，只是重复的样板会变三份。
 * ============================================================ */
import { API } from '../core/api.js';
import { num } from '../core/dom.js';
import { fmtMoney } from '../core/format.js';
import { toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { INSTS } from '../core/store.js';
import { openDeprForm } from '../forms/depreciation.js';
import { openInstForm } from '../forms/installment.js';
import { openRecForm } from '../forms/recurring.js';
import { openInstDetail } from '../views/installments.js';

export function buildPlanActions({ act, id, guard }) {
  return {
    /* ---------- 分期 ---------- */
    'new-inst': async () => openInstForm(),
    'edit-inst': async () => openInstForm(id),
    'del-inst': async () => {
      if (!confirm('确定删除该分期付款计划？已记的流水不会被自动删除。')) return;
      return guard(async () => { await API.deleteInstallment(id); await reload(); toast('已删除', 'success'); });
    },
    'inst-pay': async () => {
      const period = num(act.dataset.period);
      return guard(async () => {
        await API.payInstallment(id, period);
        await reload();
        toast(`第 ${period} 期已记账`, 'success');
        openInstDetail(id);
      });
    },
    'inst-settle': async () => {
      const inst = (INSTS || []).find(x => x.id === id);
      const msg = inst && inst.summary
        ? `确认提前结清？剩余 ${inst.periods - inst.paidPeriods} 期共 ${fmtMoney(inst.summary.remainSum, inst.currency)}。`
        : '确认提前结清该分期？';
      if (!confirm(msg)) return;
      return guard(async () => { await API.settleInstallment(id); await reload(); toast('已结清', 'success'); openInstDetail(id); });
    },
    'inst-toggle': async () => {
      return guard(async () => { await API.toggleInstallment(id); await reload(); toast('已更新', 'success'); openInstDetail(id); });
    },

    /* ---------- 折旧 ---------- */
    'new-depr': async () => openDeprForm(),
    'edit-depr': async () => openDeprForm(id),
    'del-depr': async () => {
      if (!confirm('确定删除该折旧摊销计划？已计提的流水不会被自动删除。')) return;
      return guard(async () => { await API.deleteDepreciation(id); await reload(); toast('已删除', 'success'); });
    },
    'depr-accrue': async () => {
      const period = num(act.dataset.period);
      return guard(async () => {
        await API.accrueDepreciation(id, period);
        await reload();
        toast(`第 ${period} 期已计提`, 'success');
      });
    },
    'depr-toggle': async () => {
      return guard(async () => { await API.toggleDepreciation(id); await reload(); toast('已更新', 'success'); });
    },

    /* ---------- 定期交易 ---------- */
    'new-rec': async () => openRecForm(),
    'edit-rec': async () => openRecForm(id),
    'del-rec': async () => {
      if (!confirm('确定删除该定期交易计划？已记的流水不会被自动删除。')) return;
      return guard(async () => { await API.deleteRecurring(id); await reload(); toast('已删除', 'success'); });
    },
    'rec-execute': async () => {
      return guard(async () => {
        await API.executeRecurring(id);
        await reload();
        toast('已执行一期', 'success');
      });
    },
    'rec-skip': async () => {
      if (!confirm('确定跳过本期？下次执行日期将顺延。')) return;
      return guard(async () => { await API.skipRecurring(id); await reload(); toast('已跳过本期', 'success'); });
    },
    'rec-toggle': async () => {
      return guard(async () => { await API.toggleRecurring(id); await reload(); toast('已更新', 'success'); });
    },
  };
}