/* ============================================================
 * 设置 · AI 分析面板
 * ------------------------------------------------------------
 * 配置项：模块名称、LLM 服务商、API Key、模型名称、面板操作
 * 样式与 investment/settings.js、appearance.js 保持一致
 * ============================================================ */
import { $, escapeHtml } from '../../core/dom.js';
import { API } from '../../core/api.js';
import { DB } from '../../core/store.js';
import { handleError } from '../../core/notify.js';
import { reload } from '../../core/session.js';

export function mountSetAiPanel(body) {
  const s = DB.settings || {};
  const panelName = s.aiPanelName || 'AI 分析';
  const llmProvider = s.aiPanelLlmProvider || 'openai';
  const layout = s.aiPanelLayout;
  const widgets = s.aiPanelWidgets;
  const hasContent = Array.isArray(widgets) && widgets.length > 0;

  body.innerHTML = `
    <div class="card" style="margin-bottom:14px">
      <div class="card-h">
        <h3>模块名称</h3>
        <span class="muted small">自定义侧栏与页面标题中显示的名称</span>
      </div>
      <div class="field">
        <input type="text" id="ai-panel-name-input" class="input"
          value="${escapeHtml(panelName)}" maxlength="32" placeholder="AI 分析" />
      </div>
      <div class="row" style="gap:8px;margin-top:10px">
        <button class="btn primary" data-act="save-name">保存名称</button>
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
      </div>

      <div class="sep"></div>

      <div class="field">
        <label>API Key ${llmProvider === 'openai' ? '(OpenAI)' : '(可选)'}</label>
        <input type="password" id="ai-panel-api-key" class="input"
          placeholder="${llmProvider === 'openai' ? 'sk-...' : '本地模型通常不需要'}"
          value="" />
        <div class="muted small" style="margin-top:4px">
          ${llmProvider === 'openai'
            ? '通过环境变量 OPENAI_API_KEY 设置，或在此输入（仅当前会话有效）'
            : '本地模型（如 Ollama）通常不需要 API Key'}
        </div>
      </div>

      <div class="sep"></div>

      <div class="field">
        <label>模型名称</label>
        <input type="text" id="ai-panel-model-name" class="input"
          placeholder="${llmProvider === 'openai' ? 'gpt-4o-mini' : 'qwen2.5'}"
          value="" />
        <div class="muted small" style="margin-top:4px">
          ${llmProvider === 'openai'
            ? '默认 gpt-4o-mini，可选 gpt-4o、gpt-4o-mini 等'
            : '默认 qwen2.5，取决于本地安装的模型'}
        </div>
      </div>

      <div class="sep"></div>

      <div class="field">
        <label>API 地址</label>
        <input type="text" id="ai-panel-base-url" class="input"
          placeholder="${llmProvider === 'openai' ? 'https://api.openai.com/v1' : 'http://127.0.0.1:11434/v1'}"
          value="" />
        <div class="muted small" style="margin-top:4px">
          ${llmProvider === 'openai'
            ? '默认 https://api.openai.com/v1，可改为代理地址'
            : '默认 http://127.0.0.1:11434/v1（Ollama）'}
        </div>
      </div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div class="card-h">
        <h3>面板操作</h3>
        <span class="muted small">管理已生成的 Widget 布局</span>
      </div>

      <div class="field">
        <label>当前状态</label>
        <div class="muted small">
          ${hasContent
            ? `面板上有 <b>${widgets.length}</b> 个组件。`
            : '面板为空，可通过 AI 对话或手动添加组件。'}
          ${Array.isArray(layout) && layout.length
            ? `布局已保存（${layout.length} 个位置）。`
            : '尚未保存布局。'}
        </div>
      </div>

      <div class="sep"></div>

      <div class="row" style="gap:8px">
        <button class="btn danger" data-act="clear-panel" ${hasContent ? '' : 'disabled'}>
          清空面板
        </button>
        <a class="btn" href="#/ai_panel" style="margin-left:auto">去 AI 分析面板 →</a>
      </div>
    </div>
  `;

  body.querySelector('[data-act="save-name"]')?.addEventListener('click', async () => {
    const name = $('#ai-panel-name-input').value.trim();
    if (!name) return;
    try {
      await API.updateSettings({ aiPanelName: name });
      await reload();
    } catch (err) {
      handleError(err);
    }
  });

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

  body.querySelector('[data-act="clear-panel"]')?.addEventListener('click', async () => {
    if (!confirm('确定清空面板上所有组件？布局和 Widget 配置将被删除。')) return;
    try {
      await API.aiPanelClearLayout();
      await reload();
    } catch (err) {
      handleError(err);
    }
  });
}
