/* ============================================================
 * 设置 · AI 分析面板（多面板管理）
 * ------------------------------------------------------------
 * 配置项：
 *   1. 面板管理 — 创建/删除/改名/改图标
 *   2. LLM 服务配置 — 服务商、API Key、模型名称、API 地址
 * ============================================================ */
import { $, escapeHtml } from '../../core/dom.js';
import { API } from '../../core/api.js';
import { DB } from '../../core/store.js';
import { handleError, toast } from '../../core/notify.js';
import { reload } from '../../core/session.js';
import { PANEL_ICONS } from '../../core/catalog.js';

const LLM_FIELDS = {
  openai: { key: 'aiPanelOpenaiApiKey', model: 'aiPanelOpenaiModel', base: 'aiPanelOpenaiBaseUrl' },
  local: { key: 'aiPanelLocalApiKey', model: 'aiPanelLocalModel', base: 'aiPanelLocalBaseUrl' },
};

const LLM_META = {
  openai: {
    lbl: 'OpenAI',
    keyPh: 'sk-...',
    modelPh: 'gpt-4o-mini',
    basePh: 'https://api.openai.com/v1',
    keyHint: '留空则用 OPENAI_API_KEY 环境变量',
    modelHint: '留空则用 OPENAI_MODEL 环境变量或 gpt-4o-mini',
    baseHint: '留空则用 OPENAI_BASE_URL 环境变量或 api.openai.com（可换成代理地址）',
  },
  local: {
    lbl: '本地模型',
    keyPh: '本地模型通常不需要',
    modelPh: 'qwen2.5',
    basePh: 'http://127.0.0.1:11434/v1',
    keyHint: 'Ollama 不用填；vLLM / one-api 这类网关需要才填',
    modelHint: '留空则用 LOCAL_LLM_MODEL 环境变量或 qwen2.5',
    baseHint: '留空则用 LOCAL_LLM_BASE_URL 环境变量或 127.0.0.1:11434（Ollama）',
  },
};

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
 * （面板区 `refreshPanelList`，服务商整块 `mountSetAiPanel`），`reload()` 只负责背景页。
 */
export async function mountSetAiPanel(body) {
  const panels = await fetchPanels();
  const s = DB.settings || {};
  const llmProvider = LLM_FIELDS[s.aiPanelLlmProvider] ? s.aiPanelLlmProvider : 'openai';

  const f = LLM_FIELDS[llmProvider];
  const m = LLM_META[llmProvider];
  const cur = {
    key: s[f.key] || '',
    model: s[f.model] || '',
    base: s[f.base] || '',
  };

  body.innerHTML = panelCardHtml(panels) + llmCardHtml(llmProvider, cur, m);

  bindPanelManagement(body, panels);
  bindLLMConfig(body, f, m, llmProvider);
}

