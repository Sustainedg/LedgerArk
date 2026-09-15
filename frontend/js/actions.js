/* ============================================================
 * 动作派发：`data-act` 的统一入口。
 *
 * 全站只有一个 click 委托，所有按钮都走 `data-act` + `data-id`。
 * ============================================================ */
import { API } from './core/api.js';
import { $, num } from './core/dom.js';
import { fmtMoney, todayStr } from './core/format.js';
import { handleError, toast } from './core/notify.js';
import { navTo, reroute } from './core/router.js';
import {
    DB,
    DBINFO,
    INSTS,
    RECON_BOARD,
    RECON_CTX,
    RECON_SEL,
    TRASH,
    TRASH_SEL,
    TXPAGE,
    TX_FILTER,
    TX_SEL,
    refreshMeta,
    reload,
  } from './core/store.js';
import { applyAccent, applyTheme } from './core/theme.js';
import { openAccountForm } from './forms/account.js';
import { openInstForm } from './forms/installment.js';
import { openInstrumentForm, openInstrumentKindForm } from './forms/instrument.js';
import { openGroupForm, openPartyForm, openTagForm } from './forms/taxonomy.js';
import { openTxForm } from './forms/tx-form.js';
import { render } from './registry.js';
import { syncSelUi } from './ui/selection.js';
import { openCompleteReconDialog, openFirstDiffBoard, openReconBoard } from './views/recon.js';
import { openClosingSheet } from './views/settings/closing.js';
import { dbLabel, openDbPurgeDialog, openDbSwitchDialog } from './views/settings/database.js';
import { txFilterBody } from './views/tx.js';

/* ============================================================
 * 十八、动作派发（全部改为调用后端接口）
 * ============================================================ */
