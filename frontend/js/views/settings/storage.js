/* ============================================================
 * 设置 · 系统设置（系统信息 / 备份恢复 / 数据量 / 数据库切换 / 清库）
 * ------------------------------------------------------------
 * 这个标签合并了原来的「数据管理」与「数据库」两页，现名「系统设置」。
 *
 * 合并的理由：两者回答的是同一个问题的两半 ——
 *   · 「数据管理」= 账本**内容**的备份、导入、清空；
 *   · 「数据库」  = 这些内容**存在哪里**（SQLite 文件还是 PostgreSQL）、怎么换地方。
 * 分成两个标签时，「清空所有数据」与「清除账本数据」这两个只差两个字、
 * 后果却不一样的按钮隔着一次点击；而它们的说明文案本来就在互相引用
 * （「与『数据管理 → 清空所有数据』的区别：后者会保留你自定义的币种与分组」）。
 * 现在它们并排在同一张「危险操作」卡片里，区别一眼可见。
 *
 * 改名理由（原「存储与数据」）：加入「系统信息」卡片（版本号）后，
 * 这一页已经不止讲存储了，「存储与数据」框不住。
 *
 * ⚠️ **内部 id 仍是 `storage`**（标签表里`t: 'storage'`）——
 *    改名只动 `lbl`。id 是路由与收藏链接的依据，改它会让旧的
 *    `#/settings/storage` 全部失效（见 core/catalog.js 的 TAB_ALIASES）。
 *
 * 危险动作一律走「勾选确认」弹窗，不做成一键按钮：
 *   · 切换驱动       = 改配置文件，重启后才换库，**当前数据不会跟过去**
 *   · 清除账本数据   = 立刻清空当前库，不可撤销
 * ============================================================ */
import { API } from '../../core/api.js';
import { escapeHtml, num } from '../../core/dom.js';
import { fmtBytes } from '../../core/format.js';
import { closeModal, openModal } from '../../core/modal.js';
import { handleError, toast } from '../../core/notify.js';
import { requestRender } from '../../core/render-hook.js';
import { reload } from '../../core/session.js';
import { DB, DBINFO } from '../../core/store.js';
import { sheetRow } from '../../ui/form-controls.js';

export const DB_LABEL = { sqlite: 'SQLite', postgresql: 'PostgreSQL' };

/* Bark 的取值域。**必须与后端 `services/bark.py` 的白名单逐字一致** ——
   写岔了不会报错，只会让那个选项被后端静默归一成「用默认」，用户看到的是
   「我明明选了时效性，怎么还是不亮屏」。
   级别里 `timeSensitive` 是**驼峰**，大小写错了同样静默失效。

   密钥长度直接写进算法选项（而不是另做一个会随选择变化的提示）：
   选项少、长度是算法的固有属性，写在一起用户一眼就能对上手机 App 里的要求，
   也省掉一段要在 change 事件里维护的联动。 */
const BARK_LEVELS = [
  ['', '默认（立即亮屏）'],
  ['active', 'active · 立即亮屏'],
  ['timeSensitive', 'timeSensitive · 时效性，专注模式也能显示'],
  ['passive', 'passive · 只进通知列表，不亮屏'],
  ['critical', 'critical · 重要警告，静音也响（需手机端授权）'],
];
const BARK_ALGOS = [
  ['AES128', 'AES128 · 密钥 16 位'],
  ['AES192', 'AES192 · 密钥 24 位'],
  ['AES256', 'AES256 · 密钥 32 位'],
];
const BARK_MODES = [
  ['CBC', 'CBC（推荐）'],
  ['ECB', 'ECB'],
  ['GCM', 'GCM'],
];

/** ``[['v','l'],…]`` + 当前值 → ``<option>`` 串。空值项由列表自己给出。 */
const barkOptions = (pairs, current) => pairs.map(([v, lbl]) =>
  `<option value="${escapeHtml(v)}"${(current || '') === v ? ' selected' : ''}>${lbl}</option>`
).join('');

export const dbLabel = id => DB_LABEL[id] || id || '—';

/** 数据库结构版本（Alembic）的展示文案。
 *  读不到时明说「未知」而不是显示空白 —— 空白会被误读成「没有版本」，
 *  而真实原因是「这个库没有版本记录」，两者含义完全不同。 */
export const dbSchemaLabel = () => DBINFO?.system?.schemaVersion || '未知';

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

