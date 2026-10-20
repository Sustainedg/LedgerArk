/* ============================================================
 * 视图：分析报表（多面板支持）
 * ------------------------------------------------------------
 * 顶部工具栏：全局日期选择 | 编辑模式 | 添加组件 | 清空面板
 * 面板区域（Gridstack.js 网格）
 * AI 悬浮头像与对话框已提取到 global-chat.js，由 app.js 全局挂载
 * ============================================================ */
import { $ } from '../../core/dom.js';
import { API } from '../../core/api.js';
import { handleError } from '../../core/notify.js';
import {
  initGrid, renderWidgets, clearGrid, rebuildGrid,
  setEditMode, isEditMode, getGlobalTimeRange, setGlobalTimeRange,
  refreshAllWidgets, addWidget, setPanelMode, isMobileMode,
  TIME_RANGES, TIME_RANGE_LABELS,
} from './grid.js';
import { setPanelState } from './global-chat.js';
import { openWidgetPicker, closeWidgetPicker, setWidgetPool, setCurrentPanelId } from './widget-picker.js';

let currentPanelId = null;
let currentPanel = null;

function isCustomRange(range) {
  return range && range.startsWith('custom:');
}

function parseCustomRange(range) {
  if (!isCustomRange(range)) return null;
  const parts = range.slice(7).split('~');
  if (parts.length !== 2) return null;
  return { start: parts[0], end: parts[1] };
}

function formatCustomRangeLabel(range) {
  const dates = parseCustomRange(range);
  if (!dates) return '自定义';
  return `${dates.start} ~ ${dates.end}`;
}

export async function renderAiPanel(view, panelId) {
  currentPanelId = panelId || 'default';

  const globalRange = currentPanel?.globalTimeRange || '6m';
  const isCustom = isCustomRange(globalRange);

  view.innerHTML = `
    <div class="ai-panel-toolbar">
      <div class="ai-panel-toolbar-left">
        <div class="ai-panel-global-range" id="ai-panel-global-range">
          ${TIME_RANGES.map(r => `
            <button class="ai-range-btn ${r === globalRange ? 'active' : ''}" data-range="${r}">
              ${TIME_RANGE_LABELS[r]}
            </button>
          `).join('')}
          <button class="ai-range-btn ${isCustom ? 'active' : ''}" data-range="custom" id="ai-range-custom-btn">
            ${isCustom ? formatCustomRangeLabel(globalRange) : '自定义'}
          </button>
        </div>
        <div class="ai-panel-custom-range" id="ai-panel-custom-range" style="display:none;">
          <input type="date" id="ai-custom-start" />
          <span>~</span>
          <input type="date" id="ai-custom-end" />
          <button class="btn primary" id="ai-custom-apply">应用</button>
        </div>
      </div>
      <div class="ai-panel-toolbar-right">
        <button class="btn" data-act="add-widget">添加组件</button>
        <button class="btn" data-act="panel-settings" id="ai-panel-settings-btn">面板设置</button>
        <button class="btn" data-act="toggle-edit" id="ai-panel-edit-btn">编辑模式</button>
        <!-- 手机预览：只在桌面视口显示（真手机上没意义，CSS 控制）。
             点开 = 以手机宽度渲染 mobileLayout 并可编辑，保存只写手机布局。 -->
        <button class="btn ai-preview-toggle" data-act="toggle-mobile-preview" id="ai-preview-btn" title="以手机尺寸预览并编辑移动端布局">手机预览</button>
        <button class="btn" data-act="clear-panel">清空面板</button>
      </div>
    </div>
    <!-- 预览态提示：普通 display:none，开预览后由 .view.mobile-preview-on 显示 -->
    <div class="ai-preview-hint">正在编辑 <b>手机端布局</b>（单列）—— 此处拖拽缩放只影响手机，桌面布局不变。</div>
    <div id="ai-panel-grid" class="ai-panel-grid"></div>
  `;

  try {
    const resp = await API.aiPanel();
    const panels = resp.panels || [];
    currentPanel = panels.find(p => p.id === currentPanelId) || panels[0] || null;
    if (currentPanel) {
      currentPanelId = currentPanel.id;
    }
  } catch (e) {
    currentPanel = null;
  }

  if (!currentPanel) {
    view.innerHTML = '<div class="empty">面板数据加载失败</div>';
    return;
  }

  setWidgetPool(currentPanel.widgetPool || []);
  setCurrentPanelId(currentPanelId);
  setGlobalTimeRange(currentPanel.globalTimeRange || '6m');

  initGrid(currentPanel.layout, currentPanel.widgets, currentPanel.globalTimeRange, currentPanelId,
    currentPanel.mobileLayout);
  renderWidgets(currentPanel.widgets);

  setPanelState({
    layout: currentPanel.layout,
    widgets: currentPanel.widgets,
    widgetPool: currentPanel.widgetPool,
    name: currentPanel.name,
    panelId: currentPanelId,
  });

  bindToolbarEvents(view);
}

