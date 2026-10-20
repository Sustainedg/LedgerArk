/* ============================================================
 * 设置 · 报表中心（多面板管理，2026-10-20 由「分析报表」更名并去 AI 化）
 * ------------------------------------------------------------
 * 配置项：
 *   面板管理 — 创建/删除/改名/改图标
 * （LLM 服务配置已随 AI 对话链路移除：组件从「添加组件」弹窗手动创建）
 * ============================================================ */
import { escapeHtml } from '../../core/dom.js';
import { API } from '../../core/api.js';
import { handleError, toast } from '../../core/notify.js';
import { reload } from '../../core/session.js';
import { PANEL_ICONS } from '../../core/catalog.js';

/**
 * 挂载设置弹窗内容。
 *
 * ⚠️ 这个弹窗挂在 `#modal-root`（**在 `#view` 之外**），而写操作的统一收口
 * `reload()` 只重绘 `#view` 与侧栏 —— 所以「接口成功」不会让弹窗里的内容跟着变。
 * 早先的写法是写完只调 `reload()`，结果是：面板确实建好了（侧栏入口都出来了），
 * 但弹窗里那份列表还停在打开弹窗那一刻的快照上，用户以为没生效，
 * 必须刷新页面（或关掉重开）才看得到。
 *
 * 因此本模块的规矩：**弹窗内每一次成功的写操作，都要自己把弹窗里受影响的区域重画一遍**
 * （面板区 `refreshPanelList`），`reload()` 只负责背景页。
 */
export async function mountSetReports(body) {
  const panels = await fetchPanels();

  body.innerHTML = panelCardHtml(panels);

  bindPanelManagement(body, panels);
}

/** 取最新面板列表。弹窗内一律**重新取**，不看 `DB.settings` 里那份快照。 */
async function fetchPanels() {
  try {
    const resp = await API.reports();
    return resp.panels || [];
  } catch {
    return [];
  }
}

function panelCardHtml(panels) {
  return `
    <div class="card" style="margin-bottom:14px">
      <div class="card-h">
        <h3>面板管理</h3>
        <span class="muted small">创建、删除、重命名面板，设置图标</span>
      </div>

      <div class="reports-list" id="reports-list">
        ${panels.map(p => renderPanelRow(p)).join('')}
      </div>

      <div class="sep"></div>

      <div class="row" style="gap:8px">
        <button class="btn primary" data-act="add-panel">+ 创建新面板</button>
      </div>
    </div>
  `;
}

function renderPanelRow(panel) {
  const iconEntries = Object.entries(PANEL_ICONS);
  const isCustomIcon = panel.icon && !PANEL_ICONS[panel.icon];

  const iconGridHtml = iconEntries.map(([key, ic]) => `
    <button class="panel-icon-pick ${panel.icon === key ? 'selected' : ''}" data-icon="${key}" title="${ic.label}">
      <svg viewBox="0 0 24 24" fill="currentColor" width="18" height="18">
        ${ic.svg}
      </svg>
    </button>
  `).join('');

  const widgetCount = (panel.widgets || []).length;

  return `
    <div class="reports-row" data-panel-id="${escapeHtml(panel.id)}">
      <div class="reports-row-icon">
        <svg viewBox="0 0 24 24" fill="currentColor" width="20" height="20">
          ${(PANEL_ICONS[panel.icon] || { svg: '' }).svg || `<text x="12" y="16" text-anchor="middle" font-size="14">${escapeHtml(panel.icon || '?')}</text>`}
        </svg>
      </div>
      <div class="reports-row-fields">
        <input type="text" class="input reports-name-field"
          value="${escapeHtml(panel.name || '')}" maxlength="32"
          placeholder="面板名称" data-field="name" />
      </div>
      <div class="reports-row-info">
        <span class="muted small">${widgetCount} 个组件</span>
      </div>
      <div class="reports-row-actions">
        <button class="btn" data-act="pick-icon" data-panel-id="${escapeHtml(panel.id)}">选择图标</button>
        <button class="btn" data-act="save-panel" data-panel-id="${escapeHtml(panel.id)}">保存</button>
        <a class="btn" href="#/reports_${escapeHtml(panel.id)}">打开</a>
        <button class="btn danger" data-act="delete-panel" data-panel-id="${escapeHtml(panel.id)}">删除</button>
      </div>
      <div class="panel-icon-picker" id="panel-icon-picker-${escapeHtml(panel.id)}" style="display:none;">
        <div class="panel-icon-grid">${iconGridHtml}</div>
        <div class="panel-icon-custom">
          <label class="muted small">自定义图标（输入 emoji 或文字）</label>
          <input type="text" class="input" data-field="custom-icon"
            value="${isCustomIcon ? escapeHtml(panel.icon) : ''}" maxlength="4"
            placeholder="如 📊 或 BI" />
        </div>
      </div>
    </div>
  `;
}

