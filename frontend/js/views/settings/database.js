/* ============================================================
 * 设置 · 数据库（驱动切换只写配置，重启生效）
 * ============================================================ */
import { API } from '../../core/api.js';
import { $, escapeHtml, num } from '../../core/dom.js';
import { fmtBytes } from '../../core/format.js';
import { closeModal, openModal } from '../../core/modal.js';
import { handleError, toast } from '../../core/notify.js';
import { DB, DBINFO, reload } from '../../core/store.js';
import { render } from '../../registry.js';
import { sheetRow } from '../../views/settings/closing.js';
import { loadSettingsTabData } from '../../views/settings/index.js';

export const DB_LABEL = { sqlite: 'SQLite', postgresql: 'PostgreSQL' };

export const dbLabel = id => DB_LABEL[id] || id || '—';

/** 文件大小展示（只描述体量，不参与任何计算）。 */

export function dbTargetHTML(o) {
  const bits = [`<code>${escapeHtml(o.target || '—')}</code>`];
  if (o.id === 'sqlite') {
    bits.push(o.exists
      ? `<span class="badge">已存在 ${fmtBytes(o.sizeBytes)}</span>`
      : '<span class="badge warn">文件不存在</span>');
  } else if (o.schema) {
    bits.push(`<span class="badge">schema ${escapeHtml(o.schema)}</span>`);
  }
  return bits.join(' ');
}

export function dbOptionHTML(o, canSwitch) {
  const badges = [
    `<span class="badge">${escapeHtml(o.kind)}</span>`,
    o.active ? '<span class="badge accent">使用中</span>' : '',
    (o.pending && !o.active) ? '<span class="badge warn">待重启生效</span>' : '',
    !o.installed ? '<span class="badge exp">驱动包缺失</span>' : '',
  ].filter(Boolean).join(' ');

  // 已经配成它了 → 没什么可切；缺驱动包 → 切过去下次启动就崩，也不给切
  const blocked = !canSwitch || o.pending || !o.installed;
  let switchBtn = '';
  if (blocked) {
    // 说清「为什么不能切」。注意要区分两种 pending：
    //   · 使用中的那个本来就是 pending（配置=运行），这是常态，不是「等待重启」；
    //   · 非使用中的 pending 才是「已改配置、等重启生效」。
    const why = !canSwitch ? '环境变量接管中'
      : !o.installed ? '驱动包未安装'
        : o.active ? '当前使用中' : '已配置，等待重启';
    switchBtn = `<button class="btn sm" disabled title="${why}">${why}</button>`;
  } else {
    // 运行中的那个还能点：用于「撤销尚未重启的切换」
    switchBtn = `<button class="btn sm ${o.active ? '' : 'primary'}"
        data-act="db-switch" data-driver="${o.id}">${o.active ? '切回' : '切换到'}${escapeHtml(o.label)}</button>`;
  }

  return `<div class="db-opt ${o.active ? 'on' : ''}">
    <div class="db-opt-main">
      <div class="db-opt-t"><strong>${escapeHtml(o.label)}</strong>${badges}</div>
      <div class="muted small">${escapeHtml(o.summary)}</div>
      <div class="muted small">${dbTargetHTML(o)}</div>
      ${o.note ? `<div class="muted small">${escapeHtml(o.note)}</div>` : ''}
    </div>
    <div class="db-opt-act">
      <button class="btn sm" data-act="db-test" data-driver="${o.id}">测试连接</button>
      ${switchBtn}
    </div>
  </div>`;
}

