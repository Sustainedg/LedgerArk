/* ============================================================
 * 动作分片 · 分期 / 折旧 / 定期交易。
 *
 * 三个模块形状几乎一样（列表 + 新增/编辑/删除 + 各自的「本期动作」），
 * 放一起便于对照；放三个文件也没错，只是重复的样板会变三份。
 * ============================================================ */
import { API } from '../core/api.js';
import { num } from '../core/dom.js';
import { toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { openDeprForm } from '../forms/depreciation.js';
import { openInstCalibrateForm, openInstPeriodForm } from '../forms/inst-calibrate.js';
import { openInstForm } from '../forms/installment.js';
import { openInstPayForm, openInstSettleForm } from '../forms/inst-pay.js';
import { openRecForm } from '../forms/recurring.js';
import { openInstDetail } from '../views/installments.js';
import { openDeprDetail } from '../views/depreciations.js';
import { openRecDetail } from '../views/recurring.js';

export function buildPlanActions({ act, id, guard }) {
  return {
    /* ---------- 分期 ---------- */
    'new-inst': async () => openInstForm(),
    'edit-inst': async () => openInstForm(id),
    'del-inst': async () => {
      if (!confirm('确定删除该分期付款计划？已记的流水不会被自动删除。')) return;
      return guard(async () => { await API.deleteInstallment(id); await reload(); toast('已删除', 'success'); });
    },
    /* 记一期 / 提前结清都走「实际金额」弹窗：银行的报价口径（计息基准、
       月供取整方式）各家不同，与其让用户对不上账，不如让他按账单填 ——
       填进去的就是事实，后续期由后端按实际剩余本金自动重算。 */
    'inst-pay': async () => openInstPayForm(id, num(act.dataset.period)),
    /* 单期金额：**未记账期**写覆盖值、**已记账期**改流水 —— 同一个入口，
       由后端按「该期有没有流水」分流（前端不猜，猜错就会写错地方）。
       没有它，用户就只能删掉流水重记，而删流水不会自动回退已还期数。 */
    'inst-period': async () => openInstPeriodForm(id, num(act.dataset.period)),
    'inst-calibrate': async () => openInstCalibrateForm(id),
    'inst-settle': async () => openInstSettleForm(id),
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
        openDeprDetail(id);
      });
    },
    'depr-toggle': async () => {
      return guard(async () => { await API.toggleDepreciation(id); await reload(); toast('已更新', 'success'); openDeprDetail(id); });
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
        openRecDetail(id);
      });
    },
    'rec-skip': async () => {
      if (!confirm('确定跳过本期？下次执行日期将顺延。')) return;
      return guard(async () => { await API.skipRecurring(id); await reload(); toast('已跳过本期', 'success'); openRecDetail(id); });
    },
    'rec-toggle': async () => {
      return guard(async () => { await API.toggleRecurring(id); await reload(); toast('已更新', 'success'); openRecDetail(id); });
    },
  };
}