function bindPanelManagement(body, panels) {
  body.querySelector('[data-act="add-panel"]')?.addEventListener('click', async () => {
    const name = prompt('新面板名称：', '新面板');
    if (!name?.trim()) return;
    try {
      await API.reportsCreatePanel({ name: name.trim(), icon: 'dashboard' });
      await reload();               // 背景页：侧栏会多出一个面板入口
      await refreshPanelList(body); // 弹窗：列表立即多出一行
    } catch (err) {
      handleError(err);
    }
  });

  bindPanelRows(body, panels);
}

/**
 * 重取面板列表并就地重画弹窗里的面板区。
 *
 * 弹窗在 `#modal-root` 里，`reload()` 碰不到它 —— 写操作后必须由这里补一刀，
 * 否则用户看到的是打开弹窗那一刻的旧列表（面板其实已经建好了）。
 */
async function refreshPanelList(body) {
  const panels = await fetchPanels();
  const list = body.querySelector('#reports-list');
  if (list) {
    list.innerHTML = panels.length
      ? panels.map(p => renderPanelRow(p)).join('')
      : '<div class="muted small">还没有面板，点下面的按钮创建一个。</div>';
  }
  bindPanelRows(body, panels);
}

/** 行级事件。列表**每次重画都要重绑** —— innerHTML 会丢掉旧行上的监听器。 */
function bindPanelRows(body, panels) {
  body.querySelectorAll('[data-act="pick-icon"]').forEach(btn => {
    btn.addEventListener('click', () => {
      const panelId = btn.dataset.panelId;
      const picker = body.querySelector(`#panel-icon-picker-${panelId}`);
      if (picker) {
        const isVisible = picker.style.display !== 'none';
        picker.style.display = isVisible ? 'none' : 'block';
      }
    });
  });

  body.querySelectorAll('.panel-icon-pick').forEach(btn => {
    btn.addEventListener('click', async () => {
      const panelId = btn.closest('.reports-row')?.dataset.panelId;
      const icon = btn.dataset.icon;
      if (!panelId || !icon) return;

      const row = body.querySelector(`.reports-row[data-panel-id="${panelId}"]`);
      if (row) {
        row.querySelectorAll('.panel-icon-pick').forEach(b => b.classList.toggle('selected', b === btn));
        const customInput = row.querySelector('[data-field="custom-icon"]');
        if (customInput) customInput.value = '';
      }

      try {
        await API.reportsUpdatePanel(panelId, { icon });
        toast('图标已更新', 'success');
        await reload();
        await refreshPanelList(body);
      } catch (err) {
        handleError(err);
      }
    });
  });

  body.querySelectorAll('[data-field="custom-icon"]').forEach(input => {
    input.addEventListener('change', async () => {
      const panelId = input.closest('.reports-row')?.dataset.panelId;
      const val = input.value.trim();
      if (!panelId || !val) return;

      try {
        await API.reportsUpdatePanel(panelId, { icon: val });
        toast('图标已更新', 'success');
        await reload();
        await refreshPanelList(body);
      } catch (err) {
        handleError(err);
      }
    });
  });

  body.querySelectorAll('[data-act="save-panel"]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const panelId = btn.dataset.panelId;
      const row = body.querySelector(`.reports-row[data-panel-id="${panelId}"]`);
      if (!row) return;
      const name = row.querySelector('[data-field="name"]').value.trim();
      try {
        await API.reportsUpdatePanel(panelId, { name });
        toast('面板配置已保存', 'success');
        await reload();
        await refreshPanelList(body);
      } catch (err) {
        handleError(err);
      }
    });
  });

  body.querySelectorAll('[data-act="delete-panel"]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const panelId = btn.dataset.panelId;
      const panel = panels.find(p => p.id === panelId);
      if (!confirm(`确定删除面板"${panel?.name || ''}"？所有组件和布局将被删除。`)) return;
      try {
        await API.reportsDeletePanel(panelId);
        await reload();
        await refreshPanelList(body);
      } catch (err) {
        handleError(err);
      }
    });
  });
}
