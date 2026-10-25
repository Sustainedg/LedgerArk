/* ============================================================
 * 设置 · 模块管理（启用 / 停用整个功能模块）
 * ------------------------------------------------------------
 * 这里管的是**整个功能模块**的开关（现有「投资」「分期」「折旧」「定期交易」「分析报表」「待办」六个），不是某个页面里的选项。
 *
 * 与「系统设置」里的数据库切换最大的区别：**点了立刻生效**，不用重启 ——
 * 后端会把该模块的路由从运行期路由表里摘掉 / 装回
 * （`backend/app/core/modules_runtime.py`），前端这边重取一次 meta 就重画菜单。
 * 同时把这个选择写回 config.yaml，让下次启动仍然是它。
 *
 * 关停**不删数据、不清配置**：持仓科目、流水、已选的投资分组全部原样保留，
 * 重新启用后一切复原。这一条是刻意的 —— 一个「顺手点一下」的动作，
 * 不该有不可逆的后果。
 *
 * 四道闸必须一起落（缺一就是「半关停」，接口还在、地址还能进）：
 *   ① 后端摘掉路由 → 关停后 `/api/investment` 是 404，不是 500 也不是空数据；
 *   ② 侧栏不渲染入口；③ 路由 guard 回退总览；④ 设置入口一并消失。
 * 前三道由 meta / registry 负责；第④道**当前落在本文件的 `moduleHTML`** ——
 * 齿轮按钮只在 `m.running && MODULE_SETTINGS[m.id]` 时渲染。（`settings/index.js`
 * 的 `visibleTabs` 里那条 `module` 过滤是留给**将来的**模块设置标签的，
 * `SETTINGS_TABS` 现在一条都不带 `module`，所以它无数据可命中。）
 *
 * ⚠️ 历史注：ai_panel 时代它还多一道「全局悬浮头像」闸（global-chat.js
 *    自己 moduleEnabled 早退），2026-10-20 去 AI 化删掉该入口后不复存在。
 * ============================================================ */
import { $, escapeHtml } from '../../core/dom.js';
import { openModal } from '../../core/modal.js';
import { MODULES } from '../../core/store.js';
import { mountSetInvestment } from '../../views/investment/settings.js';
import { mountSetReports } from '../../views/settings/reports.js';
import { mountSetAi } from '../../views/settings/ai.js';

const MODULE_SETTINGS = {
  investment: { label: '投资设置', mount: mountSetInvestment },
  reports: { label: '报表中心设置', mount: mountSetReports },
  ai_assistant: { label: 'AI 助手设置', mount: mountSetAi },
};

/**
 * 单个模块的卡片。
 *
 * 复用 `.db-opt` 那套样式：它本来就是「一个选项 + 右侧动作」的通用形状
 * （驱动切换在用），再复制一份 CSS 只会多一处要同步的视觉规则。
 */
function moduleHTML(m) {
  const badge = m.running
    ? '<span class="badge accent">已启用</span>'
    : '<span class="badge">已停用</span>';
  // 热切换是立刻生效的，所以这个徽标只在「手改了 config.yaml 没重启」时出现
  const pending = m.pending ? '<span class="badge warn">与配置文件不一致（重启后按配置文件）</span>' : '';

  let btn;
  if (m.locked) {
    const label = m.system ? '系统级' : (m.personalOnly ? '仅个人账本' : (m.enterpriseOnly ? '仅企业账本' : '环境变量接管中'));
    btn = `<button class="btn sm" disabled title="${escapeHtml(m.lockHint)}">${label}</button>`;
  } else if (m.running) {
    btn = `<button class="btn sm danger" data-act="module-toggle"
        data-module="${m.id}">停用</button>`;
  } else {
    btn = `<button class="btn sm primary" data-act="module-toggle"
        data-module="${m.id}">启用</button>`;
  }

  return `<div class="db-opt ${m.running ? 'on' : ''}">
    <div class="db-opt-main">
      <div class="db-opt-t"><strong>${escapeHtml(m.label)}</strong>${badge}${pending}</div>
      <div class="muted small">${escapeHtml(m.summary)}</div>
      <div class="muted small">${
        m.locked
          ? escapeHtml(m.impact)
          : m.running
            ? `关闭后：${escapeHtml(m.impact)}`
            : '当前已关闭。<b>启用后</b>菜单入口与设置入口会立刻回来，数据一直都在。'}</div>
      ${m.envLocked ? `<div class="muted small">${escapeHtml(m.lockHint)}</div>` : ''}
    </div>
    <div class="db-opt-act">
      ${m.running && MODULE_SETTINGS[m.id] ? `<button class="iconbtn" data-act="module-settings" data-module="${m.id}" title="${MODULE_SETTINGS[m.id].label}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:16px;height:16px"><path d="M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg></button>` : ''}
      ${m.running && m.entry ? `<a class="btn sm" href="${m.entry}">前往</a>` : ''}
      ${btn}
    </div>
  </div>`;
}

export function mountSetModules(body) {
  const info = MODULES;
  if (!info) { body.innerHTML = '<div class="empty">加载中…</div>'; return; }

  const items = info.modules || [];

  body.innerHTML = `
    ${info.envLockHint ? `
      <div class="notice warn" style="margin-bottom:14px">
        <strong>部分模块由环境变量接管。</strong>${escapeHtml(info.envLockHint)}
      </div>` : ''}

    <div class="card">
      <div class="card-h">
        <h3>功能模块</h3>
        <span class="muted small">已启用 ${info.enabledCount} / ${info.count}</span>
      </div>
      <div class="muted small" style="margin-bottom:10px">
        关掉一个模块 = 它的<b>菜单入口、页面、设置标签与接口一起消失</b>，
        但<b>账本数据一个字都不删</b>。开关<b>点击立即生效</b>，无需重启。
      </div>
      <div class="col" style="gap:10px">
        ${items.map(moduleHTML).join('')}
      </div>
      <div class="sep"></div>
      <div class="muted small">
        选择会写回配置文件 <code>${escapeHtml(info.configPath)}</code>，重启后仍然是它。
      </div>
    </div>
  `;

  body.querySelectorAll('[data-act="module-settings"]').forEach(btn => {
    btn.addEventListener('click', () => {
      const mid = btn.dataset.module;
      const cfg = MODULE_SETTINGS[mid];
      if (!cfg) return;
      openModal({
        title: cfg.label,
        large: true,
        body: '<div id="module-settings-body"></div>',
        onMount: (scope) => {
          const modalBody = $('#module-settings-body', scope);
          if (modalBody) cfg.mount(modalBody);
        },
      });
    });
  });
}
