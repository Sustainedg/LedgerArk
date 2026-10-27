/* ============================================================
 * 动作分片 · 流水与回收站。
 *
 * 含 `edit-tx` / `del-tx` / 批量删除 / 导出 / 导入，以及回收站那一整套
 * （单条与批量共用同一批处理函数，靠 ctx.a 区分）。
 * ============================================================ */
import { API } from '../core/api.js';
import { $ } from '../core/dom.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { DB, TRASH, TRASH_SEL, TX_SEL } from '../core/store.js';
import { syncSelUi } from '../ui/selection.js';
import { openTxForm } from '../forms/tx-form.js';
import { openVoucherForm } from '../forms/voucher-form.js';
import { parseCsv } from './ctx.js';
import { txFilterBody } from '../views/tx.js';

export function buildTxActions({ act, id, a, guard }) {
  /* 回收站两个动作各被两条 data-act 复用（单条 / 勾选后的批量）。
     闭包读 ctx.a 判断当前是哪种，避免把同一段逻辑写两遍。 */
  const _restore = async () => {
    const ids = a === 'trash-restore' ? [id] : [...TRASH_SEL];
    if (!ids.length) return toast('请先勾选要恢复的流水', 'info');
    return guard(async () => {
      const r = await API.restoreTransactions({ ids });
      TRASH_SEL.clear();
      await reload();
      toast(`已恢复 ${r.restored} 笔`, 'success');
    });
  };
  const _purge = async () => {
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
    /* ---------- 流水 ---------- */
    /* 编辑按类型分派：voucher 流水（借贷凭证）走凭证表单，其余走业务化表单。
     * 不看账本类型只看这笔流水自己的 type —— 个人账本不会有 voucher，
     * 企业账本里两类都可能在（收入/支出简化入口仍然可用）。 */
    'edit-tx': async () => {
      const t = DB.transactions.find(x => x.id === id);
      if (t && t.type === 'voucher') return openVoucherForm(id);
      return openTxForm(id);
    },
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
        const el = document.createElement('a');
        el.href = url;
        el.download = `transactions.${fmt}`;
        el.click();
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
    'trash-restore': _restore,
    'trash-restore-sel': _restore,
    'trash-purge': _purge,
    'trash-purge-sel': _purge,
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
  };
}