/* ============================================================
 * 动作分片 · 数据管理、数据库设定、存储配置、存储文件操作。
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

/* WebDAV 密码的脱敏回显处理：用户没改输入框时不能把脱敏值传回去，
   否则会把真实密码覆盖成 "xxxx****"。做法：输入框值等于脱敏显示值时
   传 undefined（省略 = 不动），与后端 write_storage 的 None 语义对齐。 */
function passwordToSend(inputEl, masked) {
  const v = (inputEl || {}).value || '';
  return v === (masked || '') ? undefined : v;
}

/** 当前选中的存储引擎。
 *  引擎选择是两张可点卡片（`input[type=radio][name=storage-engine]`），
 *  不是原先那条 `<select id="storage-engine">` —— 所以取值也跟着改成读 radio。
 *  卡片是渲染时按 `DBINFO.storage.engine` 打勾的，这里读到的就是用户在页面上
 *  看到的那张选中卡片（还没保存没关系，保存时才写配置文件）。 */
function pickedEngine() {
  return (document.querySelector('input[name="storage-engine"]:checked') || {}).value || '';
}

/**
 * 读「通知设置」卡片上的当前输入。
 *
 * 只收集**确实存在**的控件 —— 卡片没渲染时（例如以后把它挪到别的标签）
 * 返回空对象，而不是把缺失的复选框当成「未勾选」把已开的功能误关掉。
 */
function collectNotifySettings() {
  const out = {};
  const inApp = $('#notify-in-app');
  if (inApp) out.todoNotifyInApp = inApp.checked;
  const bark = $('#notify-bark');
  if (bark) out.notifyBarkEnabled = bark.checked;
  const server = $('#notify-bark-server');
  if (server) out.notifyBarkServer = server.value || '';
  const key = $('#notify-bark-key');
  if (key) out.notifyBarkKey = key.value || '';
  const group = $('#notify-bark-group');
  if (group) out.notifyBarkGroup = group.value || '';
  const sound = $('#notify-bark-sound');
  if (sound) out.notifyBarkSound = sound.value || '';
  const icon = $('#notify-bark-icon');
  if (icon) out.notifyBarkIcon = icon.value || '';
  /* 三个 <select> 的空值是一个**真的空串选项**（="用默认"），
     所以这里原样送空串，由后端的白名单归一成 None —— 不要在前端
     擅自把空串换成某个「默认值」，那会把「没选过」写成「选过 XX」，
     以后想改默认算法时老库不会跟着变。 */
  const level = $('#notify-bark-level');
  if (level) out.notifyBarkLevel = level.value || '';
  const crypto = $('#notify-bark-crypto');
  if (crypto) out.notifyBarkCrypto = crypto.checked;
  const cryptoKey = $('#notify-bark-crypto-key');
  if (cryptoKey) out.notifyBarkCryptoKey = cryptoKey.value || '';
  const cryptoAlgo = $('#notify-bark-crypto-algo');
  if (cryptoAlgo) out.notifyBarkCryptoAlgo = cryptoAlgo.value || '';
  const cryptoMode = $('#notify-bark-crypto-mode');
  if (cryptoMode) out.notifyBarkCryptoMode = cryptoMode.value || '';
  return out;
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

    /* ---------- 存储配置（设置页「系统设置」标签） ----------
       与 db-switch 同一模式：只改 config.yaml，重启后生效。
       引擎选择改为两张可点卡片（local / webdav），点「保存配置」生效。 */
    'storage-test': async () => withBusyButton(act, guard, async () => {
      const engine = pickedEngine();
      const st = (DBINFO && DBINFO.storage) || {};
      const wd = st.webdav || {};
      /* local 没有对端可连，别把这堆 WebDAV 字段白发过去 ——
         后端对 local 会直接回「无需测试」。engine 照传，让后端判。 */
      const r = await API.storageTest({
        engine,
        webdavBaseUrl: ($('#storage-webdav-base-url') || {}).value || '',
        webdavUsername: ($('#storage-webdav-username') || {}).value || '',
        webdavPassword: passwordToSend($('#storage-webdav-password'), wd.password),
      });
      if (r.ok) {
        toast(r.message || '连接正常', 'success');
      } else {
        toast(`连接失败：${r.error || '未知原因'}`, 'error');
      }
    }),
    'storage-save': async () => {
      const engine = pickedEngine();
      const st = (DBINFO && DBINFO.storage) || {};
      const wd = st.webdav || {};
      return guard(async () => {
        const r = await API.storageConfig({
          engine,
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

    /* ---------- 通知设置（设置页「系统设置 → 通知设置」卡片） ----------
       与存储配置不同：这里改的是**库里的设置**，点了立刻生效，不需要重启。 */
    'notify-save': async () => guard(async () => {
      await API.updateSettings(collectNotifySettings());
      await reload();
      toast('通知设置已保存', 'success');
    }),
    /* 测试推送。⚠️ **先保存再测**：测试接口读的是库里已保存的配置，
       拿还没落库的输入去测，测通了而保存失败，用户会以为已经配好。 */
    'bark-test': async () => withBusyButton(act, guard, async () => {
      await API.updateSettings(collectNotifySettings());
      const r = await API.barkTest();
      if (r.ok) {
        toast(r.message || '测试推送已发送', 'success');
      } else {
        toast(`推送失败：${r.error || r.message || '未知原因'}`, 'error');
      }
    }),

    /* ---------- 存储文件管理（存储页面） ---------- */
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