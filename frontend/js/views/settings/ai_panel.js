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

export async function mountSetAiPanel(body) {
  const s = DB.settings || {};
  const llmProvider = LLM_FIELDS[s.aiPanelLlmProvider] ? s.aiPanelLlmProvider : 'openai';

  let panels = [];
  try {
    const resp = await API.aiPanel();
    panels = resp.panels || [];
  } catch (e) {
    panels = [];
  }

  const f = LLM_FIELDS[llmProvider];
  const m = LLM_META[llmProvider];
  const cur = {
    key: s[f.key] || '',
    model: s[f.model] || '',
    base: s[f.base] || '',
  };

  body.innerHTML = `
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

  bindPanelManagement(body, panels);
  bindLLMConfig(body, f, m, llmProvider);
}

function renderPanelRow(panel) {
  const iconOptions = Object.entries(PANEL_ICONS).map(([key, ic]) => `
    <option value="${key}" ${panel.icon === key ? 'selected' : ''}>${ic.label}</option>
  `).join('');

  const widgetCount = (panel.widgets || []).length;
  const canDelete = true;

  return `
    <div class="ai-panel-row" data-panel-id="${escapeHtml(panel.id)}">
      <div class="ai-panel-row-icon">
        <svg viewBox="0 0 24 24" fill="currentColor" width="20" height="20">
          ${(PANEL_ICONS[panel.icon] || PANEL_ICONS.layers).svg}
        </svg>
      </div>
      <div class="ai-panel-row-fields">
        <input type="text" class="input ai-panel-name-field"
          value="${escapeHtml(panel.name || '')}" maxlength="32"
          placeholder="面板名称" data-field="name" />
        <select class="input ai-panel-icon-field" data-field="icon">
          ${iconOptions}
        </select>
      </div>
      <div class="ai-panel-row-info">
        <span class="muted small">${widgetCount} 个组件</span>
      </div>
      <div class="ai-panel-row-actions">
        <button class="btn" data-act="save-panel" data-panel-id="${escapeHtml(panel.id)}">保存</button>
        <a class="btn" href="#/ai_panel_${escapeHtml(panel.id)}">打开</a>
        ${canDelete ? `<button class="btn danger" data-act="delete-panel" data-panel-id="${escapeHtml(panel.id)}">删除</button>` : ''}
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
      await reload();
    } catch (err) {
      handleError(err);
    }
  });

  body.querySelectorAll('[data-act="save-panel"]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const panelId = btn.dataset.panelId;
      const row = body.querySelector(`.ai-panel-row[data-panel-id="${panelId}"]`);
      if (!row) return;
      const name = row.querySelector('[data-field="name"]').value.trim();
      const icon = row.querySelector('[data-field="icon"]').value;
      try {
        await API.aiPanelUpdatePanel(panelId, { name, icon });
        toast('面板配置已保存', 'success');
        await reload();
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
