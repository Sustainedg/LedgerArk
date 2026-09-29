/* ============================================================
 * 设置 · AI 分析面板
 * ------------------------------------------------------------
 * 配置项：模块名称、LLM 服务商、API Key、模型名称、API 地址、面板操作
 * 样式与 investment/settings.js、appearance.js 保持一致
 *
 * LLM 凭据**按服务商分开存**（后端 settings 表的 ai_panel_<provider>_* 六列）：
 * 两家要的地址 / 模型 / 要不要 key 都不一样，共用一组字段的话，
 * 从 OpenAI 切到本地模型会把 api.openai.com 一起带过去 ——
 * 现象是「切了 provider 就连不上」，而两边字段单看都对。
 * ============================================================ */
import { $, escapeHtml } from '../../core/dom.js';
import { API } from '../../core/api.js';
import { DB } from '../../core/store.js';
import { handleError, toast } from '../../core/notify.js';
import { reload } from '../../core/session.js';

/* provider → settings 里那三列的 camelCase 名。**与后端
   `routers/ai_panel.py::LLM_FIELDS` 一一对应**，改一边记得改另一边
   （后端那张表是 python 字段名，这里是下发名，没法共享一个常量）。 */
const LLM_FIELDS = {
  openai: { key: 'aiPanelOpenaiApiKey', model: 'aiPanelOpenaiModel', base: 'aiPanelOpenaiBaseUrl' },
  local: { key: 'aiPanelLocalApiKey', model: 'aiPanelLocalModel', base: 'aiPanelLocalBaseUrl' },
};

/* 每个 provider 的提示文案。占位符直接写出内置默认值，
   让「留空会怎样」一眼可见 —— 不写的话用户只能靠猜。 */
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

export function mountSetAiPanel(body) {
  const s = DB.settings || {};
  const panelName = s.aiPanelName || 'AI 分析';
  const llmProvider = LLM_FIELDS[s.aiPanelLlmProvider] ? s.aiPanelLlmProvider : 'openai';
  const layout = s.aiPanelLayout;
  const widgets = s.aiPanelWidgets;
  const hasContent = Array.isArray(widgets) && widgets.length > 0;

  // 回填当前 provider 已保存的凭据（未配过的列是 null ⇒ 空框 + 提示）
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
        await reload();   // 重绘后本卡片会回填新 provider 自己的那份配置
      } catch (err) {
        handleError(err);
      }
    });
  });

  // 保存配置：三个框**全部原样提交**，空框提交空串 ⇒ 后端归一成 NULL ⇒ 回落环境变量。
  // 也就是说「清空 = 删掉这条设置」，与提示文案一致，不需要「留空 = 不改」那种
  // 猜心思的语义（那种写法一旦猜错，就是静默把用户存在库里的 key 抹掉）。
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
