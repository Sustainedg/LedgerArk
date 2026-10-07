/* ============================================================
 * 动作分片 · 账户与分类树。
 *
 * 「收入 / 支出」是**分类**不是账户，故在账户弹窗里不出现，全部收口到
 * 设置页的树形管理；父节点在打开的表单里已锁死性质，避免把一个支出
 * 子分类误改成资产。
 * ============================================================ */
import { API } from '../core/api.js';
import { $ } from '../core/dom.js';
import { toast } from '../core/notify.js';
import { navTo } from '../core/router.js';
import { reload } from '../core/session.js';
import { DB, TX_FILTER, accById } from '../core/store.js';
import { openAccountForm } from '../forms/account.js';
import { openTxForm } from '../forms/tx-form.js';
import { openAccountDetail } from '../views/account.js';
import { rootIdOfNature } from './ctx.js';

export function buildAccountActions({ act, id, guard }) {
  return {
    'new-account': async () => openAccountForm(null, { restrictTo: ['asset', 'liability', 'equity'] }),
    'edit-account': async () => openAccountForm(id),
    /* ---------- 设置·分类与标签：收入 / 支出 树形管理 ---------- */
    'add-cat': async () => {
      const nature = act.dataset.nature;            // 'income' | 'expense'
      openAccountForm(null, { nature, parentId: rootIdOfNature(DB, nature), restrictTo: [nature] });
    },
    'add-cat-child': async () => {
      const node = accById(id);                     // 当前节点 = 父
      if (!node) return;
      openAccountForm(null, { nature: node.nature, parentId: id, restrictTo: [node.nature] });
    },
    'edit-cat': async () => {
      const node = accById(id);
      if (!node) return;
      openAccountForm(id, { restrictTo: [node.nature] });
    },
    'del-cat': async () => {
      const node = accById(id);
      if (!node) return;
      if (!confirm(`确定删除分类「${node.name}」？\n若它下面还有子分类，需先处理子分类（后端会拒绝删除带子项的科目）。`)) return;
      return guard(async () => { await API.deleteAccount(id); await reload(); toast('已删除', 'success'); });
    },
    'del-account': async () => {
      if (!confirm('确定删除该账户？关联交易将一并被解除关联。')) return;
      return guard(async () => { await API.deleteAccount(id); await reload(); toast('已删除', 'success'); });
    },
    'archive-account': async () => {
      return guard(async () => {
        const r = await API.archiveAccount(id);
        await reload();
        toast(r.archived ? '已归档' : '已取消归档', 'success');
      });
    },
    'acc-detail': async () => openAccountDetail(id),
    /* 账户详情页「资产构成」按类型折叠：组头行可点，切换该类明细行的显隐。
       纯本地 UI 交互 —— 不调接口、不重渲染，只翻 DOM（明细行都带 data-asset-item
       标了所属分组，组头行 data-id 即分组下标）。 */
    'toggle-asset-group': async () => {
      const gi = act.dataset.id;
      const items = document.querySelectorAll(`[data-asset-item="${gi}"]`);
      if (!items.length) return;
      const chev = act.querySelector('.chev');
      const willFold = items[0].style.display !== 'none';
      items.forEach(r => { r.style.display = willFold ? 'none' : ''; });
      if (chev) chev.textContent = willFold ? '▸' : '▾';
    },
    /* 账户详情页 → 流水页（按该**科目**筛选）。账户页只给叶子，钱包母账户自己不装钱，
       拿它的 id 去筛永远是 0 笔 —— 所以详情页里每个币种那一行各带自己的科目 id。 */
    'acc-tx': async () => {
      TX_FILTER.accountId = id;
      TX_FILTER.page = 0;
      await navTo('tx');   // 连同筛选条件一起落到 #/tx?accountId=xxx，可直接分享
      return;
    },
    'quick-tx': async () => openTxForm(null, { accountId: id }),
    'manage-groups': async () => {
      await navTo('settings', { tab: 'taxonomy' });
      toast('在「设置」中管理账户分组', 'info');
      return;
    },
    'manage-currencies': async () => {
      await navTo('settings', { tab: 'currency' });
      setTimeout(() => $('#cur-table')?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 60);
      return;
    },
  };
}