/* ============================================================
 * 设置 · 数据管理（导入导出 / 清库）
 * ============================================================ */
import { $, escapeHtml } from '../../core/dom.js';
import { DB } from '../../core/store.js';
import { dbLabel } from '../../views/settings/database.js';
import { ensureDbInfo } from '../../views/settings/index.js';

export function mountSetData(body) {
  const c = DB.counts || {};
  body.innerHTML = `
    <div class="grid grid-2">
      <div class="card">
        <div class="card-h"><h3>备份与恢复</h3></div>
        <div class="muted small" style="margin-bottom:10px">
          导出的 JSON 是完整账本（账户 / 流水 / 币种 / 标签 / 分期 / 对账 / 结账记录），
          可在任意机器上导入还原。
        </div>
        <div class="col" style="gap:8px">
          <button class="btn" data-act="export-json">导出 JSON 备份</button>
          <label class="btn" style="cursor:pointer"><input type="file" accept=".json" data-act="import-json" style="display:none">导入 JSON 备份</label>
        </div>
        <div class="sep"></div>
        <div class="muted small" style="margin-bottom:8px">危险操作 —— 不可撤销，建议先导出备份。</div>
        <div class="col" style="gap:8px">
          <button class="btn warn" data-act="reset-demo">重置为示例数据</button>
          <button class="btn danger" data-act="clear-all">清空所有数据</button>
        </div>
      </div>

      <div class="card">
        <div class="card-h"><h3>当前数据量</h3></div>
        <div class="sheet">
          <div class="sheet-row"><span class="k">账户</span><span class="v">${c.accounts || 0} 个</span></div>
          <div class="sheet-row"><span class="k">系统科目</span><span class="v">${c.systemAccounts || 0} 个</span></div>
          <div class="sheet-row"><span class="k">流水</span><span class="v">${c.transactions || 0} 笔</span></div>
          <div class="sheet-row"><span class="k">回收站</span><span class="v">${c.trashed || 0} 笔</span></div>
          <div class="sheet-row"><span class="k">分期计划</span><span class="v">${c.installments || 0} 个</span></div>
          <div class="sheet-row"><span class="k">对账记录</span><span class="v">${c.reconciliations || 0} 条</span></div>
          <div class="sheet-row"><span class="k">已结账期间</span><span class="v">${c.closings || 0} 期</span></div>
        </div>
        <div class="sep"></div>
        <div class="muted small" id="store-info">数据存储于服务端数据库。</div>
      </div>
    </div>
  `;

  ensureDbInfo().then(info => {
    const box = $('#store-info');
    if (!box) return;
    // 待生效驱动与原库不一致时，这里也要说清楚「重启后才换」。
    // 驱动名统一走 dbLabel —— 后端给的是驱动 id（sqlite），直接显示会是小写裸标识。
    const pending = info.restartRequired
      ? ` → 已配置为 <strong>${escapeHtml(dbLabel(info.configured))}</strong>（重启后生效）` : '';
    box.innerHTML = `数据存储于服务端 · 当前数据库：<strong>${escapeHtml(dbLabel(info.driver))}</strong>${pending}`;
  }).catch(() => { });
}

/* ------------------------------------------------------------
 * 标签：数据库
 *
 * 两件事都危险，但性质不同：
 *   · 切换驱动 = 改配置文件，重启后才换库，**当前数据不会跟过去**；
 *   · 清除账本数据 = 立刻清空当前库，不可撤销。
 * 所以两个动作都走「勾选确认」弹窗，不做成一键按钮。
 * ------------------------------------------------------------ */
