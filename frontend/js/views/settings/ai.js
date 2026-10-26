/* ============================================================
 * 设置 · AI 助手
 * ------------------------------------------------------------
 * ① Agent 框架选择 —— 选项与字段**由后端下发**（GET /api/ai-assistant/frameworks），
 *    前端不写死框架名：后端加一个框架，这里自动出现。
 * ② 按所选框架动态渲染配置表单（框架声明自己需要哪些 key）。
 * ③ 连接测试（按框架各测各的）+ 高级设置 + 会话管理。
 *
 * 凭据存账本级 module_settings（与 Bark / 报表面板同一套）。
 * ============================================================ */
import { API } from '../../core/api.js';
import { $, escapeHtml } from '../../core/dom.js';
import { handleError, toast } from '../../core/notify.js';
import { reload } from '../../core/session.js';
import { DB } from '../../core/store.js';
import { refreshAiAppearance } from '../../core/ai-assistant.js';
import {
  getAppearances, getActiveAppearanceId, setActiveAppearance,
  renderAppearance, loadAllAppearances,
  ASSISTANT_SIZE, getAssistantSizePx, setAssistantSizePx,
} from '../../core/ai-mascots.js';
import { initMascot3D } from '../../core/ai-mascot3d.js';

/* 后端 SettingsPatch 的字段名（camelCase）→ 本页输入控件的 id */
const FIELD_ID = (key) => 'ai-f-' + key;

/** 框架字段键在**后端是 snake_case**（`ai_base_url`，它就是 module_settings 的原键名），
 *  而 `SettingsPatch` 的入参别名与 `GET /api/settings` 的出参都是 **camelCase**
 *  （`aiBaseUrl`）。两处都要转 —— 少转一次就是「显示空白 / 保存不生效」而不报错。 */
const toCamel = k => String(k).replace(/_([a-z])/g, (_, c) => c.toUpperCase());

/** 框架的「驱动方式」徽标：`kind` 由后端注册表下发。
 *  加一个新 kind 时在这里补一行 —— 补漏了**不会报错**，只是显示成 HTTP（误导），
 *  所以宁可显式列全，也别写成一个 if/else 猜。 */
const KIND_TAGS = {
  http_chat: 'HTTP',
  subprocess: '子进程',
  acp_ws: 'ACP · WebSocket',
  builtin: '内置',
};

/** 把后端下发的字段定义渲染成一个输入控件。 */
function renderField(f, value) {
  const id = FIELD_ID(f.key);
  const ph = escapeHtml(f.placeholder || '');
  const hint = f.hint ? `<div class="muted small">${escapeHtml(f.hint)}</div>` : '';
  if (f.type === 'password') {
    const configured = !!value;
    return `<div class="field">
      <label>${escapeHtml(f.label)}${f.required ? ' <span style="color:var(--red)">*</span>' : ''}</label>
      <input class="input" id="${id}" type="password" placeholder="${configured ? '已配置（输入新值覆盖，留空保持不变）' : ph}" value="">
      ${hint}
    </div>`;
  }
  if (f.type === 'number') {
    return `<div class="field">
      <label>${escapeHtml(f.label)}</label>
      <input class="input" id="${id}" type="number" placeholder="${ph}" value="${value != null ? escapeHtml(String(value)) : ''}">
      ${hint}
    </div>`;
  }
  return `<div class="field">
    <label>${escapeHtml(f.label)}${f.required ? ' <span style="color:var(--red)">*</span>' : ''}</label>
    <input class="input" id="${id}" type="text" placeholder="${ph}" value="${value != null ? escapeHtml(String(value)) : ''}">
    ${hint}
  </div>`;
}

/** 读回当前表单里该框架的全部字段（password 留空 ⇒ 不提交 ⇒ 后端保持原值）。 */
function readFrameworkFields(frame) {
  const payload = {};
  for (const f of frame.fields) {
    const el = $('#' + FIELD_ID(f.key));
    if (!el) continue;
    const raw = el.value;
    const key = toCamel(f.key);              // → SettingsPatch 的别名（camelCase）
    if (f.type === 'password') {
      if (String(raw || '').trim()) payload[key] = raw;   // 留空 = 不改
    } else if (f.type === 'number') {
      if (String(raw || '').trim()) payload[key] = parseInt(raw, 10);
    } else {
      payload[key] = raw;
    }
  }
  return payload;
}

