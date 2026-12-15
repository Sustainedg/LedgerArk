/* ============================================================
 * 动作分片 · 数据管理、数据库设定、存储配置、存储文件操作。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml } from '../core/dom.js';
import { todayStr } from '../core/format.js';
import { handleError, toast } from '../core/notify.js';
import { openModal, closeModal } from '../core/modal.js';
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

/**
 * 渲染系统更新面板（检测结果 → 一块可读的对照 + 可点的动作）。
 *
 * 为什么单独抽出来：更新面板要同时表达四件事 ——
 * 当前版本、最新版本、这次更新改了什么、以及**能做什么动作**。
 * 塞在动作处理函数里会让那个函数既做 IO 又做渲染，没法单独测。
 *
 * 口径（判据来自后端，前端不自己判断）：
 *   · `mode === 'source'` = 开发模式：只检测不安装，明确提示用 git。
 *   · `updateAvailable` = 有比当前更新的版本（后端按**数值**版本号比好了）。
 *   · `rollbackAvailable` = releases/ 里还有别的版本可回滚。
 * 前端**不做任何版本比较** —— 那是后端 domain 层的唯一出口。
 */
function renderUpdatePanel(statusEl, detailEl, r) {
  if (!statusEl || !detailEl) return;

  const current = r.currentLabel || r.currentVersion || '—';
  const latest = r.latest || null;

  // 开发模式：没有 releases/current 结构，装不了 —— 如实说明，别装成「已是最新」
  if (r.mode === 'source') {
    statusEl.textContent = `当前 ${current} · 开发模式`;
    detailEl.innerHTML = `
      <div class="notice" style="padding:8px 12px">
        <div class="small">
          当前是<strong>开发模式</strong>（没有 releases/current 结构），
          一键更新不可用 —— 请用 <code>git pull</code> 更新。
        </div>
        <div class="muted small" style="margin-top:6px">
          托管模式（Docker / 安装包）下这里会显示可安装的新版本与回滚入口。
        </div>
      </div>
    `;
    return;
  }

  if (!latest) {
    statusEl.textContent = `当前 ${current} · 没有已发布的版本`;
    detailEl.innerHTML = `
      <div class="notice" style="padding:8px 12px">
        <div class="small">发布仓库里还没有可安装的 Release。</div>
      </div>
    `;
    return;
  }

  if (!r.updateAvailable) {
    statusEl.textContent = `已是最新版本（${current}）`;
    detailEl.innerHTML = `
      <div class="notice" style="padding:8px 12px">
        <div class="small">
          <strong>当前：</strong>${escapeHtml(current)}
          <span class="muted">· 最新发布版 ${escapeHtml(latest.version)}</span>
        </div>
        ${r.rollbackAvailable ? rollbackHint(r) : ''}
      </div>
    `;
    return;
  }

  // 有新版本
  statusEl.textContent = `发现新版本 ${latest.version}`;
  const notes = (latest.notes || '').trim();
  detailEl.innerHTML = `
    <div class="notice" style="padding:8px 12px;margin-bottom:10px">
      <div class="small"><strong>当前：</strong>${escapeHtml(current)}</div>
      <div class="small"><strong>最新：</strong>${escapeHtml(latest.version)}${latest.title && latest.title !== latest.version ? ` · ${escapeHtml(latest.title)}` : ''}</div>
      ${latest.publishedAt ? `<div class="small muted">发布于 ${escapeHtml(latest.publishedAt.slice(0, 10))}</div>` : ''}
      ${latest.assetSize ? `<div class="small muted">产物 ${(latest.assetSize / 1024 / 1024).toFixed(1)} MB${latest.hasSha256 ? ' · 已校验 SHA256' : ' · 无校验值'}</div>` : ''}
    </div>
    ${notes ? `
      <div class="muted small" style="margin-bottom:6px">更新内容：</div>
      <div class="small" style="margin-bottom:10px;max-height:200px;overflow-y:auto;white-space:pre-wrap">${escapeHtml(notes)}</div>
    ` : ''}
    <div class="row" style="gap:8px">
      <button class="btn primary sm" data-act="perform-update">立即更新</button>
      ${r.rollbackAvailable ? '<button class="btn sm" data-act="perform-rollback">回滚到上一版本</button>' : ''}
    </div>
    ${r.rollbackAvailable ? rollbackHint(r) : ''}
  `;
}

