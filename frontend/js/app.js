/* ============================================================
 * 应用入口：装配全局 click 委托、顶栏交互与启动流程。
 * ============================================================ */
import { API } from './core/api.js';
import { $, escapeHtml, num } from './core/dom.js';
import { compressImage } from './core/image.js';
import { handleError, toast } from './core/notify.js';
import { initPWA } from './core/pwa.js';
import { requestRender, setRenderer } from './core/render-hook.js';
import { applyRoute, onRouteEvent, setUrl } from './core/router.js';
import { loadState, reload } from './core/session.js';
import { DB, ROUTE_HASH, setMETA, setROUTE_HASH } from './core/store.js';
import { applyTheme } from './core/theme.js';
import { openTxForm } from './forms/tx-form.js';
import { render, renderShell } from './registry.js';
/* 副作用导入：全站唯一的 click 委托挂在这里，没有别的模块引用它 */
import './actions.js';

/* 把真正的 render 注入底层：store / router 只认 requestRender() */
setRenderer(render);

/* ============================================================
 * 二十、顶栏与文件导入
 * ============================================================ */
document.addEventListener('DOMContentLoaded', () => {
  $('#base-cur').addEventListener('change', async e => {
    try {
      await API.updateSettings({ baseCurrency: e.target.value });
      await reload();
    } catch (err) { handleError(err); }
  });

  $('#btn-theme').addEventListener('click', async () => {
    const next = DB.settings.theme === 'dark' ? 'light' : 'dark';
    try {
      await API.updateSettings({ theme: next });
      DB.settings.theme = next;
      applyTheme();
      await reload();
    } catch (err) { handleError(err); }
  });

  $('#btn-quick-add').addEventListener('click', () => openTxForm());

  /* JSON 导入与壁纸上传 */
  document.addEventListener('change', e => {
    const t = e.target;
    if (!(t instanceof HTMLInputElement)) return;
    if (t.type !== 'file' || !t.dataset.act) return;

    if (t.dataset.act === 'import-json') {
      const f = t.files[0]; if (!f) return;
      const r = new FileReader();
      r.onload = async () => {
        try {
          const obj = JSON.parse(r.result);
          if (!obj || !Array.isArray(obj.accounts)) throw new Error('JSON 缺少 accounts 字段');
          if (!confirm('将覆盖当前所有数据，确定导入？')) { t.value = ''; return; }
          await API.importState(obj);
          await reload();
          toast('导入成功', 'success');
        } catch (err) {
          handleError(err);
          toast('导入失败：' + (err.message || err), 'error');
        } finally { t.value = ''; }
      };
      r.readAsText(f);
      return;
    }

    if (t.dataset.act === 'upload-wallpaper') {
      const f = t.files[0]; if (!f) return;
      if (!f.type.startsWith('image/')) { toast('请选择图片文件', 'error'); t.value = ''; return; }
      compressImage(f, 1600, 0.85).then(async dataUrl => {
        await API.updateSettings({
          wallpaper: {
            id: 'custom', custom: dataUrl,
            opacity: num(DB.settings.wallpaper.opacity),
            blur: num(DB.settings.wallpaper.blur),
          },
        });
        await reload();
        toast('自定义壁纸已设置', 'success');
      }).catch(err => {
        toast('图片处理失败：' + (err.message || err), 'error');
      }).finally(() => { t.value = ''; });
      return;
    }
  });
});

/* ============================================================
 * 二十一、启动
 * ============================================================ */
export async function init() {
  const footApi = $('#foot-api');
  // 排在最前面：即使后端没起（离线冷启动），也希望 Service Worker 已经注册上，
  // 否则「打开就是白屏 + 无法连接后端」时连缓存外壳都用不上
  initPWA();
  try {
    setMETA(await API.meta());
    const info = await API.dbInfo().catch(() => null);

    await loadState();
    if (footApi) footApi.textContent = `API · ${info ? info.driver : '已连接'}`;
    $('#foot-store').textContent = `服务端 ${info ? info.driver : ''}`.trim();

    // 地址栏是真相源：先按 hash 建状态，再把空 / 非法 / 简写地址规范化
    // （#/settings → #/settings/appearance，空地址 → #/dashboard），然后才挂监听。
    setROUTE_HASH(applyRoute(location.hash));
    if (location.hash !== ROUTE_HASH) setUrl(ROUTE_HASH, false);
    window.addEventListener('popstate', onRouteEvent);
    window.addEventListener('hashchange', onRouteEvent);

    renderShell();
    await requestRender();
  } catch (err) {
    $('#view').innerHTML = `
      <div class="empty">
        <div style="font-size:15px;margin-bottom:8px"><strong>无法连接后端服务</strong></div>
        <div class="muted small">请先启动后端：<code>python backend/run.py</code></div>
        <div class="muted small" style="margin-top:8px">${escapeHtml(err.message || String(err))}</div>
      </div>`;
    handleError(err);
  }
}

init();
