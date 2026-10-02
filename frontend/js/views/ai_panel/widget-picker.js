/* ============================================================
 * 添加组件弹窗（Widget Picker）
 * ------------------------------------------------------------
 * 两个区域：
 *   1. 手动创建 — 按分类展示组件模板，点击后配置数据源再添加
 *   2. AI 生成 — 展示池中未添加的组件，点击直接添加到面板
 * ============================================================ */
import { $, escapeHtml } from '../../core/dom.js';
import { API } from '../../core/api.js';
import { handleError } from '../../core/notify.js';
import { WIDGET_CATEGORIES, WIDGET_TEMPLATES } from './widgets/index.js';

let pickerOpen = false;
let widgetPool = [];
let onAddWidgetCallback = null;
let currentPanelId = null;

export function setWidgetPool(pool) {
  widgetPool = pool || [];
}

export function setCurrentPanelId(panelId) {
  currentPanelId = panelId;
}

export function getWidgetPool() {
  return widgetPool;
}

export function openWidgetPicker(onAddWidget) {
  if (pickerOpen) return;
  pickerOpen = true;
  onAddWidgetCallback = onAddWidget;
  renderPicker();
}

export function closeWidgetPicker() {
  pickerOpen = false;
  const overlay = $('#widget-picker-overlay');
  if (overlay) overlay.remove();
}

function renderPicker() {
  const overlay = document.createElement('div');
  overlay.id = 'widget-picker-overlay';
  overlay.className = 'widget-picker-overlay';

  overlay.innerHTML = `
    <div class="widget-picker-modal">
      <div class="widget-picker-header">
        <span class="widget-picker-title">添加组件</span>
        <button class="widget-picker-close" id="widget-picker-close-btn">&times;</button>
      </div>
      <div class="widget-picker-body" id="widget-picker-body">
        ${renderPoolSection()}
        ${renderTemplateSection()}
      </div>
    </div>
  `;

  document.body.appendChild(overlay);

  overlay.querySelector('#widget-picker-close-btn').addEventListener('click', closeWidgetPicker);
  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) closeWidgetPicker();
  });

  bindPoolEvents();
  bindTemplateEvents();
}

function renderPoolSection() {
  if (!widgetPool.length) return '';

  const items = widgetPool.map((w, idx) => {
    const cat = Object.values(WIDGET_CATEGORIES).find(c =>
      c.types.includes(w.widgetType)
    );
    const icon = cat?.icon || '📦';
    // `data-pool-idx` 是**定位用的**（下标），`data-wid` 只在调接口时用。
    // 两者都要：曾经只按 id 定位，而池里的 id 由后端补、老数据可能为空，
    // 于是 `find(w => w.id === '')` 恒不命中，点「添加」静默无反应。
    return `
      <div class="widget-pool-item" data-pool-idx="${idx}" data-wid="${escapeHtml(w.id || '')}" data-widget-type="${escapeHtml(w.widgetType)}">
        <span class="widget-pool-icon">${icon}</span>
        <div class="widget-pool-info">
          <div class="widget-pool-name">${escapeHtml(w.title || '')}</div>
          <div class="widget-pool-type">${escapeHtml(cat?.label || w.widgetType)}</div>
        </div>
        <button class="widget-pool-add-btn">添加</button>
      </div>
    `;
  }).join('');

  return `
    <div class="widget-picker-section">
      <div class="widget-picker-section-title">AI 生成（${widgetPool.length} 个待添加）</div>
      <div class="widget-pool-list">${items}</div>
    </div>
  `;
}

function renderTemplateSection() {
  const sections = Object.entries(WIDGET_CATEGORIES).map(([key, cat]) => {
    const templates = cat.types.map(type => {
      const tpl = WIDGET_TEMPLATES[type];
      if (!tpl) return '';
      return `
        <div class="widget-template-item" data-template-type="${type}">
          <span class="widget-template-icon">${cat.icon}</span>
          <div class="widget-template-info">
            <div class="widget-template-name">${escapeHtml(tpl.title)}</div>
            <div class="widget-template-type">${escapeHtml(cat.label)}</div>
          </div>
        </div>
      `;
    }).join('');

    return `
      <div class="widget-picker-subsection">
        <div class="widget-picker-subsection-title">${cat.icon} ${cat.label}</div>
        <div class="widget-template-list">${templates}</div>
      </div>
    `;
  }).join('');

  return `
    <div class="widget-picker-section">
      <div class="widget-picker-section-title">手动创建</div>
      ${sections}
    </div>
  `;
}

function bindPoolEvents() {
  const poolItems = document.querySelectorAll('.widget-pool-item');
  poolItems.forEach(item => {
    const addBtn = item.querySelector('.widget-pool-add-btn');
    if (!addBtn) return;

    addBtn.addEventListener('click', async (e) => {
      e.stopPropagation();

      // 按**下标**取组件，不按 id 取。id 只用来调后端接口。
      // 曾经的写法是 `widgetPool.find(w => w.id === wid)`，而池里的 id 由 AI 侧的
      // `_ensure_widget_ids()` 补 —— 只要有一个组件没 id，这一句就恒不命中，
      // 接着 `if (!widget) return;` 把整个点击**静默吞掉**：界面不动、控制台不报。
      const idx = Number(item.dataset.poolIdx);
      const widget = widgetPool[idx];
      if (!widget) {
        // 池与 DOM 不同步时**必须出声**，别再静默返回。
        handleError(new Error('组件池已变化，请重新打开「添加组件」'));
        return;
      }

      if (widget.id) {
        try {
          await API.aiPanelRemoveFromPool(currentPanelId, widget.id);
        } catch (err) {
          handleError(err);
        }
      }

      widgetPool = widgetPool.filter((_, i) => i !== idx);
      if (onAddWidgetCallback) onAddWidgetCallback(widget);

      // 整段重画，而不是只 `item.remove()`：删掉一项之后，剩下那些项的
      // `data-pool-idx` 就与 `widgetPool` 的下标**错位**了，下一次点击会加错组件。
      // 池空时 `renderPoolSection()` 自己返回 `''`，整个区块随之消失。
      renderPickerContent();
    });
  });
}