export async function mountSetAi(body) {
  const s = DB.settings || {};

  // 框架清单来自后端；取不到就退化成「只有 OpenAI」的单框架视图，页面照样能用
  let fwList = [];
  let current = s.aiFramework || 'openai';
  try {
    const res = await API.aiFrameworks();
    fwList = res.frameworks || [];
    current = res.current || current;
  } catch {
    fwList = [{
      id: 'openai', label: 'OpenAI 兼容接口', kind: 'http_chat', tools: true,
      summary: '（框架清单加载失败，暂只显示此框架）', available: true, unavailableReason: '',
      fields: [
        { key: 'ai_base_url', label: 'API Base URL', type: 'text', placeholder: 'https://api.openai.com/v1' },
        { key: 'ai_api_key', label: 'API Key', type: 'password', placeholder: 'sk-...', required: true },
        { key: 'ai_model', label: '模型', type: 'text', placeholder: 'gpt-4o-mini' },
      ],
    }];
  }
  if (!fwList.some(f => f.id === current)) current = (fwList[0] || {}).id || 'openai';

  const temp = s.aiTemperature != null ? s.aiTemperature : 0.7;
  const systemPrompt = s.aiSystemPrompt || '';
  // 会话超时自动新开（默认开 / 60 分钟）
  const autoNew = s.aiAutoNewSession !== false;
  const autoNewMins = s.aiAutoNewSessionMins != null ? s.aiAutoNewSessionMins : 60;

  const frameCards = fwList.map(f => {
    const sel = f.id === current ? ' selected' : '';
    const un = f.available ? '' : ' un';
    const badge = f.available
      ? `<span class="ai-fw-tag">${KIND_TAGS[f.kind] || 'HTTP'}</span>`
      : '<span class="ai-fw-tag warn">不可用</span>';
    const toolsTag = f.tools ? '<span class="ai-fw-tag ok">自带账本工具</span>' : '';
    return `<button type="button" class="ai-fw-card${sel}${un}" data-fw="${escapeHtml(f.id)}">
      <div class="ai-fw-head"><span class="ai-fw-name">${escapeHtml(f.label)}</span>${badge}${toolsTag}</div>
      <div class="ai-fw-sum">${escapeHtml(f.summary || '')}</div>
      ${f.available ? '' : `<div class="ai-fw-warn">${escapeHtml(f.unavailableReason || '当前不可用')}</div>`}
    </button>`;
  }).join('');

  /* ---- 助手形象（mascot / icon 注册表，见 core/ai-mascots.js）----
     形象是全局 UI 偏好（localStorage），不走后端 API —— 与悬浮球位置 / 面板尺寸同类。
     选中即写键 + refreshAiAppearance() 重画悬浮球与消息头像，无需 reload。

     🚨 形象文件是**懒加载**的：首屏只下载了当前选中的那只，另外五只
        要等本页打开（或面板内选择器打开）才 `import()`。所以卡片清单必须
        **先 await 再渲染** —— 反过来写，六张卡会拿到六块空画布
        （卡片在、名字在，就是没图，且不报任何错）。 */
  await loadAllAppearances();
  const apList = getAppearances();
  const apActive = getActiveAppearanceId();
  const apCards = apList.map(a => {
    const active = a.id === apActive ? ' selected' : '';
    const preview = renderAppearance(a.id, a.kind === 'mascot' ? 64 : 32);
    return '<button type="button" class="ai-ap-card' + active + '" data-ap="' + escapeHtml(a.id) + '">'
      + '<span class="ai-ap-preview">' + preview + '</span>'
      + '<span class="ai-ap-name">' + escapeHtml(a.label) + '</span>'
      + '<span class="ai-ap-desc">' + escapeHtml(a.description || '') + '</span>'
      + '</button>';
  }).join('');

  /* ---- 助手大小（悬浮球尺寸，滑轨，2026-10-25）----
     一个滑轨直接把像素从 44 拖到 104，右边跟着显示当前 px。
     拖动时只改数字读数；松手（change）才落盘 + 重画悬浮球。 */
  const szPx = getAssistantSizePx();
  const szSlider =
    '<div class="ai-sz-wrap">' +
    '<div class="ai-sz-head">' +
    '<span class="ai-sz-title">助手大小</span>' +
    '<span class="ai-sz-readout"><b id="ai-sz-num">' + szPx + '</b> px' +
    '<span class="muted small"> · 只影响右下角悬浮球</span></span>' +
    '</div>' +
    '<div class="ai-sz-row">' +
    '<span class="ai-sz-end">小</span>' +
    '<input type="range" class="ai-sz-range" id="ai-sz-range" min="' + ASSISTANT_SIZE.min
    + '" max="' + ASSISTANT_SIZE.max + '" step="' + ASSISTANT_SIZE.step
    + '" value="' + szPx + '" aria-label="助手大小（像素）">' +
    '<span class="ai-sz-end">大</span>' +
    '</div>' +
    '</div>';

  body.innerHTML =
    '<div class="card" style="margin-bottom:14px">' +
    '<div class="card-h"><h3>助手形象</h3><span class="muted small">悬浮球 · 消息头像 · 欢迎页共用</span></div>' +
    '<div class="muted small" style="margin-bottom:12px">选择 AI 助手的长相。六只吉祥物都会动：在悬浮球上轻轻呼吸、摇耳朵、眨眼、追着指针看。</div>' +
    '<div class="ai-ap-list">' + apCards + '</div>' +
    szSlider +
    '</div>' +

    '<div class="card" style="margin-bottom:14px">' +
    '<div class="card-h"><h3>Agent 框架</h3></div>' +
    '<div class="muted small" style="margin-bottom:12px">选择由谁来驱动 AI 助手。切换后下方表单会显示该框架需要的配置项。</div>' +
    `<div class="ai-fw-list">${frameCards}</div>` +
    '</div>' +

    '<div class="card" style="margin-bottom:14px" id="ai-fw-config">' +
    '<div class="card-h"><h3 id="ai-fw-config-title">框架配置</h3></div>' +
    '<div id="ai-fw-fields"></div>' +
    '<div class="field">' +
    '<button class="btn" id="ai-save-btn">保存配置</button>' +
    '<button class="btn ghost" id="ai-test-btn" style="margin-left:8px">测试连接</button>' +
    '<span id="ai-test-result" style="margin-left:12px"></span>' +
    '</div>' +
    '</div>' +

    '<div class="card" style="margin-bottom:14px">' +
    '<div class="card-h"><h3>高级设置</h3></div>' +
    '<div class="field">' +
    `<label>采样温度： <span id="ai-temp-val">${temp}</span>（仅「OpenAI 兼容接口」框架使用）</label>` +
    `<input type="range" id="ai-temperature" min="0" max="2" step="0.1" value="${temp}" style="width:100%">` +
    '<div class="muted small">0 = 确定性输出，2 = 高随机性。推荐 0.7。</div>' +
    '</div>' +
    '<div class="field">' +
    '<label>自定义系统提示词（可选）</label>' +
    `<textarea class="input" id="ai-system-prompt" rows="4" placeholder="留空使用默认提示词" style="width:100%;font-family:inherit">${escapeHtml(systemPrompt)}</textarea>` +
    '<div class="muted small">覆盖 AI 助手的默认人设与规则。留空则使用内置默认。</div>' +
    '</div>' +
    '<div class="field"><button class="btn" id="ai-save-advanced-btn">保存高级设置</button></div>' +
    '</div>' +

    '<div class="card" style="margin-bottom:14px">' +
    '<div class="card-h"><h3>会话超时自动新开</h3></div>' +
    '<div class="field">' +
    `<label><input type="checkbox" id="ai-auto-new"${autoNew ? ' checked' : ''}> 点击 AI 图标时，若当前会话已超过设定时间，自动开一条新会话</label>` +
    '</div>' +
    '<div class="field">' +
    `<label>超时阈值（分钟）：<input class="input" type="number" id="ai-auto-new-mins" min="1" max="10080" step="1" value="${autoNewMins}" style="width:90px;margin-left:6px"></label>` +
    '<div class="muted small">上次活动距今超过这个值就视为「旧会话」。默认 60 分钟。不影响待办提醒的展示。</div>' +
    '</div>' +
    '<div class="field"><button class="btn" id="ai-save-auto-new-btn">保存</button></div>' +
    '</div>' +

    '<div class="card">' +
    '<div class="card-h"><h3>会话管理</h3></div>' +
    '<div class="muted small" style="margin-bottom:12px">AI 助手的对话历史存在当前账本的配置中。清除后不可恢复。</div>' +
    '<div class="field"><button class="btn ghost" id="ai-clear-conversations-btn">清除所有对话历史</button></div>' +
    '</div>';

  let selected = current;

  /** 按框架渲染它自己的字段。**保存按钮只在字段渲染后绑定**。 */
  function renderFrameFields() {
    const f = fwList.find(x => x.id === selected) || fwList[0];
    const title = $('#ai-fw-config-title');
    if (title) title.textContent = f.label + ' · 配置';
    const holder = $('#ai-fw-fields');
    if (!holder) return;
    if (!f.fields || !f.fields.length) {
      holder.innerHTML = '<div class="muted small">该框架无需额外配置。</div>';
      return;
    }
    holder.innerHTML = f.fields.map(x => {
      // 框架配置键是 snake_case（module_settings 的原键名），DB.settings 上是
      // camelCase —— 转一次再取，否则输入框永远显示空白。
      return renderField(x, s[toCamel(x.key)]);
    }).join('');
  }

  /* 形象卡里的 3D 吉祥物画布需要 DOM 就位后初始化（当前六张卡全是吉祥物，都有画布）。 */
  initMascot3D(body);

  renderFrameFields();

  // 助手形象切换：写 localStorage + 就地重画悬浮球 / 消息头像，不 reload。
  body.querySelectorAll('.ai-ap-card').forEach(btn => {
    btn.addEventListener('click', () => {
      const id = btn.dataset.ap;
      setActiveAppearance(id);
      body.querySelectorAll('.ai-ap-card').forEach(b => b.classList.toggle('selected', b.dataset.ap === id));
      refreshAiAppearance();
      const a = apList.find(x => x.id === id);
      toast('已切换为' + (a ? a.label : id), 'success');
    });
  });

  /* 助手大小滑轨。
     input：读值 → 落盘 → 改数字；
     change：松手才 refreshAiAppearance() —— 它会重写悬浮球 innerHTML，拖动中每格
     都来一次等于每格新建一个 WebGL 上下文，滑一趟就顶爆上限。 */
  const szRange = $('#ai-sz-range');
  if (szRange) {
    const paint = (px) => {
      const num = $('#ai-sz-num');
      if (num) num.textContent = px;
    };
    szRange.addEventListener('input', () => {
      const px = parseInt(szRange.value, 10) || ASSISTANT_SIZE.def;
      setAssistantSizePx(px);
      paint(px);
    });
    szRange.addEventListener('change', () => {
      refreshAiAppearance();
    });
  }

  // 框架切换
  body.querySelectorAll('.ai-fw-card').forEach(btn => {
    btn.addEventListener('click', () => {
      selected = btn.dataset.fw;
      body.querySelectorAll('.ai-fw-card').forEach(b => b.classList.toggle('selected', b.dataset.fw === selected));
      const el = $('#ai-test-result'); if (el) el.innerHTML = '';
      renderFrameFields();
    });
  });

  // 温度滑块实时显示
  const tempSlider = $('#ai-temperature');
  const tempVal = $('#ai-temp-val');
  if (tempSlider && tempVal) tempSlider.addEventListener('input', () => { tempVal.textContent = tempSlider.value; });

  /** 本次提交的载荷：框架 id + 该框架的字段（**保存按钮每次重新取元素**）。 */
  function buildPayload() {
    const f = fwList.find(x => x.id === selected) || fwList[0];
    return { aiFramework: selected, ...readFrameworkFields(f) };
  }

  // 保存配置
  $('#ai-save-btn').addEventListener('click', async () => {
    try {
      await API.updateSettings(buildPayload());
      toast('AI 配置已保存', 'success');
      await reload();
    } catch (err) { handleError(err); }
  });

  // 测试连接
  // 🚨 全程**不调 reload()**：reload() 会 requestRender() 重绘整个设置页，
  //    结果容器 #ai-test-result 会变成**游离节点** —— 后面再往里写，页面上
  //    一个字都不会变（用户看到的正是「点了没反应」）。测试结果就地写。
  $('#ai-test-btn').addEventListener('click', async () => {
    const btn = $('#ai-test-btn');
    const setResult = (html) => { const el = $('#ai-test-result'); if (el) el.innerHTML = html; };
    setResult('<span class="muted small">测试中…（最长约 10 秒）</span>');
    if (btn) btn.disabled = true;
    try {
      await API.updateSettings(buildPayload());   // 先保存，保证测的是这份配置
      const res = await API.aiTest();
      if (res.ok) {
        setResult('<span style="color:var(--green)">✓ ' + escapeHtml(String(res.reply || '连接成功').slice(0, 80)) + '</span>');
      } else {
        setResult('<span style="color:var(--red)">✗ ' + escapeHtml(res.error || '连接失败') + '</span>');
      }
    } catch (err) {
      setResult('<span style="color:var(--red)">✗ ' + escapeHtml(err.message || String(err)) + '</span>');
    } finally {
      if (btn) btn.disabled = false;
    }
  });

  // 保存高级设置
  $('#ai-save-advanced-btn').addEventListener('click', async () => {
    try {
      await API.updateSettings({
        aiTemperature: parseFloat($('#ai-temperature').value),
        aiSystemPrompt: $('#ai-system-prompt').value,
      });
      toast('高级设置已保存', 'success');
      await reload();
    } catch (err) { handleError(err); }
  });

  // 保存「会话超时自动新开」
  $('#ai-save-auto-new-btn').addEventListener('click', async () => {
    try {
      const mins = parseInt($('#ai-auto-new-mins').value, 10);
      if (!(mins > 0)) { toast('超时阈值需为正整数（分钟）', 'error'); return; }
      await API.updateSettings({
        aiAutoNewSession: $('#ai-auto-new').checked,
        aiAutoNewSessionMins: mins,
      });
      toast('已保存', 'success');
      await reload();
    } catch (err) { handleError(err); }
  });

  // 清除对话历史
  $('#ai-clear-conversations-btn').addEventListener('click', async () => {
    if (!confirm('确定清除所有 AI 对话历史？此操作不可撤销。')) return;
    try {
      await API.aiClearConversations();
      toast('对话历史已清除', 'success');
    } catch (err) { handleError(err); }
  });
}