function openPanelSettings() {
  const globalRange = currentPanel?.globalTimeRange || '6m';
  const isCustom = isCustomRange(globalRange);
  const customDates = parseCustomRange(globalRange);

  const overlay = document.createElement('div');
  overlay.className = 'widget-settings-overlay';

  overlay.innerHTML = `
    <div class="widget-settings-modal">
      <div class="widget-settings-header">
        <span>面板设置</span>
        <button class="widget-settings-close">&times;</button>
      </div>
      <div class="widget-settings-body">
        <label class="widget-settings-row">
          <span>默认日期范围</span>
          <select id="panel-default-range">
            ${TIME_RANGES.map(r => `<option value="${r}" ${r === globalRange ? 'selected' : ''}>${TIME_RANGE_LABELS[r]}</option>`).join('')}
            <option value="custom" ${isCustom ? 'selected' : ''}>自定义</option>
          </select>
        </label>
        <div id="panel-custom-range-row" style="display:${isCustom ? 'flex' : 'none'};gap:6px;align-items:center;">
          <input type="date" id="panel-custom-start" value="${customDates?.start || ''}" />
          <span>~</span>
          <input type="date" id="panel-custom-end" value="${customDates?.end || ''}" />
        </div>
      </div>
      <div class="widget-settings-footer">
        <button class="btn primary" id="panel-settings-save">保存</button>
      </div>
    </div>
  `;

  document.body.appendChild(overlay);

  const rangeSelect = overlay.querySelector('#panel-default-range');
  const customRow = overlay.querySelector('#panel-custom-range-row');
  rangeSelect?.addEventListener('change', () => {
    customRow.style.display = rangeSelect.value === 'custom' ? 'flex' : 'none';
  });

  overlay.querySelector('.widget-settings-close').addEventListener('click', () => overlay.remove());
  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) overlay.remove();
  });

  overlay.querySelector('#panel-settings-save').addEventListener('click', async () => {
    let range = rangeSelect.value;
    if (range === 'custom') {
      const startInput = overlay.querySelector('#panel-custom-start');
      const endInput = overlay.querySelector('#panel-custom-end');
      if (!startInput?.value || !endInput?.value) return;
      range = `custom:${startInput.value}~${endInput.value}`;
    }

    try {
      await API.aiPanelUpdateTimeRange(currentPanelId, { time_range: range });
      setGlobalTimeRange(range);
      if (currentPanel) currentPanel.globalTimeRange = range;
      refreshAllWidgets();
      overlay.remove();
    } catch (err) {
      handleError(err);
    }
  });
}

