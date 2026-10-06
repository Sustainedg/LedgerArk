/* ============================================================
 * 动作派发：`data-act` 的统一入口。
 *
 * 全站只有一个 click 委托，所有按钮都走 `data-act` + `data-id`。
 * ============================================================ */
import { API } from './core/api.js';
import { $, num, escapeHtml } from './core/dom.js';
import { fmtMoney, todayStr } from './core/format.js';
import { handleError, toast } from './core/notify.js';
import { requestRender } from './core/render-hook.js';
import { navTo, reroute } from './core/router.js';
import { refreshMeta, reload } from './core/session.js';
import { openModal } from './core/modal.js';
import {
    DB,
    DBINFO,
    INSTS,
    MODULES,
    RECON_BOARD,
    RECON_CTX,
    RECON_SEL,
    TRASH,
    TRASH_SEL,
    TXPAGE,
    TX_FILTER,
    TX_SEL,
    TODO_RULES,
    accById,
  } from './core/store.js';
import { applyAccent, applyGainColor, applyTheme } from './core/theme.js';
import { openAccountForm } from './forms/account.js';
import { openInstForm } from './forms/installment.js';
import { openDeprForm } from './forms/depreciation.js';
import { openRecForm } from './forms/recurring.js';
import { openTodoForm } from './forms/todo.js';
import { openTodoRuleForm } from './forms/todo_rule.js';
import { openInstrumentForm, openInstrumentKindForm } from './forms/instrument.js';
import { openGroupForm, openPartyForm, openTagForm } from './forms/taxonomy.js';
import { openTxForm } from './forms/tx-form.js';
import { syncSelUi } from './ui/selection.js';
import { openAccountDetail } from './views/account.js';
import { openInstDetail } from './views/installments.js';
import { setTodoTab } from './views/todo.js';
import {
    actInvestClearGroups,
    actInvestSaveGroups,
    actInvestUnsetGroups,
  } from './views/investment/settings.js';
import { openCompleteReconDialog, openFirstDiffBoard, openReconBoard } from './views/recon.js';
import { handleDriveAction } from './views/clouddrive.js';

import { dbLabel, openDbPurgeDialog, openDbSwitchDialog } from './views/settings/storage.js';
import { txFilterBody } from './views/tx.js';

/* ============================================================
 * 十八、动作派发（全部改为调用后端接口）
 * ============================================================ */
/* =============================================================
 * 动作表：`data-act` → 处理函数。
 *
 * 以前是一条约 350 行的 `if (a === 'xxx')` 链 —— 加一个动作要往中间插一段，
 * 且没法阻止两个视图注册同名 action。现在是一张表：
 *   - 加动作 = 加一行，不用再读完整条链
 *   - `data-act` 的完整性由 e2e_test.py §0 静态校验兜底
 *     （模板里用到但表里没有的 action 会直接报错）
 *
 * 每次点击重建这张表只是几百个闭包，代价可以忽略；换来的是 handler 里
 * 能直接闭包捕获 id / guard / wallpaperPatch，不必给每个 handler 传参。
 * ============================================================ */
/* 某性质的根科目 id：分类树的「添加顶层」要挂到它下面。根科目由后端标记
   metaData.root，前端据此定位，不硬编码五个根 id。 */
const rootIdOfNature = nature =>
  (DB.accounts.find(a => a.nature === nature && (a.metaData || {}).root) || {}).id || '';

function parseCsv(text) {
  const lines = text.split(/\r?\n/).filter(l => l.trim());
  if (lines.length < 2) return [];
  const headers = lines[0].split(',').map(h => h.trim());
  return lines.slice(1).map(line => {
    const values = line.split(',').map(v => v.trim());
    const obj = {};
    headers.forEach((h, i) => {
      obj[h] = values[i] || '';
    });
    return obj;
  });
}

