/* ============================================================
 * 动作分片 · 基础目录（分组 / 标签 / 交易对象 / 币种 / 标的类型）。
 *
 * 这几样都是「用户可增删改的目录」，改完要refreshMeta()，
 * 否则别处的下拉与徽标还停留在旧目录。
 * ============================================================ */
import { API } from '../core/api.js';
import { toast } from '../core/notify.js';
import { refreshMeta, reload } from '../core/session.js';
import { openGroupForm, openPartyForm, openTagForm } from '../forms/taxonomy.js';
import { openInstrumentForm, openInstrumentKindForm } from '../forms/instrument.js';

export function buildTaxonomyActions({ act, id, guard }) {
  return {
    'add-group': async () => openGroupForm(),
    'edit-group': async () => openGroupForm(id),
    'del-group': async () => {
      if (!confirm('确定删除该分组？组内账户将变为未分组。')) return;
      return guard(async () => { await API.deleteGroup(id); await reload(); toast('已删除', 'success'); });
    },
    'add-tag': async () => openTagForm(),
    'edit-tag': async () => openTagForm(id),
    'del-tag': async () => {
      if (!confirm('确定删除该标签？')) return;
      return guard(async () => { await API.deleteTag(id); await reload(); toast('已删除', 'success'); });
    },
    'add-party': async () => openPartyForm(),
    'edit-party': async () => openPartyForm(id),
    'del-party': async () => {
      if (!confirm('确定删除该交易对象？')) return;
      return guard(async () => { await API.deleteParty(id); await reload(); toast('已删除', 'success'); });
    },
    'add-instrument': async () => openInstrumentForm(),
    'del-cur': async () => {
      const code = act.dataset.code;
      if (!confirm(`删除币种 ${code}？`)) return;
      return guard(async () => { await API.deleteCurrency(code); await reload(); toast('已删除', 'success'); });
    },
    /* 标的类型是**用户可增删改**的目录：改完必须 refreshMeta()，
       否则记一笔表单的类型下拉与流水徽标的中文名还停留在旧目录。 */
    'add-kind': async () => openInstrumentKindForm(),
    'edit-kind': async () => openInstrumentKindForm(act.dataset.code),
    'del-kind': async () => {
      const code = act.dataset.code;
      if (!confirm(`删除标的类型「${code}」？\n\n如果还有标的在用这个类型，后端会拒绝删除。`)) return;
      return guard(async () => {
        await API.deleteInstrumentKind(code);
        await refreshMeta();
        await reload();
        toast('已删除', 'success');
      });
    },
  };
}