export function mountSetDatabase(body) {
  const info = DBINFO;
  if (!info) { body.innerHTML = '<div class="empty">加载中…</div>'; return; }

  const opts = info.options || [];
  const activeOpt = opts.find(o => o.active) || {};
  const pool = info.pool || {};
  const canSwitch = info.configWritable !== false;

  body.innerHTML = `
    ${info.restartRequired ? `
      <div class="notice warn" style="margin-bottom:14px">
        <strong>已改配置，等待重启。</strong>
        配置文件里写的是 <strong>${escapeHtml(dbLabel(info.configured))}</strong>，
        但当前进程仍连着 <strong>${escapeHtml(dbLabel(info.running))}</strong>。
        重启后端之后才会真正换库。
      </div>` : ''}
    ${info.envLock ? `
      <div class="notice warn" style="margin-bottom:14px">
        <strong>本页暂时不能切换。</strong>${escapeHtml(info.envLockHint)}
      </div>` : ''}

    <div class="grid grid-2">
      <div class="card">
        <div class="card-h"><h3>当前数据库</h3><span class="muted small">运行中的连接</span></div>
        <div class="sheet">
          ${sheetRow('驱动', `${escapeHtml(dbLabel(info.running))} <span class="badge accent">使用中</span>`)}
          ${sheetRow('存储位置', `<code>${escapeHtml(activeOpt.target || '—')}</code>`)}
          ${sheetRow('连接串', `<code>${escapeHtml(info.url)}</code>`)}
          ${sheetRow('配置文件', `<code>${escapeHtml(info.configPath)}</code>`)}
          ${sheetRow('连接池', `size ${num(pool.pool_size)} · overflow ${num(pool.max_overflow)} · recycle ${num(pool.pool_recycle)}s`)}
        </div>
        <div class="sep"></div>
        <div class="muted small">
          ${info.envLock
            ? `数据库选择由环境变量 <code>${escapeHtml(info.envLock)}</code> 接管，配置文件里的 driver 不生效。`
            : `切换驱动就是改写上面这个配置文件里的 <code>database.driver</code>。`}
        </div>
      </div>

      <div class="card">
        <div class="card-h"><h3>切换数据库</h3><span class="muted small">重启后生效</span></div>
        <div class="muted small" style="margin-bottom:10px">
          切换<b>只改写配置文件</b>，当前进程不会跟着换库；
          重启后连的是<b>另一个库</b>，<b>当前账本数据不会迁移过去</b>。
          原库不会被删除 —— 把驱动切回来仍能读到它。
        </div>
        <div class="col" style="gap:10px">
          ${opts.map(o => dbOptionHTML(o, canSwitch)).join('')}
        </div>
      </div>
    </div>

    <div class="card" style="margin-top:14px">
      <div class="card-h"><h3>清除账本数据</h3><span class="muted small">不可撤销</span></div>
      <div class="muted small">
        把当前数据库里的账本数据清空，回到「刚装好」的状态：账户 / 流水 / 分期 / 对账 /
        结账记录 / 交易对象全部清掉，<b>币种、分组、标签、汇率中间价也一并清</b>，
        只留下系统科目与默认目录。
        与「数据管理 → 清空所有数据」的区别：后者会保留你自定义的币种与分组。
        只清数据、不动表结构，主题与壁纸设置也不受影响，另一个数据库更是完全不受影响。
        建议先到「数据管理」导出 JSON 备份。
      </div>
      <div class="row" style="gap:8px;margin-top:12px">
        <button class="btn danger" data-act="db-purge">清除账本数据</button>
      </div>
    </div>
  `;
}

/** 切换驱动前的警告弹窗 —— 必须勾选确认才能提交。 */