function bindToolbarEvents(view) {
  const rangeContainer = view.querySelector('#ai-panel-global-range');
  if (rangeContainer) {
    rangeContainer.addEventListener('click', async (e) => {
      const btn = e.target.closest('.ai-range-btn');
      if (!btn) return;
      const range = btn.dataset.range;

      if (range === 'custom') {
        const customRangeEl = view.querySelector('#ai-panel-custom-range');
        const isVisible = customRangeEl?.style.display !== 'none';
        if (customRangeEl) {
          customRangeEl.style.display = isVisible ? 'none' : 'flex';
          if (!isVisible) {
            const dates = parseCustomRange(currentPanel?.globalTimeRange || '');
            if (dates) {
              const startInput = view.querySelector('#ai-custom-start');
              const endInput = view.querySelector('#ai-custom-end');
              if (startInput) startInput.value = dates.start;
              if (endInput) endInput.value = dates.end;
            }
          }
        }
        return;
      }

      view.querySelectorAll('.ai-range-btn').forEach(b => b.classList.toggle('active', b === btn));
      setGlobalTimeRange(range);

      try {
        await API.aiPanelUpdateTimeRange(currentPanelId, { time_range: range });
      } catch (err) {
        handleError(err);
      }

      refreshAllWidgets();
    });
  }

  const customApplyBtn = view.querySelector('#ai-custom-apply');
  if (customApplyBtn) {
    customApplyBtn.addEventListener('click', async () => {
      const startInput = view.querySelector('#ai-custom-start');
      const endInput = view.querySelector('#ai-custom-end');
      if (!startInput?.value || !endInput?.value) return;

      const range = `custom:${startInput.value}~${endInput.value}`;
      view.querySelectorAll('.ai-range-btn').forEach(b => b.classList.toggle('active', b.dataset.range === 'custom'));
      const customBtn = view.querySelector('#ai-range-custom-btn');
      if (customBtn) customBtn.textContent = formatCustomRangeLabel(range);

      setGlobalTimeRange(range);

      try {
        await API.aiPanelUpdateTimeRange(currentPanelId, { time_range: range });
      } catch (err) {
        handleError(err);
      }

      refreshAllWidgets();

      const customRangeEl = view.querySelector('#ai-panel-custom-range');
      if (customRangeEl) customRangeEl.style.display = 'none';
    });
  }

  const editBtn = view.querySelector('[data-act="toggle-edit"]');
  if (editBtn) {
    editBtn.addEventListener('click', () => {
      const newMode = !isEditMode();
      setEditMode(newMode);
      editBtn.textContent = newMode ? '退出编辑' : '编辑模式';
      editBtn.classList.toggle('active', newMode);
      const gridEl = $('#ai-panel-grid');
      if (gridEl) gridEl.classList.toggle('edit-mode', newMode);
    });
  }

  const addBtn = view.querySelector('[data-act="add-widget"]');
  if (addBtn) {
    addBtn.addEventListener('click', () => {
      openWidgetPicker((widget) => {
        addWidget(widget);
      });
    });
  }

  const panelSettingsBtn = view.querySelector('[data-act="panel-settings"]');
  if (panelSettingsBtn) {
    panelSettingsBtn.addEventListener('click', () => {
      openPanelSettings();
    });
  }

  const clearBtn = view.querySelector('[data-act="clear-panel"]');
  if (clearBtn) {
    clearBtn.addEventListener('click', async () => {
      const mobile = isMobileMode();
      if (!confirm(mobile ? '确定清空手机端布局？桌面布局不受影响。' : '确定清空面板上所有组件？')) return;
      try {
        await API.aiPanelClearLayout(currentPanelId, mobile ? { mobile: true } : undefined);
        currentPanel = {
          ...currentPanel,
          ...(mobile ? { mobileLayout: [] } : { layout: [], widgets: [] }),
        };
        clearGrid();
        setPanelState({
          layout: mobile ? currentPanel.layout : [],
          widgets: mobile ? currentPanel.widgets : [],
          widgetPool: currentPanel.widgetPool,
          name: currentPanel.name,
          panelId: currentPanelId,
        });
        /* 清空手机布局 ≠ 手机上没东西看：立刻从桌面布局派生一份新的单列默认 */
        if (mobile) rebuildGrid();
      } catch (err) {
        handleError(err);
      }
    });
  }

  /* ---- 手机预览（桌面端调手机布局的唯一入口） ----
   * 切的是同一份面板数据的另一套坐标：开 = 渲染 mobileLayout、保存写手机字段；
   * 关 = 回到桌面 12 列。视口本身没变 —— 「桌面端可以对移动端布局进行调整」
   * 说的就是这个：预览框只是容器宽度，data-mode 才是读写分流的开关。 */
  const previewBtn = view.querySelector('[data-act="toggle-mobile-preview"]');
  if (previewBtn) {
    previewBtn.addEventListener('click', () => {
      const toMobile = !isMobileMode();
      setPanelMode(toMobile ? 'mobile' : 'desktop');
      const gridEl = $('#ai-panel-grid');
      if (gridEl) gridEl.classList.toggle('mobile-preview', toMobile);
      view.classList.toggle('mobile-preview-on', toMobile);
      previewBtn.textContent = toMobile ? '退出预览' : '手机预览';
      previewBtn.classList.toggle('active', toMobile);
    });
  }

  /* 视口跨过 680px 边界时同步模式（桌面拉窄到手机、手机横屏转桌面）。
   * 预览模式是显式开关，视口事件不该替用户把它关掉 —— 只在「当前模式与
   * 视口一致」的自然态下跟随；预览开着时不动作，退出预览后自然对齐。 */
  const mq = window.matchMedia('(max-width: 680px)');
  const onViewportChange = (e) => {
    if (view.classList.contains('mobile-preview-on')) return;
    const want = e.matches ? 'mobile' : 'desktop';
    if (want !== isMobileMode()) setPanelMode(want);
  };
  if (mq.addEventListener) {
    mq.addEventListener('change', onViewportChange);
  }
}