/** 取最新面板列表。弹窗内一律**重新取**，不看 `DB.settings` 里那份快照。 */
async function fetchPanels() {
  try {
    const resp = await API.aiPanel();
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

      <div class="ai-panel-list" id="ai-panel-list">
        ${panels.map(p => renderPanelRow(p)).join('')}
      </div>

      <div class="sep"></div>

      <div class="row" style="gap:8px">
        <button class="btn primary" data-act="add-panel">+ 创建新面板</button>
      </div>
    </div>
  `;
}

function llmCardHtml(llmProvider, cur, m) {
  return `
    <div class="card" style="margin-bottom:14px">
      <div class="card-h">
        <h3>LLM 服务配置</h3>
        <span class="muted small">AI 对话背后的语言模型</span>
      </div>

      <div class="field">
        <label>服务商</label>
        <div class="row" style="gap:8px">
          <button class="btn ${llmProvider === 'openai' ? 'primary' : ''}"
            data-act="set-provider" data-v="openai">OpenAI</button>
          <button class="btn ${llmProvider === 'local' ? 'primary' : ''}"
            data-act="set-provider" data-v="local">本地模型</button>
        </div>
        <div class="muted small" style="margin-top:4px">
          两个服务商各存一份配置，互不覆盖。
        </div>
      </div>

      <div class="sep"></div>

      <div class="field">
        <label>API Key ${llmProvider === 'openai' ? '(OpenAI)' : '(可选)'}</label>
        <input type="password" id="ai-panel-api-key" class="input"
          placeholder="${escapeHtml(m.keyPh)}" autocomplete="new-password"
          value="${escapeHtml(cur.key)}" />
        <div class="muted small" style="margin-top:4px">${escapeHtml(m.keyHint)}</div>
      </div>

      <div class="sep"></div>

      <div class="field">
        <label>模型名称</label>
        <input type="text" id="ai-panel-model-name" class="input"
          placeholder="${escapeHtml(m.modelPh)}" value="${escapeHtml(cur.model)}" />
        <div class="muted small" style="margin-top:4px">${escapeHtml(m.modelHint)}</div>
      </div>

      <div class="sep"></div>

      <div class="field">
        <label>API 地址</label>
        <input type="text" id="ai-panel-base-url" class="input"
          placeholder="${escapeHtml(m.basePh)}" value="${escapeHtml(cur.base)}" />
        <div class="muted small" style="margin-top:4px">${escapeHtml(m.baseHint)}</div>
      </div>

      <div class="row" style="gap:8px;margin-top:12px">
        <button class="btn primary" data-act="save-llm">保存配置</button>
        <span class="muted small" style="align-self:center">
          保存 ${escapeHtml(m.lbl)} 这一份；留空的项按上面的回落规则处理。
        </span>
      </div>
      <div class="muted small" style="margin-top:6px">
        密钥以明文存在本机数据库里（与其它设置同一张表），不会被导出到账本备份中。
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
    <div class="ai-panel-row" data-panel-id="${escapeHtml(panel.id)}">
      <div class="ai-panel-row-icon">
        <svg viewBox="0 0 24 24" fill="currentColor" width="20" height="20">
          ${(PANEL_ICONS[panel.icon] || { svg: '' }).svg || `<text x="12" y="16" text-anchor="middle" font-size="14">${escapeHtml(panel.icon || '?')}</text>`}
        </svg>
      </div>
      <div class="ai-panel-row-fields">
        <input type="text" class="input ai-panel-name-field"
          value="${escapeHtml(panel.name || '')}" maxlength="32"
          placeholder="面板名称" data-field="name" />
      </div>
      <div class="ai-panel-row-info">
        <span class="muted small">${widgetCount} 个组件</span>
      </div>
      <div class="ai-panel-row-actions">
        <button class="btn" data-act="pick-icon" data-panel-id="${escapeHtml(panel.id)}">选择图标</button>
        <button class="btn" data-act="save-panel" data-panel-id="${escapeHtml(panel.id)}">保存</button>
        <a class="btn" href="#/ai_panel_${escapeHtml(panel.id)}">打开</a>
        <button class="btn danger" data-act="delete-panel" data-panel-id="${escapeHtml(panel.id)}">删除</button>
      </div>
      <div class="panel-icon-picker" id="panel-icon-picker-${escapeHtml(panel.id)}" style="display:none;">
        <div class="panel-icon-grid">${iconGridHtml}</div>
        <div class="panel-icon-custom">
          <label class="muted small">自定义图标（输入 emoji 或文字）</label>
          <input type="text" class="input" data-field="custom-icon"
            value="${isCustomIcon ? escapeHtml(panel.icon) : ''}" maxlength="4"
            placeholder="如 📊 或 AI" />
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
      await API.aiPanelCreatePanel({ name: name.trim(), icon: 'layers' });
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
  const list = body.querySelector('#ai-panel-list');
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
      const panelId = btn.closest('.ai-panel-row')?.dataset.panelId;
      const icon = btn.dataset.icon;
      if (!panelId || !icon) return;

      const row = body.querySelector(`.ai-panel-row[data-panel-id="${panelId}"]`);
      if (row) {
        row.querySelectorAll('.panel-icon-pick').forEach(b => b.classList.toggle('selected', b === btn));
        const customInput = row.querySelector('[data-field="custom-icon"]');
        if (customInput) customInput.value = '';
      }

      try {
        await API.aiPanelUpdatePanel(panelId, { icon });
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
      const panelId = input.closest('.ai-panel-row')?.dataset.panelId;
      const val = input.value.trim();
      if (!panelId || !val) return;

      try {
        await API.aiPanelUpdatePanel(panelId, { icon: val });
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
      const row = body.querySelector(`.ai-panel-row[data-panel-id="${panelId}"]`);
      if (!row) return;
      const name = row.querySelector('[data-field="name"]').value.trim();
      try {
        await API.aiPanelUpdatePanel(panelId, { name });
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
        await API.aiPanelDeletePanel(panelId);
        await reload();
        await refreshPanelList(body);
      } catch (err) {
        handleError(err);
      }
    });
  });
}

function bindLLMConfig(body, f, m, llmProvider) {
  body.querySelectorAll('[data-act="set-provider"]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const provider = btn.dataset.v;
      try {
        await API.updateSettings({ aiPanelLlmProvider: provider });
        await reload();
        // 换服务商要连字段组一起换（Key/模型/地址三格的值来自不同 provider），
        // 所以这里整块重挂，而不是只重画面板区。
        await mountSetAiPanel(body);
      } catch (err) {
        handleError(err);
      }
    });
  });

  body.querySelector('[data-act="save-llm"]')?.addEventListener('click', async () => {
    try {
      await API.updateSettings({
        [f.key]: $('#ai-panel-api-key').value.trim(),
        [f.model]: $('#ai-panel-model-name').value.trim(),
        [f.base]: $('#ai-panel-base-url').value.trim(),
      });
      await reload();
      toast(`${m.lbl} 配置已保存`, 'success');
    } catch (err) {
      handleError(err);
    }
  });
}