export function mountSetStorage(body) {
  const info = DBINFO;
  const c = DB.counts || {};
  if (!info) { body.innerHTML = '<div class="empty">加载中…</div>'; return; }

  const opts = info.options || [];
  const activeOpt = opts.find(o => o.active) || {};
  const pool = info.pool || {};
  const canSwitch = info.configWritable !== false;

  // 存储引擎配置（由 database.snapshot 的 storage 字段带回，与 dbInfo 同一请求）
  const st = info.storage || {};
  const stEngine = st.engine || 'local';
  const stRestart = st.restartRequired || false;
  const wd = st.webdav || {};
  const isWebdav = stEngine === 'webdav';
  const engineLabel = e => e === 'webdav' ? 'WebDAV' : '本地存储';

  /* 引擎选择渲染成**两张可点卡片**，而不是一条 <select>。
     好处有两层：
       · 每张卡片自带一句「它是什么 / 什么时候选它」，不必另写一段说明；
       · **当前配置的那张自带徽标**（生效中 / 待重启生效）——
         原先「当前引擎 + 运行中引擎」两行键值表里的信息于是直接长在选项上，
         既省掉一张表，也不会出现「说明和下拉框对不上」的割裂感。
     选中态由 CSS 的 `:has()` 从 radio 的 checked 推导（见 style.css 的
     `.engine-opt:has(input:checked)`），所以这里不需要维护任何 class。 */
  const engineOpt = (id, name, desc) => {
    const on = stEngine === id;
    return `<label class="engine-opt">
      <input type="radio" name="storage-engine" value="${id}"${on ? ' checked' : ''}>
      <div class="engine-opt-main">
        <div class="engine-opt-t">
          <strong>${escapeHtml(name)}</strong>
          ${on ? (stRestart
            ? '<span class="badge warn">待重启生效</span>'
            : '<span class="badge accent">生效中</span>') : ''}
        </div>
        <div class="muted small">${escapeHtml(desc)}</div>
      </div>
    </label>`;
  };

  /* 系统信息（版本号等）。数据来自 /api/db/info 的 system 字段
     —— 后端 core/version.py 是版本号的唯一真相源，前端不自己存一份，
     否则两处会各自漂移（改了一处、界面还显示旧的，而且不报错）。 */
  const sys = info.system || {};

  /* 「系统信息」卡片右上角的「版本历史」是**真链接**（`<a href="#/changelog">`）
     而不是按钮 + 事件：可中键开新标签、可右键复制地址，与侧栏菜单项同一套做法。
     目标是独立视图（`catalog.js` 的 VIEWS + `views/changelog.js`）而不是本页的
     一个折叠块 —— 一版的变更条目几十条，挤在这个设置面板里要一层套一层地滚；
     而且从那里返回要回的是**系统设置这一个标签**，独立页面的返回语义才明确。 */

  /* 通知设置：数据来自 /api/state 快照里的 settings 段（`DB.settings`），
     与待办模块共用同一份真相 —— 不要另开接口，否则会出现「设置页显示已开、
     提醒却不来」这种两处漂移。 */
  const s = DB.settings || {};
  const notifyInApp = s.todoNotifyInApp !== false;
  const barkEnabled = s.notifyBarkEnabled === true;
  const barkServer = s.notifyBarkServer || 'https://api.day.app';
  const barkKey = s.notifyBarkKey || '';
  const barkGroup = s.notifyBarkGroup || '';
  const barkSound = s.notifyBarkSound || '';
  const barkIcon = s.notifyBarkIcon || '';
  const barkLevel = s.notifyBarkLevel || '';
  /* 加密三段。默认值只在**展示**时补（AES128 / CBC 是 Bark App 里排第一的选项）；
     存进库里的仍是 NULL，语义是「用户没特别选过」，与「选过 AES128」分开。 */
  const barkCrypto = s.notifyBarkCrypto === true;
  const barkCryptoKey = s.notifyBarkCryptoKey || '';
  const barkCryptoAlgo = s.notifyBarkCryptoAlgo || 'AES128';
  const barkCryptoMode = s.notifyBarkCryptoMode || 'CBC';
  /* 设备 Key 的条数：summary 上显示「已设置 · 2 台设备」比只显示「已设置」有用，
     因为「多设备」正是这一版新增的能力，用户需要看见自己填的生效了没有。 */
  const barkKeyCount = (barkKey.match(/[^\s,;]+/g) || []).length;

  /* ⚠️ 下面 WebDAV 那几个 input 必须带 `class="input"`：
     裸 input 不会继承面板配色（`.input` 才带 background/color），
     而系统开了暗色偏好时浏览器会把裸 input 渲染成**黑底**，
     页面是浅色主题时就是「黑底 + 深色字」，一个字也看不清。
     根因与兜底见 `css/style.css` 里 `html{color-scheme:...}` 那条。 */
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

    <div class="card" style="margin-bottom:14px">
      <div class="card-h">
        <h3>系统信息</h3>
        <span class="muted small">当前版本</span>
        <a class="btn sm ml" href="#/changelog" title="看看每一版改了什么">版本历史</a>
        <a class="btn sm" href="#/architecture" title="查看系统架构文档">系统架构</a>
      </div>
      <div class="sheet">
        ${sheetRow('版本', `<strong style="font-size:15px">${escapeHtml(sys.label || 'V—')}</strong>`)}
        ${sheetRow('后端框架', `FastAPI ${escapeHtml(sys.api || '—')}`)}
        ${sheetRow('ORM', `SQLAlchemy ${escapeHtml(sys.orm || '—')}`)}
        ${sheetRow('数据库结构版本', escapeHtml(dbSchemaLabel()))}
      </div>
      <div class="sep"></div>
      <div class="muted small">
        数据库结构由 <strong>Alembic</strong> 管理，启动时自动升级到最新版本 ——
        这一行是当前库记录的结构版本，与上面的应用版本是两回事：
        应用出新功能不一定要改结构，改结构也不一定意味着应用变了。
      </div>
      <div class="sep"></div>
      <div id="update-section">
        <div class="row" style="gap:8px;align-items:center;margin-bottom:8px">
          <button class="btn sm" data-act="check-update">检查更新</button>
          <span class="muted small" id="update-status"></span>
        </div>
        <div id="update-detail"></div>
      </div>
    </div>

    <div class="grid grid-2">
      <div class="card">
        <div class="card-h"><h3>备份与恢复</h3></div>
        <div class="muted small" style="margin-bottom:10px">
          导出的备份包是完整账本（账户 / 流水 / 币种 / 标签 / 分期 / 对账 / 结账记录），
          可在任意机器上导入还原。支持 .zip 和 .json 两种格式。
        </div>
        <div class="col" style="gap:8px">
          <button class="btn" data-act="export-json">导出备份</button>
          <label class="btn" style="cursor:pointer"><input type="file" accept=".zip,.json" data-act="import-json" style="display:none">导入备份</label>
        </div>
        <div class="sep"></div>
        <div class="muted small">
          清空 / 重置这类不可撤销的操作收在下面那张<b>危险操作</b>卡片里，
          与「清除账本数据」并排 —— 两者只差两个字，先看清区别再点。
        </div>
      </div>

      <div class="card">
        <div class="card-h"><h3>当前数据量</h3></div>
        <div class="sheet">
          <div class="sheet-row"><span class="k">账户</span><span class="v">${c.accounts || 0} 个</span></div>
          <div class="sheet-row"><span class="k">系统科目</span><span class="v">${c.systemAccounts || 0} 个</span></div>
          <div class="sheet-row"><span class="k">流水</span><span class="v">${c.transactions || 0} 笔</span></div>
          <div class="sheet-row"><span class="k">回收站</span><span class="v">${c.trashed || 0} 笔</span></div>
          <div class="sheet-row"><span class="k">分期计划</span><span class="v">${c.installments || 0} 个</span></div>
          <div class="sheet-row"><span class="k">对账记录</span><span class="v">${c.reconciliations || 0} 条</span></div>
          <div class="sheet-row"><span class="k">已结账期间</span><span class="v">${c.closings || 0} 期</span></div>
        </div>
        <div class="sep"></div>
        <div class="muted small">
          数据存储于服务端 · 当前数据库：<strong>${escapeHtml(dbLabel(info.driver))}</strong>
          ${info.restartRequired
            ? ` → 已配置为 <strong>${escapeHtml(dbLabel(info.configured))}</strong>（重启后生效）`
            : ''}
        </div>
      </div>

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
      <div class="card-h"><h3>存储</h3><span class="muted small">附件存放位置 · 重启后生效</span></div>
      <div class="muted small" style="margin-bottom:12px">
        附件（发票、合同、照片等文件）默认存在后端本机，也可以改存到 WebDAV 服务器（如 Nextcloud），不占本地空间。
        换存放位置<b>只改写配置文件</b>，重启后端后才生效，且<b>只影响之后新上传的附件</b> ——
        已落库的附件仍按当初的存放位置生成预览链接，切回来也照样打得开。
      </div>
      ${stRestart ? `
      <div class="notice warn" style="margin-bottom:12px">
        <strong>已改配置，等待重启。</strong>
        重启后端之后，新上传的附件才会改走 <strong>${escapeHtml(engineLabel(stEngine))}</strong>。
      </div>` : ''}

      <div class="engine-opts">
        ${engineOpt('local', '本地存储', '存在后端本机的附件目录下，零配置、速度最快。')}
        ${engineOpt('webdav', 'WebDAV', '存到 WebDAV 服务器（Nextcloud 等），不占本地空间；需要先在下面填好端点与账号。')}
      </div>
      <div class="muted small" style="margin-top:8px">
        选「本地存储」时下面的 WebDAV 配置会被保留但不使用，随时可以切回来。
      </div>

      <details class="storage-section"${isWebdav ? ' open' : ''}>
        <summary>WebDAV 配置 <span class="muted small">${wd.hasUsername ? '· 已设置' : '· 未设置'}</span></summary>
        <div class="col" style="gap:10px;margin-top:10px">
          <label class="field">
            <span class="k">端点地址</span>
            <input class="input" type="url" id="storage-webdav-base-url" value="${escapeHtml(wd.baseUrl || '')}" placeholder="https://dav.example.com/remote.php/dav/files/user">
          </label>
          <div class="grid grid-2" style="gap:10px">
            <label class="field">
              <span class="k">用户名</span>
              <input class="input" type="text" id="storage-webdav-username" value="${escapeHtml(wd.username || '')}" placeholder="WebDAV 账号">
            </label>
            <label class="field">
              <span class="k">密码</span>
              <input class="input" type="password" id="storage-webdav-password" value="${escapeHtml(wd.password || '')}" placeholder="${wd.hasPassword ? '已设置（输入新值覆盖，留空不改）' : '未设置'}">
            </label>
          </div>
          <label class="field">
            <span class="k">默认存储路径</span>
            <input class="input" type="text" id="storage-webdav-base-path" value="${escapeHtml(wd.basePath || '')}" placeholder="留空=根目录，如 附件 或 附件/账本">
          </label>
          <div class="muted small" style="margin-top:-4px">
            WebDAV 用 HTTP Basic Auth。端点填到用户根目录（如 Nextcloud 的
            <code>/remote.php/dav/files/用户名</code>）。预览/下载走后端流式代理，不暴露凭据。
          </div>
        </div>
      </details>

      <div class="row" style="gap:8px;margin-top:12px">
        <button class="btn sm" data-act="storage-test">测试连接</button>
        <button class="btn sm primary" data-act="storage-save">保存配置</button>
      </div>
    </div>

    <div class="card" style="margin-top:14px">
      <div class="card-h"><h3>附件占用</h3><span class="muted small">按当前账本统计</span></div>
      <div class="sheet" id="attach-stats">
        <div class="muted small">统计中…</div>
      </div>
      <div class="sep"></div>
      <div class="muted small">
        同一文件重复上传只物理存一份（内容去重），「去重节省」就是它省下来的空间。
        已删除的附件在回收站里、物理文件仍保留，不计入上面的占用 ——
        回收站清空（物理清理任务）落地后这里会跟着变。
      </div>
    </div>

    <div class="card" style="margin-top:14px">
      <div class="card-h"><h3>通知设置</h3><span class="muted small">站内信 · Bark 推送</span></div>
      <div class="muted small" style="margin-bottom:12px">
        待办到期或规则触发时按下面的开关发提醒：<b>站内信</b>留在应用里（顶栏铃铛 + 未读角标），
        <b>Bark</b> 直接推到手机（需在手机上安装 Bark App 并拿到设备 Key）。两条通道各自独立，
        可以只开一条。
      </div>

      <label class="row" style="gap:8px;cursor:pointer;margin-bottom:8px">
        <input type="checkbox" id="notify-in-app"${notifyInApp ? ' checked' : ''}>
        <span>站内信通知 <span class="muted small">应用内铃铛，永远保留记录</span></span>
      </label>
      <label class="row" style="gap:8px;cursor:pointer">
        <input type="checkbox" id="notify-bark"${barkEnabled ? ' checked' : ''}>
        <span>Bark 推送 <span class="muted small">推送到 iPhone / iPad</span></span>
      </label>

      <details class="storage-section" style="margin-top:10px"${barkKeyCount ? ' open' : ''}>
        <summary>Bark 配置 <span class="muted small">${
          barkKeyCount ? `· 已设置 ${barkKeyCount} 台设备` : '· 未设置'}</span></summary>
        <div class="col" style="gap:10px;margin-top:10px">
          <label class="field">
            <span class="k">服务地址</span>
            <input class="input" type="text" id="notify-bark-server" value="${escapeHtml(barkServer)}" placeholder="https://api.day.app">
          </label>
          <label class="field">
            <span class="k">设备 Key <span class="muted small">多台设备一行一个</span></span>
            <textarea class="textarea" id="notify-bark-key" rows="3"
              placeholder="Bark App 首页地址里的那一串；多台手机就一行填一个">${escapeHtml(barkKey)}</textarea>
          </label>
          <div class="grid grid-2" style="gap:10px">
            <label class="field">
              <span class="k">分组（可选）</span>
              <input class="input" type="text" id="notify-bark-group" value="${escapeHtml(barkGroup)}" placeholder="如 记账">
            </label>
            <label class="field">
              <span class="k">铃声（可选）</span>
              <input class="input" type="text" id="notify-bark-sound" value="${escapeHtml(barkSound)}" placeholder="如 alarm">
            </label>
          </div>
          <div class="grid grid-2" style="gap:10px">
            <label class="field">
              <span class="k">通知图标（可选）</span>
              <input class="input" type="text" id="notify-bark-icon" value="${escapeHtml(barkIcon)}" placeholder="图片 URL">
            </label>
            <label class="field">
              <span class="k">推送级别</span>
              <select class="select" id="notify-bark-level">${barkOptions(BARK_LEVELS, barkLevel)}</select>
            </label>
          </div>
          <div class="muted small">
            在 App Store 安装 <b>Bark</b> 并打开，首页会给出
            <code>https://api.day.app/你的Key</code> 这样的地址，把最后的 Key 填进上面即可
            （整条地址直接粘进来也行）。自建 Bark 服务器时改「服务地址」。
            <br>分组与铃声留空就用 Bark 默认；<b>图标</b>填图片 URL，会替换通知里的 Bark 图标
            （iOS 15+，手机侧按 URL 缓存，同一张图只下一次；建议用固定不变的地址）。
          </div>

          <details class="storage-section"${barkCrypto ? ' open' : ''}>
            <summary>端到端加密 <span class="muted small">${
              barkCrypto ? '· 已开启' : '· 未开启（推送内容对 Bark 服务器可见）'}</span></summary>
            <div class="col" style="gap:10px;margin-top:10px">
              <label class="row" style="gap:8px;cursor:pointer">
                <input type="checkbox" id="notify-bark-crypto"${barkCrypto ? ' checked' : ''}>
                <span>加密推送内容 <span class="muted small">Bark 服务器与苹果 APNs 都看不到明文</span></span>
              </label>
              <div class="grid grid-2" style="gap:10px">
                <label class="field">
                  <span class="k">算法</span>
                  <select class="select" id="notify-bark-crypto-algo">${barkOptions(BARK_ALGOS, barkCryptoAlgo)}</select>
                </label>
                <label class="field">
                  <span class="k">模式</span>
                  <select class="select" id="notify-bark-crypto-mode">${barkOptions(BARK_MODES, barkCryptoMode)}</select>
                </label>
              </div>
              <label class="field">
                <span class="k">加密密钥</span>
                <input class="input" type="text" id="notify-bark-crypto-key" value="${escapeHtml(barkCryptoKey)}"
                  autocomplete="off" placeholder="与手机 App 里填的那一串完全一致">
              </label>
              <div class="muted small">
                <b>先在手机 App 里设好，再照着填这里。</b>Bark App →「推送加密 → 加密设置」里
                选择算法与模式、填写同一串密钥；<b>上表选了什么，手机里就得选什么</b>，
                密钥长度要对得上（AES128 16 位 / AES192 24 位 / AES256 32 位，只填可打印字符）。
                任一处不一致，手机上只会显示 <code>Decryption Failed</code>。
                每次推送会随机生成 IV 一并下发，所以不需要在这里填 IV。
                加密覆盖标题 / 正文 / 分组 / 铃声 / 图标 / 级别这些<b>内容</b>参数。
              </div>
            </div>
          </details>
        </div>
      </details>

      <div class="row" style="gap:8px;margin-top:12px">
        <button class="btn sm" data-act="bark-test">发送测试推送</button>
        <button class="btn sm primary" data-act="notify-save">保存通知设置</button>
      </div>
    </div>

    <div class="card" style="margin-top:14px">
      <div class="card-h"><h3>危险操作</h3><span class="muted small">都不可撤销，建议先导出备份</span></div>
      <div class="sheet">
        ${sheetRow('重置为示例数据', '清空后灌入一份示例账本（账户 / 流水 / 分期都换成演示数据）')}
        ${sheetRow('清空所有数据', '清掉账户 / 流水 / 分期 / 对账 / 标签，<b>保留</b>币种表与分组')}
        ${sheetRow('清除账本数据', '上面那些之外，<b>连币种 / 分组 / 标签 / 交易对象 / 汇率中间价也清</b>，只留系统科目与默认目录')}
        ${sheetRow('三者共同点', '只清数据、不动表结构；主题与壁纸设置不受影响；另一个数据库完全不受影响')}
      </div>
      <div class="row" style="gap:8px;margin-top:12px">
        <button class="btn warn" data-act="reset-demo">重置为示例数据</button>
        <button class="btn danger" data-act="clear-all">清空所有数据</button>
        <button class="btn danger" data-act="db-purge">清除账本数据</button>
      </div>
      <div class="muted small" style="margin-top:10px">
        想留一份能恢复的备份，先在上面「备份与恢复」里导出 JSON。
      </div>
    </div>
  `;

  // 「当前数据量」卡里的存储位置在合并前是异步回填的（那时数据管理标签还不知道
  // 驱动信息）。现在 DBINFO 已经随标签一起取回来了，同步渲染即可 —— 少一次闪一下。

  /* 附件占用统计：单独一个请求、异步回填 —— 不放进主取数链路
     （loadSettingsTabData）是因为它慢不了一点但纯锦上添花，别让整页等它。
     失败时写明「读取失败」，留白会被误读成「0 个附件」。 */
  const statsEl = body.querySelector('#attach-stats');
  if (statsEl) {
    API.attachmentStorageStats().then((s) => {
      const saved = (s.savedBytes || 0) > 0;
      statsEl.innerHTML = [
        sheetRow('附件', `${num(s.count)} 个`),
        saved ? sheetRow('去重命中', `${num(s.dedupHits)} 个附件复用了已有文件`) : '',
        sheetRow('占用空间', `<strong style="font-size:15px">${fmtBytes(s.physicalBytes || 0)}</strong>${
          saved ? ` <span class="muted small">未去重需 ${fmtBytes(s.totalBytes || 0)}</span>` : ''}`),
        saved ? sheetRow('去重节省', `<strong style="font-size:15px">${fmtBytes(s.savedBytes)}</strong>`) : '',
        num(s.trashedCount) ? sheetRow('回收站', `${num(s.trashedCount)} 个（文件仍保留）`) : '',
      ].filter(Boolean).join('');
    }).catch(() => {
      statsEl.innerHTML = '<div class="muted small">统计读取失败（后端未响应）</div>';
    });
  }
}

/* ------------------------------------------------------------
 * 切换数据库驱动前的警告弹窗 —— 必须勾选确认才能提交。
 * ------------------------------------------------------------ */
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
        切换前建议先在本页导出 JSON 备份。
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
          await requestRender();
          toast(r.changed
            ? `已写入配置：${dbLabel(r.configured)}。重启后端后生效`
            : `${dbLabel(r.configured)} 已经是当前配置，无需改动`, 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/* ------------------------------------------------------------
 * 清除账本数据前的确认弹窗 —— 同样必须勾选。
 * ------------------------------------------------------------ */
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
        它比同页的「清空所有数据」更彻底 —— 那个会保留你自定义的币种与分组。
        想留一份能恢复的备份，请先在「备份与恢复」里导出 JSON。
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
