/* ============================================================
 * 动作分片 · 数据管理、数据库设定、云存储配置、云盘文件操作。
 * ============================================================ */
import { API } from '../core/api.js';
import { $ } from '../core/dom.js';
import { todayStr } from '../core/format.js';
import { handleError, toast } from '../core/notify.js';
import { requestRender } from '../core/render-hook.js';
import { reload } from '../core/session.js';
import { DBINFO } from '../core/store.js';
import { handleDriveAction } from '../views/clouddrive.js';
import { dbLabel, openDbPurgeDialog, openDbSwitchDialog } from '../views/settings/storage.js';

/** 把「禁用按钮 + 改文案 + 测完恢复」这段样板收成一处。 */
async function withBusyButton(act, guard, fn) {
  act.disabled = true;
  const label = act.textContent;
  act.textContent = '测试中…';
  return guard(async () => {
    try {
      return await fn();
    } finally {
      act.disabled = false;
      act.textContent = label;
    }
  });
}

/* 云存储的两种引擎字段名不同，但**脱敏回显的处理完全一样**：
   用户没改输入框时不能把脱敏值传回去，否则会把真实密码覆盖成 "xxxx****"。
   做法：输入框值等于脱敏显示值时传undefined（省略 = 不动），
   与后端 write_storage 的 None 语义对齐。 */
function passwordToSend(inputEl, masked) {
  const v = (inputEl || {}).value || '';
  return v === (masked || '') ? undefined : v;
}

export function buildStorageActions({ act, id, guard }) {
  return {
    /* ---------- 数据管理 ---------- */
    'export-json': async () => {
      return guard(async () => {
        const blob = await API.exportState();
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = `ledger-backup-${todayStr()}.zip`;
        link.click();
        URL.revokeObjectURL(link.href);
        toast('已导出', 'success');
      });
    },
    'reset-demo': async () => {
      if (!confirm('将清空当前数据并恢复为示例数据，确定？')) return;
      return guard(async () => { await API.resetDemo(); await reload(); toast('已恢复示例数据', 'success'); });
    },
    'clear-all': async () => {
      if (!confirm('将清空所有数据（账户/流水/分期/对账/标签等），仅保留币种表与分组。确定？')) return;
      if (!confirm('再次确认：此操作不可撤销！')) return;
      return guard(async () => { await API.clearAll(); await reload(); toast('已清空', 'success'); });
    },

    /* ---------- 数据库设定 ---------- */
    'db-switch': async () => {
      // 目标驱动的展示信息从最近一次快照里取 —— 弹窗要把「连的是哪个库」写清楚
      const opt = ((DBINFO && DBINFO.options) || []).find(o => o.id === act.dataset.driver);
      if (!opt) return handleError(new Error('没有该驱动（请刷新页面重试）'));
      return openDbSwitchDialog(opt);
    },
    'db-test': async () => withBusyButton(act, guard, async () => {
      const driver = act.dataset.driver;
      const r = await API.dbTest(driver);
      if (r.ok) {
        toast(r.message || `${dbLabel(driver)} 连接正常`, 'success');
      } else {
        toast(`${dbLabel(driver)} 连接失败：${r.error || '未知原因'}`, 'error');
      }
    }),
    'db-purge': async () => {
      return openDbPurgeDialog();
    },

    /* ---------- 云存储配置（设置页「存储与数据」标签） ----------
       与 db-switch 同一模式：只改 config.yaml，重启后生效。
       引擎选择改为 <select>（local / cloudreve / webdav），点「保存配置」生效。 */
    'storage-test': async () => withBusyButton(act, guard, async () => {
      const engine = ($('#storage-engine') || {}).value || '';
      const st = (DBINFO && DBINFO.storage) || {};
      let r;
      if (engine === 'webdav') {
        r = await API.storageTest({
          engine,
          webdavBaseUrl: ($('#storage-webdav-base-url') || {}).value || '',
          webdavUsername: ($('#storage-webdav-username') || {}).value || '',
          webdavPassword: passwordToSend($('#storage-webdav-password'), (st.webdav || {}).password),
        });
      } else {
        const cr = st.cloudreve || {};
        r = await API.storageTest({
          engine,
          baseUrl: ($('#storage-base-url') || {}).value || '',
          email: ($('#storage-email') || {}).value || '',
          password: passwordToSend($('#storage-password'), cr.password),
        });
      }
      if (r.ok) {
        toast(r.message || '连接正常', 'success');
      } else {
        toast(`连接失败：${r.error || '未知原因'}`, 'error');
      }
    }),
    'storage-save': async () => {
      const engine = ($('#storage-engine') || {}).value || '';
      const st = (DBINFO && DBINFO.storage) || {};
      const cr = st.cloudreve || {};
      const wd = st.webdav || {};
      return guard(async () => {
        const r = await API.storageConfig({
          engine,
          /* Cloudreve 字段 */
          baseUrl: ($('#storage-base-url') || {}).value || '',
          email: ($('#storage-email') || {}).value || '',
          password: passwordToSend($('#storage-password'), cr.password),
          basePath: ($('#storage-base-path') || {}).value || '',
          /* WebDAV 字段 */
          webdavBaseUrl: ($('#storage-webdav-base-url') || {}).value || '',
          webdavUsername: ($('#storage-webdav-username') || {}).value || '',
          webdavPassword: passwordToSend($('#storage-webdav-password'), wd.password),
          webdavBasePath: ($('#storage-webdav-base-path') || {}).value || '',
        });
        DBINFO.storage = r;
        await requestRender();
        toast(r.restartRequired ? '配置已保存，重启后端后生效' : '配置已保存', 'success');
      });
    },

    /* ---------- 云存储文件管理（云盘页面） ---------- */
    'drive-open': async () => handleDriveAction(act, id),
    'drive-refresh': async () => handleDriveAction(act, id),
    'drive-view': async () => handleDriveAction(act, id),
    'drive-delete': async () => handleDriveAction(act, id),
    'drive-rename': async () => handleDriveAction(act, id),
    'drive-mkdir-btn': async () => handleDriveAction(act, id),
    'drive-upload-input': async () => handleDriveAction(act, id),
    'drive-upload-cancel': async () => handleDriveAction(act, id),
    'drive-upload-toggle': async () => handleDriveAction(act, id),
    'drive-upload-close': async () => handleDriveAction(act, id),
  };
}