function bindTemplateEvents() {
  const templateItems = document.querySelectorAll('.widget-template-item');
  templateItems.forEach(item => {
    item.addEventListener('click', () => {
      const type = item.dataset.templateType;
      showTemplateConfig(type);
    });
  });
}

function showTemplateConfig(type) {
  const tpl = WIDGET_TEMPLATES[type];
  if (!tpl) return;

  const body = $('#widget-picker-body');
  if (!body) return;

  const dataSources = getDataSourcesForType(type);
  const metrics = getMetricsForType(type);
  const isTextSummary = type === 'text_summary';

  let configHtml = `
    <div class="widget-config-panel">
      <div class="widget-config-header">
        <button class="widget-config-back" id="widget-config-back">← 返回</button>
        <span>配置 ${escapeHtml(tpl.title)}</span>
      </div>
      <div class="widget-config-form">
  `;

  if (isTextSummary) {
    configHtml += `
      <label class="widget-config-label">标题</label>
      <input type="text" class="widget-config-input" id="widget-config-title" value="${escapeHtml(tpl.title)}" />
      <label class="widget-config-label">摘要内容</label>
      <textarea class="widget-config-textarea" id="widget-config-content" rows="6" placeholder="输入分析摘要内容..."></textarea>
    `;
  } else {
    if (dataSources.length) {
      configHtml += `
        <label class="widget-config-label">数据源</label>
        <select class="widget-config-select" id="widget-config-data-source">
          ${dataSources.map(ds => `<option value="${ds.value}">${ds.label}</option>`).join('')}
        </select>
      `;
    }

    if (metrics.length) {
      configHtml += `
        <label class="widget-config-label">指标</label>
        <select class="widget-config-select" id="widget-config-metric">
          ${metrics.map(m => `<option value="${m.value}">${m.label}</option>`).join('')}
        </select>
      `;
    }
  }

  configHtml += `
        <button class="btn primary widget-config-add-btn" id="widget-config-add">添加到面板</button>
      </div>
    </div>
  `;

  body.innerHTML = configHtml;

  body.querySelector('#widget-config-back').addEventListener('click', () => {
    renderPickerContent();
  });

  body.querySelector('#widget-config-add').addEventListener('click', async () => {
    if (isTextSummary) {
      const titleInput = body.querySelector('#widget-config-title');
      const contentInput = body.querySelector('#widget-config-content');
      const widget = {
        widgetType: type,
        title: titleInput?.value?.trim() || tpl.title,
        content: contentInput?.value?.trim() || '',
        w: tpl.defaults.w,
        h: tpl.defaults.h,
      };
      if (onAddWidgetCallback) onAddWidgetCallback(widget);
      closeWidgetPicker();
      return;
    }

    const dsSelect = body.querySelector('#widget-config-data-source');
    const metricSelect = body.querySelector('#widget-config-metric');

    const widget = {
      widgetType: type,
      title: tpl.title,
      data_source: dsSelect?.value || tpl.data_source,
      metric: metricSelect?.value || tpl.metric,
      time_range: '6m',
      w: tpl.defaults.w,
      h: tpl.defaults.h,
    };

    try {
      const resp = await API.aiPanelWidgetData({ widget });
      if (resp.ok) {
        const filledWidget = { ...resp.widget, widgetType: type };
        if (onAddWidgetCallback) onAddWidgetCallback(filledWidget);
        closeWidgetPicker();
      }
    } catch (err) {
      handleError(err);
    }
  });
}

function renderPickerContent() {
  const body = $('#widget-picker-body');
  if (!body) return;
  body.innerHTML = renderPoolSection() + renderTemplateSection();
  bindPoolEvents();
  bindTemplateEvents();
}

function getDataSourcesForType(type) {
  const sources = {
    bar_chart: [
      { value: 'monthly_income_expense', label: '月度收支对比' },
      { value: 'category_breakdown', label: '分类明细' },
      { value: 'account_balance', label: '账户余额' },
    ],
    trend_chart: [
      { value: 'net_worth_trend', label: '净资产趋势' },
      { value: 'expense_trend', label: '支出趋势' },
      { value: 'income_trend', label: '收入趋势' },
    ],
    donut_chart: [
      { value: 'expense_by_category', label: '支出分类占比' },
      { value: 'asset_structure', label: '资产结构' },
      { value: 'income_by_category', label: '收入分类占比' },
    ],
    data_table: [
      { value: 'recent_transactions', label: '最近交易' },
      { value: 'account_list', label: '账户列表' },
      { value: 'installment_schedule', label: '分期计划' },
    ],
  };
  return sources[type] || [];
}

function getMetricsForType(type) {
  if (type !== 'kpi_card') return [];
  return [
    { value: 'net_worth', label: '净资产' },
    { value: 'month_income', label: '本月收入' },
    { value: 'month_expense', label: '本月支出' },
    { value: 'account_count', label: '账户数量' },
    { value: 'savings_rate', label: '储蓄率' },
    { value: 'total_assets', label: '总资产' },
    { value: 'total_liabilities', label: '总负债' },
  ];
}