function buildActions(act, id, a, guard, wallpaperPatch) {
  const _h1 = async () => {
    const ids = a === 'trash-restore' ? [id] : [...TRASH_SEL];
    if (!ids.length) return toast('请先勾选要恢复的流水', 'info');
    return guard(async () => {
      const r = await API.restoreTransactions({ ids });
      TRASH_SEL.clear();
      await reload();
      toast(`已恢复 ${r.restored} 笔`, 'success');
    });
  };
  const _h2 = async () => {
    const ids = a === 'trash-purge' ? [id] : [...TRASH_SEL];
    if (!ids.length) return toast('请先勾选要彻底删除的流水', 'info');
    if (!confirm(`将彻底删除 ${ids.length} 笔流水，删除后无法找回。\n\n确定继续？`)) return;
    return guard(async () => {
      const r = await API.purgeTransactions({ ids });
      TRASH_SEL.clear();
      await reload();
      toast(`已彻底删除 ${r.purged} 笔`, 'success');
    });
  };
  return {
    'new-account': async () => openAccountForm(null, { restrictTo: ['asset', 'liability', 'equity'] }),
    'edit-account': async () => openAccountForm(id),
    /* ---------- 设置·分类与标签：收入 / 支出 树形管理 ---------- */
    /* 收入 / 支出是「分类」不是「账户」，故在账户弹窗里不出现，全部收口到设置页的
       树形管理。父节点在此打开的表单里已锁死性质，避免把一个支出子分类误改成资产。 */
    'add-cat': async () => {
      const nature = act.dataset.nature;            // 'income' | 'expense'
      openAccountForm(null, { nature, parentId: rootIdOfNature(nature), restrictTo: [nature] });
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
    /* ---------- 流水 ---------- */

    'edit-tx': async () => openTxForm(id),
    'del-tx': async () => {
    if (!confirm('确定删除该交易？删除后可在「回收站」中恢复。')) return;
    return guard(async () => {
      await API.deleteTransaction(id);
      await reload();
      toast('已移入回收站', 'success');
    });
    },
    /* ---------- 流水：批量删除（软删除，进回收站） ---------- */
    'tx-sel-clear': async () => {
TX_SEL.clear(); syncSelUi('tx'); return;
    },
    'tx-batch-delete': async () => {
    const n = TX_SEL.size;
    if (!n) return toast('请先勾选要删除的流水', 'info');
    if (!confirm(`即将删除选中的 ${n} 笔流水。\n\n它们不再计入余额与统计，可在「回收站」中恢复。\n确定继续？`)) return;
    return guard(async () => {
      const r = await API.batchDeleteTransactions({ ids: [...TX_SEL] });
      TX_SEL.clear();
      await reload();
      toast(`已删除 ${r.deleted} 笔，可在回收站恢复`, 'success');
    });
    },

    /* ---------- 流水：导出 ---------- */
    'tx-export': async () => {
    const fmt = ($('#tx-export-fmt') || {}).value || 'json';
    return guard(async () => {
      const blob = await API.exportTransactions({ ...txFilterBody(), format: fmt });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `transactions.${fmt}`;
      a.click();
      URL.revokeObjectURL(url);
      toast(`已导出 ${fmt.toUpperCase()} 文件`, 'success');
    });
    },
    /* ---------- 流水：导入 ---------- */
    'tx-import': async () => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = '.json,.csv';
    input.onchange = async () => {
      const file = input.files[0];
      if (!file) return;
      const fmt = file.name.endsWith('.csv') ? 'csv' : 'json';
      try {
        const text = await file.text();
        let items;
        if (fmt === 'json') {
          items = JSON.parse(text);
          if (!Array.isArray(items)) { toast('JSON 文件应为数组格式', 'error'); return; }
        } else {
          items = parseCsv(text);
        }
        return guard(async () => {
          const r = await API.importTransactions({ items }, fmt);
          await reload();
          const msg = `已导入 ${r.created} 笔流水` + (r.errors.length ? `，${r.errors.length} 笔失败` : '');
          toast(msg, r.errors.length ? 'info' : 'success');
        });
      } catch (err) { handleError(err); }
    };
    input.click();
    },
    /* ---------- 回收站 ---------- */
    'trash-sel-clear': async () => {
TRASH_SEL.clear(); syncSelUi('trash'); return;
    },
    'trash-restore': _h1,
    'trash-restore-sel': _h1,
    'trash-purge': _h2,
    'trash-purge-sel': _h2,
    'trash-clear': async () => {
    const n = TRASH ? TRASH.total : 0;
    if (!n) return;
    if (!confirm(`将清空回收站，彻底删除全部 ${n} 笔流水，删除后无法找回。\n\n确定继续？`)) return;
    return guard(async () => {
      const r = await API.purgeTransactions({ all: true });
      TRASH_SEL.clear();
      await reload();
      toast(`回收站已清空（${r.purged} 笔）`, 'success');
    });
    },
    /* ---------- 对账（账户对账页） ----------
    入口只有账户卡片 / 总览待办 / 总览差异提示三处 —— 对账天然是「某个账户」的事。 */
    'recon': async () => openReconBoard(id),
    'recon-diff': async () => openFirstDiffBoard(),
    'recon-prev': async () => {
RECON_CTX.on = RECON_BOARD.prevOn; await reroute(); return;
    },
    'recon-next': async () => {
RECON_CTX.on = RECON_BOARD.nextOn; await reroute(); return;
    },
    'recon-now': async () => {
RECON_CTX.on = ''; await reroute(); return;
    },
    'recon-sel-clear': async () => {
RECON_SEL.clear(); syncSelUi('recon'); return;
    },
    'recon-complete': async () => openCompleteReconDialog(),
    'recon-adjust': async () => {
    return guard(async () => { await API.adjustReconciliation(id); await reload(); toast('已生成对账调整流水', 'success'); });
    },
    'del-recon': async () => {
    if (!confirm('确定删除该对账记录？\n\n逐笔核对的勾选标记不会被清掉。')) return;
    return guard(async () => { await API.deleteReconciliation(id); await reload(); toast('已删除', 'success'); });
    },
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
    /* ---------- 待办任务 ---------- */
    'new-todo': async () => openTodoForm(),
    'edit-todo': async () => openTodoForm(id),
    'del-todo': async () => {
    if (!confirm('确定删除该待办任务？')) return;
    return guard(async () => { await API.deleteTodoTask(id); await reload(); toast('已删除', 'success'); });
    },
    'todo-complete': async () => {
    return guard(async () => { await API.completeTodoTask(id); await reload(); toast('已完成', 'success'); });
    },
    'todo-cancel': async () => {
    return guard(async () => { await API.cancelTodoTask(id); await reload(); toast('已取消', 'success'); });
    },
    'todo-reopen': async () => {
    return guard(async () => { await API.reopenTodoTask(id); await reload(); toast('已重新激活', 'success'); });
    },
    /* ---------- 待办规则 ---------- */
    'todo-tab-tasks': async () => { setTodoTab('tasks'); requestRender(); },
    'todo-tab-rules': async () => { setTodoTab('rules'); requestRender(); },
    'new-todo-rule': async () => openTodoRuleForm(),
    'edit-todo-rule': async () => openTodoRuleForm(id),
    'del-todo-rule': async () => {
    if (!confirm('确定删除该规则？已派生的任务不会被删除。')) return;
    return guard(async () => { await API.deleteTodoRule(id); await reload(); toast('已删除', 'success'); });
    },
    'enable-todo-rule': async () => {
    return guard(async () => { await API.enableTodoRule(id); await reload(); toast('已启用', 'success'); });
    },
    'disable-todo-rule': async () => {
    return guard(async () => { await API.disableTodoRule(id); await reload(); toast('已禁用', 'success'); });
    },
    'test-todo-rule': async () => {
    return guard(async () => {
      const results = await API.testTodoRule(id);
      const rule = (TODO_RULES || []).find(r => r.id === id);
      openModal({
        title: `试运行：${rule?.name || id}`,
        body: results.length
          ? `<div class="muted small" style="margin-bottom:10px">当前条件下会派生 ${results.length} 个任务：</div>
             <div class="grid grid-1">${results.map(r => `<div class="card" style="padding:10px">
               <div style="font-weight:600">${escapeHtml(r.title)}</div>
               <div class="muted small">优先级：${r.priority} · 到期：${r.dueDate || '无'} · 去重键：${escapeHtml(r.dedupKey)}</div>
             </div>`).join('')}</div>`
          : '<div class="empty">当前条件下不会派生任何任务</div>',
        footer: `<span style="flex:1"></span><button class="btn" data-close>关闭</button>`,
      });
    });
    },
    /* ---------- 分组 / 标签 / 对象 / 币种 ---------- */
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
    /* 设置 · 投资：勾分组。三个按钮是**三种语义**，不能合并 ——
       「清空」= 明确不纳入任何账户（`[]`），「回到未配置」= 从没设置过（`null`，
       投资页因此走引导态）。合成一个按钮的话，用户永远说不清自己想要哪个。 */
    'invest-save-groups': actInvestSaveGroups,
    'invest-clear-groups': actInvestClearGroups,
    'invest-unset-groups': actInvestUnsetGroups,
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

    /* ---------- 数据管理 ---------- */
    'export-json': async () => {
    return guard(async () => {
      const blob = await API.exportState();
      const link = document.createElement('a');
      link.href = URL.createObjectURL(blob);
      link.download = `ledger-backup-${todayStr()}.zip`;
      link.click();
      URL.revokeObjectURL(link.href);
      toast('已导出', 'success');
    });
    },
    'reset-demo': async () => {
    if (!confirm('将清空当前数据并恢复为示例数据，确定？')) return;
    return guard(async () => { await API.resetDemo(); await reload(); toast('已恢复示例数据', 'success'); });
    },
    'clear-all': async () => {
    if (!confirm('将清空所有数据（账户/流水/分期/对账/标签等），仅保留币种表与分组。确定？')) return;
    if (!confirm('再次确认：此操作不可撤销！')) return;
    return guard(async () => { await API.clearAll(); await reload(); toast('已清空', 'success'); });
    },
    /* ---------- 数据库设定 ---------- */
    'db-switch': async () => {
    // 目标驱动的展示信息从最近一次快照里取 —— 弹窗要把「连的是哪个库」写清楚
    const opt = ((DBINFO && DBINFO.options) || []).find(o => o.id === act.dataset.driver);
    if (!opt) return handleError(new Error('没有该驱动（请刷新页面重试）'));
    return openDbSwitchDialog(opt);
    },
    'db-test': async () => {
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
    },
    'db-purge': async () => {
    return openDbPurgeDialog();
    },
    /* ---------- 云存储配置（设置页「存储与数据」标签） ---------- */
    /* 与 db-switch 同一模式：只改 config.yaml，重启后生效。
       引擎选择改为 <select>（local / cloudreve / webdav），点「保存配置」生效。
       ⚠️ password 脱敏回显 —— 用户没改输入框时不能把脱敏值传回去，
       否则会把真实密码覆盖成 "xxxx****"。做法：输入框值等于脱敏显示值
       时传 undefined（省略 = 不动），与后端 write_storage 的 None 语义对齐。 */
    'storage-test': async () => {
    const engine = (($('#storage-engine') || {}).value || '');
    const st = (DBINFO && DBINFO.storage) || {};
    act.disabled = true;
    const label = act.textContent;
    act.textContent = '测试中…';
    return guard(async () => {
      try {
        let r;
        if (engine === 'webdav') {
          const baseUrl = ($('#storage-webdav-base-url') || {}).value || '';
          const username = ($('#storage-webdav-username') || {}).value || '';
          const passwordInput = ($('#storage-webdav-password') || {}).value || '';
          const wd = st.webdav || {};
          const password = passwordInput === (wd.password || '') ? undefined : passwordInput;
          r = await API.storageTest({ engine, webdavBaseUrl: baseUrl, webdavUsername: username, webdavPassword: password });
        } else {
          const baseUrl = ($('#storage-base-url') || {}).value || '';
          const email = ($('#storage-email') || {}).value || '';
          const passwordInput = ($('#storage-password') || {}).value || '';
          const cr = st.cloudreve || {};
          const password = passwordInput === (cr.password || '') ? undefined : passwordInput;
          r = await API.storageTest({ engine, baseUrl, email, password });
        }
        if (r.ok) {
          toast(r.message || '连接正常', 'success');
        } else {
          toast(`连接失败：${r.error || '未知原因'}`, 'error');
        }
      } finally {
        act.disabled = false;
        act.textContent = label;
      }
    });
    },
    'storage-save': async () => {
    const engine = (($('#storage-engine') || {}).value || '');
    const st = (DBINFO && DBINFO.storage) || {};
    /* Cloudreve 字段 */
    const baseUrl = ($('#storage-base-url') || {}).value || '';
    const email = ($('#storage-email') || {}).value || '';
    const password = ($('#storage-password') || {}).value || '';
    const basePath = ($('#storage-base-path') || {}).value || '';
    const cr = st.cloudreve || {};
    const passwordToSend = password === (cr.password || '') ? undefined : password;
    /* WebDAV 字段 */
    const webdavBaseUrl = ($('#storage-webdav-base-url') || {}).value || '';
    const webdavUsername = ($('#storage-webdav-username') || {}).value || '';
    const webdavPassword = ($('#storage-webdav-password') || {}).value || '';
    const webdavBasePath = ($('#storage-webdav-base-path') || {}).value || '';
    const wd = st.webdav || {};
    const webdavPasswordToSend = webdavPassword === (wd.password || '') ? undefined : webdavPassword;
    /* 输入框值 === 脱敏显示值 → 用户没改 → 传 undefined（不动）；
       否则传输入框值（新值或空串=清空）。base_path 非敏感，直接传输入框值。 */
    return guard(async () => {
      const r = await API.storageConfig({
        engine,
        baseUrl, email, password: passwordToSend, basePath,
        webdavBaseUrl, webdavUsername, webdavPassword: webdavPasswordToSend, webdavBasePath,
      });
      DBINFO.storage = r;
      await requestRender();
      toast(r.restartRequired ? '配置已保存，重启后端后生效' : '配置已保存', 'success');
    });
    },
    /* ---------- 云存储文件管理（云盘页面） ---------- */
    'drive-open': async () => handleDriveAction(act, id),
    'drive-refresh': async () => handleDriveAction(act, id),
    'drive-view': async () => handleDriveAction(act, id),
    'drive-delete': async () => handleDriveAction(act, id),
    'drive-rename': async () => handleDriveAction(act, id),
    'drive-mkdir-btn': async () => handleDriveAction(act, id),
    'drive-upload-input': async () => handleDriveAction(act, id),
    'drive-upload-cancel': async () => handleDriveAction(act, id),
    'drive-upload-toggle': async () => handleDriveAction(act, id),
    'drive-upload-close': async () => handleDriveAction(act, id),
    /* ---------- 模块管理（设置页「模块管理」标签） ---------- */
    'module-toggle': async () => {
    const name = act.dataset.module;
    const cur = ((MODULES && MODULES.modules) || []).find(m => m.id === name);
    if (!cur) return handleError(new Error('没有该模块（请刷新页面重试）'));
    const next = !cur.running;
    // 停用只确认一句「入口会消失」。**刻意不说「数据会丢」** ——
    // 关停一个字都不删，把不可逆的吓人话挂在这里，用户就会以为不敢点，
    // 而「随时可逆」恰恰是这个开关的设计重点。
    if (!next && !confirm(
      `停用「${cur.label}」模块？\n\n`
      + '菜单入口与设置入口会立即消失（无需重启），接口也会一起下线。\n'
      + '账本数据不会删除，随时可以回到这里重新启用。')) return;
    return guard(async () => {
      await API.moduleToggle(name, next);
      // meta 决定菜单 / 路由 guard / 设置标签的可见性，必须**先**刷新它再重绘，
      // 否则重绘出来的还是关停前的菜单（这一步漏了就是「点了没反应」）。
      await refreshMeta();
      await reload();
      toast(`${cur.label}已${next ? '启用' : '停用'}${next ? '' : '：入口已下线，数据仍在'}`, 'success');
    });
    },
    /* ---------- 外观 ---------- */
    'set-theme': async () => {
    return guard(async () => {
      const r = await API.updateSettings({ theme: act.dataset.v });
      DB.settings.theme = r.theme;
      applyTheme();
      await reload();
      toast('主题已切换', 'success');
    });
    },
    'set-accent': async () => {
    return guard(async () => {
      const r = await API.updateSettings({ accent: act.dataset.v });
      DB.settings.accent = r.accent;
      applyAccent();
      await reload();
      toast('主题色已更新', 'success');
    });
    },
    'set-gain-color': async () => {
    return guard(async () => {
      const r = await API.updateSettings({ gainColor: act.dataset.v });
      DB.settings.gainColor = r.gainColor;
      applyGainColor();
      await reload();
      toast('涨跌颜色已切换', 'success');
    });
    },
    'set-wallpaper': async () => {
    if (act.dataset.v === 'custom') return;
    return guard(async () => {
      await API.updateSettings({ wallpaper: wallpaperPatch({ id: act.dataset.v }) });
      await reload();
    });
    },
    'wp-reset': async () => {
    return guard(async () => {
      await API.updateSettings({ wallpaper: wallpaperPatch() });
      await reload();
      toast('已恢复默认背景', 'success');
    });
    },
    'wp-remove-custom': async () => {
    return guard(async () => {
      await API.updateSettings({ wallpaper: wallpaperPatch() });
      await reload();
      toast('已删除自定义壁纸', 'success');
    });
    },
  };
}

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

  // 设置页的标签切换：改状态后整页重来一遍，由 requestRender() 按标签决定要不要补取数
  const tab = e.target.closest('[data-set-tab]');
  if (tab) {
    if (!plain) return;
    e.preventDefault();
    await navTo('settings', { tab: tab.dataset.setTab });
    return;
  }

  // 整张账户卡可点进详情页。判据里的 `!closest('[data-act]')` 不能省：
  // 卡内按钮（记一笔 / 对账 / 编辑…）都带 `data-act`，点它们只该走下面那条分支，
  // 否则「点编辑」会同时打开编辑弹窗与详情页。
  const card = e.target.closest('[data-acc-open]');
  if (card && !e.target.closest('[data-act]')) {
    if (!plain) return;
    e.preventDefault();
    await navTo('account', { account: { accountId: card.dataset.accOpen } });
    return;
  }

  // 分期列表行可点开详情弹窗。同样用 `!closest('[data-act]')` 排除行内编辑/删除按钮。
  const instRow = e.target.closest('[data-inst-open]');
  if (instRow && !e.target.closest('[data-act]')) {
    if (!plain) return;
    e.preventDefault();
    openInstDetail(instRow.dataset.instOpen);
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

  const handler = buildActions(act, id, a, guard, wallpaperPatch)[a];
  if (handler) return await handler();
});
/* 文件选择框的 change 事件不走 click 委托 —— 用户选完文件后才触发，
   此时 input.files 有值，交给 handleDriveAction 处理上传。 */
document.addEventListener('change', async e => {
  const act = e.target.closest('[data-act]');
  if (!act) return;
  const a = act.dataset.act;
  if (a !== 'drive-upload-input') return;
  try { await handleDriveAction(act, act.dataset.id); } catch (err) { handleError(err); }
});
