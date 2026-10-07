/* ============================================================
 * 动作分片 · 账户对账。
 *
 * 入口只有账户卡片 / 总览待办 / 总览差异提示三处 —— 对账天然是「某个账户」的事。
 * ============================================================ */
import { API } from '../core/api.js';
import { toast } from '../core/notify.js';
import { reroute } from '../core/router.js';
import { reload } from '../core/session.js';
import { RECON_BOARD, RECON_CTX, RECON_SEL } from '../core/store.js';
import { syncSelUi } from '../ui/selection.js';
import { openCompleteReconDialog, openFirstDiffBoard, openReconBoard } from '../views/recon.js';

export function buildReconActions({ id, guard }) {
  return {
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
  };
}