document.addEventListener('click', async e => {
  // 导航项 / 标签页都是 <a href="#/...">：中键、⌘+点击一律交还浏览器（新标签页打开），
  // 左键才拦下来走前端路由（这样右键复制到的子链接与地址栏一致）。
  const plain = e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey;

  const nav = e.target.closest('[data-nav]');
  if (nav) {
    if (!plain) return;
    e.preventDefault();
    await navTo(nav.dataset.nav);
    return;
  }

  // 设置页的标签切换：改状态后整页重来一遍，由 render() 按标签决定要不要补取数
  const tab = e.target.closest('[data-set-tab]');
  if (tab) {
    if (!plain) return;
    e.preventDefault();
    await navTo('settings', { tab: tab.dataset.setTab });
    return;
  }

  const act = e.target.closest('[data-act]');
  if (!act) return;
  const a = act.dataset.act, id = act.dataset.id;

  const guard = async fn => { try { await fn(); } catch (err) { handleError(err); } };
  const wallpaperPatch = extra => ({
    id: 'none', custom: null,
    opacity: num(DB.settings.wallpaper.opacity),
    blur: num(DB.settings.wallpaper.blur),
    ...extra,
  });

  /* ---------- 账户 ---------- */
  if (a === 'new-account') return openAccountForm();
  if (a === 'edit-account') return openAccountForm(id);
  if (a === 'del-account') {
    if (!confirm('确定删除该账户？关联交易将一并被解除关联。')) return;
    return guard(async () => { await API.deleteAccount(id); await reload(); toast('已删除', 'success'); });
  }
  if (a === 'archive-account') {
    return guard(async () => {
      const r = await API.archiveAccount(id);
      await reload();
      toast(r.archived ? '已归档' : '已取消归档', 'success');
    });
  }
  if (a === 'acc-detail') {
    TX_FILTER.accountId = id;
    TX_FILTER.page = 0;
    await navTo('tx');   // 连同筛选条件一起落到 #/tx?accountId=xxx，可直接分享
    return;
  }
  if (a === 'quick-tx') return openTxForm(null, { accountId: id });
  // 跳设置页要指明标签：账户分组在「分类与标签」、汇率表在「币种与汇率」。
  // （以前只切到设置页不切标签，`#cur-table` 不在 DOM 里，滚动过去是静默无效的。）
  if (a === 'manage-groups') {
    await navTo('settings', { tab: 'taxonomy' });
    toast('在「设置」中管理账户分组', 'info');
    return;
  }
  if (a === 'manage-currencies') {
    await navTo('settings', { tab: 'currency' });
    setTimeout(() => $('#cur-table')?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 60);
    return;
  }

  /* ---------- 流水 ---------- */
  if (a === 'new-tx') return openTxForm();
  if (a === 'edit-tx') return openTxForm(id);
  if (a === 'del-tx') {
    if (!confirm('确定删除该交易？删除后可在「回收站」中恢复。')) return;
    return guard(async () => {
      await API.deleteTransaction(id);
      await reload();
      toast('已移入回收站', 'success');
    });
  }

  /* ---------- 流水：批量删除（软删除，进回收站） ---------- */
  if (a === 'tx-sel-clear') { TX_SEL.clear(); syncSelUi('tx'); return; }

  if (a === 'tx-batch-delete') {
    const n = TX_SEL.size;
    if (!n) return toast('请先勾选要删除的流水', 'info');
    if (!confirm(`即将删除选中的 ${n} 笔流水。\n\n它们不再计入余额与统计，可在「回收站」中恢复。\n确定继续？`)) return;
    return guard(async () => {
      const r = await API.batchDeleteTransactions({ ids: [...TX_SEL] });
      TX_SEL.clear();
      await reload();
      toast(`已删除 ${r.deleted} 笔，可在回收站恢复`, 'success');
    });
  }

  if (a === 'tx-del-filtered') {
    // 交给后端按同一套筛选条件匹配 —— 命中的是「全部符合条件」的流水，不只是当前页
    const n = TXPAGE ? TXPAGE.total : 0;
    if (!n) return toast('当前筛选没有匹配的流水', 'info');
    const pageNote = TXPAGE.pages > 1 ? `（跨全部 ${TXPAGE.pages} 页，不只是本页）` : '';
    if (!confirm(`即将删除当前筛选条件下的全部 ${n} 笔流水${pageNote}。\n\n它们不再计入余额与统计，可在「回收站」中恢复。\n确定继续？`)) return;
    return guard(async () => {
      const r = await API.batchDeleteTransactions({ filter: txFilterBody() });
      TX_SEL.clear();
      await reload();
      toast(`已删除 ${r.deleted} 笔，可在回收站恢复`, 'success');
    });
  }

  /* ---------- 回收站 ---------- */
  if (a === 'trash-sel-clear') { TRASH_SEL.clear(); syncSelUi('trash'); return; }

  if (a === 'trash-restore' || a === 'trash-restore-sel') {
    const ids = a === 'trash-restore' ? [id] : [...TRASH_SEL];
    if (!ids.length) return toast('请先勾选要恢复的流水', 'info');
    return guard(async () => {
      const r = await API.restoreTransactions({ ids });
      TRASH_SEL.clear();
      await reload();
      toast(`已恢复 ${r.restored} 笔`, 'success');
    });
  }

  if (a === 'trash-purge' || a === 'trash-purge-sel') {
    const ids = a === 'trash-purge' ? [id] : [...TRASH_SEL];
    if (!ids.length) return toast('请先勾选要彻底删除的流水', 'info');
    if (!confirm(`将彻底删除 ${ids.length} 笔流水，删除后无法找回。\n\n确定继续？`)) return;
    return guard(async () => {
      const r = await API.purgeTransactions({ ids });
      TRASH_SEL.clear();
      await reload();
      toast(`已彻底删除 ${r.purged} 笔`, 'success');
    });
  }

  if (a === 'trash-clear') {
    const n = TRASH ? TRASH.total : 0;
    if (!n) return;
    if (!confirm(`将清空回收站，彻底删除全部 ${n} 笔流水，删除后无法找回。\n\n确定继续？`)) return;
    return guard(async () => {
      const r = await API.purgeTransactions({ all: true });
      TRASH_SEL.clear();
      await reload();
      toast(`回收站已清空（${r.purged} 笔）`, 'success');
    });
  }

  /* ---------- 对账（账户对账页） ----------
     入口只有账户卡片 / 总览待办 / 总览差异提示三处 —— 对账天然是「某个账户」的事。 */
  if (a === 'recon') return openReconBoard(id);
  if (a === 'recon-diff') return openFirstDiffBoard();
  // 翻期用后端回传的锚点日期，前端不自己算周期。翻期属于「同一页换参数」，
  // 走 reroute() 原地改写地址栏（#/recon/<账户>?on=...），刷新后停在同一个账单周期。
  if (a === 'recon-prev') { RECON_CTX.on = RECON_BOARD.prevOn; await reroute(); return; }
  if (a === 'recon-next') { RECON_CTX.on = RECON_BOARD.nextOn; await reroute(); return; }
  if (a === 'recon-now') { RECON_CTX.on = ''; await reroute(); return; }
  if (a === 'recon-sel-clear') { RECON_SEL.clear(); syncSelUi('recon'); return; }
  if (a === 'recon-complete') return openCompleteReconDialog();
  if (a === 'recon-adjust') {
    return guard(async () => { await API.adjustReconciliation(id); await reload(); toast('已生成对账调整流水', 'success'); });
  }
  if (a === 'del-recon') {
    if (!confirm('确定删除该对账记录？\n\n逐笔核对的勾选标记不会被清掉。')) return;
    return guard(async () => { await API.deleteReconciliation(id); await reload(); toast('已删除', 'success'); });
  }

  /* ---------- 分期 ---------- */
  if (a === 'new-inst') return openInstForm();
  if (a === 'edit-inst') return openInstForm(id);
  if (a === 'del-inst') {
    if (!confirm('确定删除该分期付款计划？已记的流水不会被自动删除。')) return;
    return guard(async () => { await API.deleteInstallment(id); await reload(); toast('已删除', 'success'); });
  }
  if (a === 'inst-pay') {
    const period = num(act.dataset.period);
    return guard(async () => {
      await API.payInstallment(id, period);
      await reload();
      toast(`第 ${period} 期已记账`, 'success');
    });
  }
  if (a === 'inst-settle') {
    const inst = (INSTS || []).find(x => x.id === id);
    const msg = inst && inst.summary
      ? `确认提前结清？剩余 ${inst.periods - inst.paidPeriods} 期共 ${fmtMoney(inst.summary.remainSum, inst.currency)}。`
      : '确认提前结清该分期？';
    if (!confirm(msg)) return;
    return guard(async () => { await API.settleInstallment(id); await reload(); toast('已结清', 'success'); });
  }
  if (a === 'inst-toggle') {
    return guard(async () => { await API.toggleInstallment(id); await reload(); toast('已更新', 'success'); });
  }

  /* ---------- 分组 / 标签 / 对象 / 币种 ---------- */
  if (a === 'add-group') return openGroupForm();
  if (a === 'edit-group') return openGroupForm(id);
  if (a === 'del-group') {
    if (!confirm('确定删除该分组？组内账户将变为未分组。')) return;
    return guard(async () => { await API.deleteGroup(id); await reload(); toast('已删除', 'success'); });
  }
  if (a === 'add-tag') return openTagForm();
  if (a === 'edit-tag') return openTagForm(id);
  if (a === 'del-tag') {
    if (!confirm('确定删除该标签？')) return;
    return guard(async () => { await API.deleteTag(id); await reload(); toast('已删除', 'success'); });
  }
  if (a === 'add-party') return openPartyForm();
  if (a === 'edit-party') return openPartyForm(id);
  if (a === 'del-party') {
    if (!confirm('确定删除该交易对象？')) return;
    return guard(async () => { await API.deleteParty(id); await reload(); toast('已删除', 'success'); });
  }
  if (a === 'add-instrument') return openInstrumentForm();
  if (a === 'del-cur') {
    const code = act.dataset.code;
    if (!confirm(`删除币种 ${code}？`)) return;
    return guard(async () => { await API.deleteCurrency(code); await reload(); toast('已删除', 'success'); });
  }
  /* 标的类型是**用户可增删改**的目录：改完必须 refreshMeta()，
     否则记一笔表单的类型下拉与流水徽标的中文名还停留在旧目录。 */
  if (a === 'add-kind') return openInstrumentKindForm();
  if (a === 'edit-kind') return openInstrumentKindForm(act.dataset.code);
  if (a === 'del-kind') {
    const code = act.dataset.code;
    if (!confirm(`删除标的类型「${code}」？\n\n如果还有标的在用这个类型，后端会拒绝删除。`)) return;
    return guard(async () => {
      await API.deleteInstrumentKind(code);
      await refreshMeta();
      await reload();
      toast('已删除', 'success');
    });
  }

  /* ---------- 月末结账 ---------- */
  if (a === 'goto-closing') { await navTo('settings', { tab: 'closing' }); return; }
  if (a === 'closing-sheet') return openClosingSheet(act.dataset.period);
  if (a === 'closing-other') {
    const v = ($('#cl-period')?.value || '').trim();
    if (!v) return toast('请先选择要结账的月份', 'info');
    return openClosingSheet(v);
  }
  if (a === 'closing-reopen') {
    const period = act.dataset.period;
    if (!confirm(`确定反结账 ${period}？\n\n将撤销该期间的结转凭证并解除封存，之后该期间的流水可以再修改。`)) return;
    return guard(async () => {
      await API.reopenPeriod(period);
      await reload();
      toast(`${period} 已反结账`, 'success');
    });
  }

  /* ---------- 数据管理 ---------- */
  if (a === 'export-json') {
    return guard(async () => {
      const data = await API.exportState();
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const link = document.createElement('a');
      link.href = URL.createObjectURL(blob);
      link.download = `ledger-backup-${todayStr()}.json`;
      link.click();
      URL.revokeObjectURL(link.href);
      toast('已导出', 'success');
    });
  }
  if (a === 'reset-demo') {
    if (!confirm('将清空当前数据并恢复为示例数据，确定？')) return;
    return guard(async () => { await API.resetDemo(); await reload(); toast('已恢复示例数据', 'success'); });
  }
  if (a === 'clear-all') {
    if (!confirm('将清空所有数据（账户/流水/分期/对账/标签等），仅保留币种表与分组。确定？')) return;
    if (!confirm('再次确认：此操作不可撤销！')) return;
    return guard(async () => { await API.clearAll(); await reload(); toast('已清空', 'success'); });
  }

  /* ---------- 数据库设定 ---------- */
  if (a === 'db-switch') {
    // 目标驱动的展示信息从最近一次快照里取 —— 弹窗要把「连的是哪个库」写清楚
    const opt = ((DBINFO && DBINFO.options) || []).find(o => o.id === act.dataset.driver);
    if (!opt) return handleError(new Error('没有该驱动（请刷新页面重试）'));
    return openDbSwitchDialog(opt);
  }
  if (a === 'db-test') {
    const driver = act.dataset.driver;
    act.disabled = true;
    const label = act.textContent;
    act.textContent = '测试中…';
    return guard(async () => {
      try {
        const r = await API.dbTest(driver);
        if (r.ok) {
          toast(r.message || `${dbLabel(driver)} 连接正常`, 'success');
        } else {
          toast(`${dbLabel(driver)} 连接失败：${r.error || '未知原因'}`, 'error');
        }
      } finally {
        act.disabled = false;
        act.textContent = label;
      }
    });
  }
  if (a === 'db-purge') {
    return openDbPurgeDialog();
  }

  /* ---------- 外观 ---------- */
  if (a === 'set-theme') {
    return guard(async () => {
      const r = await API.updateSettings({ theme: act.dataset.v });
      DB.settings.theme = r.theme;
      applyTheme();
      await reload();
      toast('主题已切换', 'success');
    });
  }
  if (a === 'set-accent') {
    return guard(async () => {
      const r = await API.updateSettings({ accent: act.dataset.v });
      DB.settings.accent = r.accent;
      applyAccent();
      await reload();
      toast('主题色已更新', 'success');
    });
  }
  if (a === 'set-wallpaper') {
    if (act.dataset.v === 'custom') return;
    return guard(async () => {
      await API.updateSettings({ wallpaper: wallpaperPatch({ id: act.dataset.v }) });
      await reload();
    });
  }
  if (a === 'wp-reset') {
    return guard(async () => {
      await API.updateSettings({ wallpaper: wallpaperPatch() });
      await reload();
      toast('已恢复默认背景', 'success');
    });
  }
  if (a === 'wp-remove-custom') {
    return guard(async () => {
      await API.updateSettings({ wallpaper: wallpaperPatch() });
      await reload();
      toast('已删除自定义壁纸', 'success');
    });
  }
});