export function openDbSwitchDialog(option) {
  const info = DBINFO || {};
  const c = DB.counts || {};
  const activeOpt = (info.options || []).find(o => o.active) || {};

  openModal({
    title: `切换到 ${dbLabel(option.id)}？`,
    body: `
      <div class="notice warn">
        <strong>请先确认这两件事：</strong>
        <ol style="margin:8px 0 0 18px;padding:0">
          <li><b>需要重启后端才会生效。</b>本页只改写 <code>config.yaml</code>，
              当前进程仍然连着 ${escapeHtml(dbLabel(info.running))}。</li>
          <li><b>数据不会跟着迁移。</b>重启后连的是另一个库
              <code>${escapeHtml(option.target || '—')}</code>，
              你现在的 ${num(c.accounts)} 个账户、${num(c.transactions)} 笔流水不会出现在那里
              （新库首次启动会灌入示例数据）。</li>
        </ol>
      </div>
      <div class="muted small" style="margin-top:12px">
        原库不会被删除 —— 把驱动切回 ${escapeHtml(dbLabel(activeOpt.id))} 就能重新读到这份数据。
        切换前建议先到「数据管理」导出 JSON 备份。
      </div>
      <label class="row" style="gap:8px;align-items:flex-start;margin-top:14px;cursor:pointer">
        <input type="checkbox" id="db-ack" style="margin-top:2px">
        <span>我已了解：<b>需要重启</b>，且新库中<b>看不到当前数据</b>。</span>
      </label>`,
    footer: `<button class="btn" data-close>取消</button>
             <button class="btn danger" id="db-go" disabled>确认切换</button>`,
    onMount(bg) {
      const ack = bg.querySelector('#db-ack');
      const go = bg.querySelector('#db-go');
      ack.addEventListener('change', () => { go.disabled = !ack.checked; });
      go.addEventListener('click', async () => {
        closeModal();
        try {
          const r = await API.dbSwitchDriver(option.id);
          await render();
          toast(r.changed
            ? `已写入配置：${dbLabel(r.configured)}。重启后端后生效`
            : `${dbLabel(r.configured)} 已经是当前配置，无需改动`, 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/** 清除账本数据前的确认弹窗 —— 同样必须勾选。 */

export function openDbPurgeDialog() {
  const info = DBINFO || {};
  const c = DB.counts || {};
  const other = (info.options || []).find(o => !o.active) || {};

  openModal({
    title: '清除账本数据',
    body: `
      <div class="notice danger">
        <strong>此操作不可撤销。</strong>
        将清空 <b>${escapeHtml(dbLabel(info.running))}</b> 库里的账本数据，并恢复到「刚装好」的状态。
      </div>
      <div class="sheet" style="margin-top:12px">
        ${sheetRow('会清掉', `账户 ${num(c.accounts)} · 流水 ${num(c.transactions)} · 分期 ${num(c.installments)} · 对账 ${num(c.reconciliations)}`)}
        ${sheetRow('连这些也清', '币种 / 分组 / 标签 / 交易对象 / 汇率中间价')}
        ${sheetRow('会保留', '系统科目、默认目录、主题与壁纸设置')}
        ${sheetRow('所在数据库', escapeHtml(dbLabel(info.running)))}
      </div>
      <div class="muted small" style="margin-top:12px">
        只清数据、不动表结构；另一个数据库${other.id ? `（${escapeHtml(dbLabel(other.id))}）` : ''}完全不受影响。
        想留一份能恢复的备份，请先到「数据管理」导出 JSON。
      </div>
      <label class="row" style="gap:8px;align-items:flex-start;margin-top:14px;cursor:pointer">
        <input type="checkbox" id="purge-ack" style="margin-top:2px">
        <span>我已了解此操作<b>不可撤销</b>，并已导出备份（或确认不需要）。</span>
      </label>`,
    footer: `<button class="btn" data-close>取消</button>
             <button class="btn danger" id="purge-go" disabled>清除账本数据</button>`,
    onMount(bg) {
      const ack = bg.querySelector('#purge-ack');
      const go = bg.querySelector('#purge-go');
      ack.addEventListener('change', () => { go.disabled = !ack.checked; });
      go.addEventListener('click', async () => {
        closeModal();
        try {
          const r = await API.dbPurge();
          // 设置页每帧都会重新取数（render → loadSettingsTabData），
          // 所以不用手工清缓存，重拉即可
          await reload();
          const removed = (r && r.removed) || {};
          toast(`已清除账本数据（${num(removed.transactions)} 笔流水、${num(removed.accounts)} 个账户）`, 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/* ------------------------------------------------------------
 * 标签：月末结账
 * ------------------------------------------------------------ */
/** 结账单里的一行：左标题右数值。 */