/** 回滚提示：说明「本地优先、缺失则网络」，让用户知道会发生什么。 */
function rollbackHint(r) {
  const target = r.rollbackTarget || '上一版本';
  return `
    <div class="muted small" style="margin-top:8px">
      可回滚到 <strong>${escapeHtml(target)}</strong>：本地已有该版本目录时直接切换（不联网），
      本地没有则从 GitHub 下载。
    </div>
  `;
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

    /* ---------- 系统更新（设置页「系统信息」卡片） ---------- */
    /* 判据是 **GitHub Release**：只有发布出去的版本才算更新，
       main 分支上的日常提交不触发（见 backend/app/core/selfupdate.py）。
       旧的「落后 N 个提交」口径会把每个开发中的提交都当成新版本推给用户。 */
    'check-update': async () => {
      const btn = act;
      const statusEl = document.getElementById('update-status');
      const detailEl = document.getElementById('update-detail');
      if (btn) { btn.disabled = true; }
      if (statusEl) { statusEl.textContent = '正在检查…'; }
      if (detailEl) { detailEl.innerHTML = ''; }
      try {
        const r = await API.checkUpdate();
        renderUpdatePanel(statusEl, detailEl, r);
      } catch (err) {
        const msg = err?.message || String(err);
        if (statusEl) { statusEl.textContent = `检查失败：${msg}`; }
        if (detailEl) {
          detailEl.innerHTML = `<div class="notice warn">检查失败：${escapeHtml(msg)}</div>`;
        }
        handleError(err);
      } finally {
        if (btn) { btn.disabled = false; }
      }
    },
    'perform-update': async () => {
      openModal({
        title: '确认更新',
        body: `
          <div class="notice warn">
            <strong>更新将执行以下操作：</strong>
            <ol style="margin:6px 0 0 16px;padding:0">
              <li>备份当前数据库到 data/backups/</li>
              <li>从 GitHub Release 下载新版本产物包（校验 SHA256）</li>
              <li>解压到 releases/&lt;新版本&gt;/ 目录</li>
              <li>切换运行版本并原地重启服务（PID 不变）</li>
            </ol>
          </div>
          <div class="muted small" style="margin-top:10px">
            更新期间服务会短暂不可用（通常几秒），完成后请刷新页面。
            数据库结构由 Alembic 自动迁移，无需手动操作。
            <br>
            旧版本目录会保留在 releases/ 下 —— 更新失败时当前版本不受影响，
            也可以随时回滚。
          </div>
          <label class="row" style="gap:8px;align-items:flex-start;margin-top:14px;cursor:pointer">
            <input type="checkbox" id="update-ack" style="margin-top:2px">
            <span>我已了解更新过程，并确认执行。</span>
          </label>`,
        footer: `<button class="btn" data-close>取消</button>
                 <button class="btn primary" id="update-go" disabled>确认更新</button>`,
        onMount(bg) {
          const ack = bg.querySelector('#update-ack');
          const go = bg.querySelector('#update-go');
          ack.addEventListener('change', () => { go.disabled = !ack.checked; });
          go.addEventListener('click', async () => {
            closeModal();
            const statusEl = document.getElementById('update-status');
            const detailEl = document.getElementById('update-detail');
            if (statusEl) { statusEl.textContent = '正在更新…'; }
            if (detailEl) {
              detailEl.innerHTML = '<div class="notice" style="padding:8px 12px"><span class="small">正在下载并安装新版本，请稍候…</span></div>';
            }
            try {
              await API.performUpdate(true);
              if (detailEl) {
                detailEl.innerHTML = `
                  <div class="notice" style="padding:8px 12px;border-color:var(--accent)">
                    <strong>更新完成！</strong> 服务正在重启，请稍后刷新页面。
                  </div>
                `;
              }
              if (statusEl) { statusEl.textContent = '更新完成，等待重启…'; }
              // 服务会原地重启（PID 不变），页面连接会短暂断开；给足时间再刷新
              setTimeout(() => window.location.reload(), 5000);
            } catch (err) {
              const msg = err?.message || String(err);
              if (statusEl) { statusEl.textContent = '更新失败'; }
              if (detailEl) {
                detailEl.innerHTML = `
                  <div class="notice danger" style="padding:8px 12px;margin-bottom:8px">
                    <strong>更新失败：</strong>${escapeHtml(msg)}
                  </div>
                  <div class="muted small">
                    更新失败时当前版本**不受影响** —— 新版本装在独立目录里，
                    只有全部步骤成功才会切换运行版本。
                  </div>
                `;
              }
              toast(`更新失败：${msg}`, 'error');
            }
          });
        },
      });
    },
    /* 回滚：本地有该版本目录时直接切指针（离线可用）；
       本地没有则从 GitHub 下载那个 tag 的产物。 */
    'perform-rollback': async () => {
      openModal({
        title: '确认回滚',
        body: `
          <div class="notice warn">
            <strong>回滚会执行以下操作：</strong>
            <ol style="margin:6px 0 0 16px;padding:0">
              <li>切回 releases/ 下的旧版本目录（本地有则直接切换，不联网）</li>
              <li>本地没有该版本时，从 GitHub Release 下载并安装</li>
              <li>原地重启服务（PID 不变）</li>
            </ol>
          </div>
          <div class="muted small" style="margin-top:10px">
            回滚只切换**代码版本**，不触碰账本数据。
            数据库结构由 Alembic 自动迁移（旧版本不认识新字段时会保持原样）。
          </div>
          <label class="row" style="gap:8px;align-items:flex-start;margin-top:14px;cursor:pointer">
            <input type="checkbox" id="rollback-ack" style="margin-top:2px">
            <span>我已了解回滚过程，并确认执行。</span>
          </label>`,
        footer: `<button class="btn" data-close>取消</button>
                 <button class="btn primary" id="rollback-go" disabled>确认回滚</button>`,
        onMount(bg) {
          const ack = bg.querySelector('#rollback-ack');
          const go = bg.querySelector('#rollback-go');
          ack.addEventListener('change', () => { go.disabled = !ack.checked; });
          go.addEventListener('click', async () => {
            closeModal();
            const statusEl = document.getElementById('update-status');
            const detailEl = document.getElementById('update-detail');
            if (statusEl) { statusEl.textContent = '正在回滚…'; }
            if (detailEl) {
              detailEl.innerHTML = '<div class="notice" style="padding:8px 12px"><span class="small">正在回滚，请稍候…</span></div>';
            }
            try {
              await API.performRollback(null);
              if (detailEl) {
                detailEl.innerHTML = `
                  <div class="notice" style="padding:8px 12px;border-color:var(--accent)">
                    <strong>回滚完成！</strong> 服务正在重启，请稍后刷新页面。
                  </div>
                `;
              }
              if (statusEl) { statusEl.textContent = '回滚完成，等待重启…'; }
              setTimeout(() => window.location.reload(), 5000);
            } catch (err) {
              const msg = err?.message || String(err);
              if (statusEl) { statusEl.textContent = '回滚失败'; }
              if (detailEl) {
                detailEl.innerHTML = `
                  <div class="notice danger" style="padding:8px 12px">
                    <strong>回滚失败：</strong>${escapeHtml(msg)}
                  </div>
                `;
              }
              toast(`回滚失败：${msg}`, 'error');
            }
          });
        },
      });
    },
  };
}