// AI生成
/* ============================================================
 * LedgerArk · 登录 / 注册页 / 首次初始化向导
 * ------------------------------------------------------------
 * 未认证时替换整个 #app 内容，提供登录/注册表单。
 * 首次部署（无用户）时显示初始化向导：创建管理员 → 数据库配置 → 进入应用。
 * 认证成功后刷新页面，让 app.js 重新走正常启动流程。
 *
 * 本模块同时是**启动态的终点**：index.html 的 <head> 会在首屏前给 <html> 打上
 * `boot-auth` / `boot-shell` 来划定第一个真实界面归谁（详见那边的注释），
 * 摘掉它的时机就是这里 —— 见下面的 paint()。
 * ============================================================ */
'use strict';

import { API } from './api.js';
import { setAuth, clearAuth, getToken } from './auth.js';
import { switchLedger } from './session.js';
import { toast } from './notify.js';
import { escapeHtml } from './dom.js';
import { clearImageCache } from './pwa.js';

let mode = 'login'; /* 'login' | 'register' */

/** 摘掉 <head> 内联脚本打上的启动态标记。
 *
 *  放在本模块而不是 app.js：**第一个真实首屏画完才算启动结束**，
 *  而划界的那几个函数都在这里。让调用方去记「记得摘标记」迟早会漏一处。
 *  只有未认证启动才会打这个标记（已登录路径不加类，也就无所谓摘）。 */
function endBoot() {
  document.documentElement.classList.remove('boot-auth');
}

/* 未登录页右上角的明暗主题切换。
 *
 *  data-theme 已由 index.html 的内联脚本按「localStorage 偏好 → 系统明暗」就位，
 *  这里只负责让用户能改、并把选择记进 localStorage（ledger_auth_theme）。
 *  与已登录顶栏的 #btn-theme 是两套：登录页拿不到后端用户设置，只能本地存；
 *  登录后由 core/theme.js 的 applyTheme() 读后端设置接管，两者互不干扰。
 *
 *  图标语言与顶栏 #btn-theme 一致：浅色主题显月亮（点切到深色），
 *  深色主题显太阳（点切到浅色），由 CSS 按 [data-theme] 显隐对应 svg。 */
const AUTH_THEME_TOGGLE = `<button class="auth-theme-toggle" id="btn-auth-theme" type="button" title="切换深色 / 浅色" aria-label="切换深色 / 浅色">
  <svg class="ico-moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>
  <svg class="ico-sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="4.5"/><path d="M12 1.5v2M12 20.5v2M4.22 4.22l1.42 1.42M18.36 18.36l1.42 1.42M1.5 12h2M20.5 12h2M4.22 19.78l1.42-1.42M18.36 5.64l1.42-1.42"/></svg>
</button>`;

function wireAuthThemeToggle(app) {
  const btn = app.querySelector('#btn-auth-theme');
  if (!btn) return;
  btn.addEventListener('click', () => {
    const cur = document.documentElement.getAttribute('data-theme') || 'light';
    const next = cur === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    try { localStorage.setItem('ledger_auth_theme', next); } catch { /* 隐私模式：切当前会话即可，不持久化 */ }
  });
}

/* 密码输入框右侧的「显示 / 隐藏」小图标。
 *
 *  与明暗切换同一套内联 SVG 语言：默认显眼睛（密码被遮蔽），点一下变划线眼睛
 *  （密码明文可见）。按钮 type=button 不会触发表单提交，tab 顺序仍在输入框之后。
 *  状态用 .shown 类驱动 CSS 显隐对应 svg，aria-label / title 同步给屏幕阅读器。 */
const AUTH_PW_TOGGLE = `<button type="button" class="auth-pw-toggle" aria-label="显示密码" title="显示密码">
  <svg class="ico-eye" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
  <svg class="ico-eye-off" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>
</button>`;

function wirePasswordToggle(scope) {
  scope.querySelectorAll('.auth-pw-toggle').forEach(btn => {
    btn.addEventListener('click', () => {
      const wrap = btn.closest('.auth-input-wrap');
      const input = wrap && wrap.querySelector('input');
      if (!input) return;
      const shown = input.type === 'text';
      input.type = shown ? 'password' : 'text';
      btn.classList.toggle('shown', !shown);
      btn.setAttribute('aria-label', shown ? '显示密码' : '隐藏密码');
      btn.title = shown ? '显示密码' : '隐藏密码';
    });
  });
}

/** 把一段 HTML 铺成 #app 的内容，并宣告启动结束。
 *
 *  ⚠️ 顺序不能反（先铺内容、再摘标记）：反过来的话，`boot-auth` 已经摘了、
 *  而 #app 里还是旧内容，中间就会闪一帧「可见但内容不对」——
 *  正是这次要修掉的那类问题。
 *
 *  顺手把明暗切换按钮挂上：登录 / 注册 / 初始化向导 / 账本选择都走 paint()，
 *  在这里挂一处全覆盖，免得每个 render 各自重复。按钮是 position:fixed，
 *  放在 innerHTML 末尾不影响表单查询。 */
function paint(app, html) {
  app.innerHTML = html + AUTH_THEME_TOGGLE;
  endBoot();
  wireAuthThemeToggle(app);
}

/* ============================================================
 * 账本选择（登录后 / 注册后）
 * ============================================================ */
/** 拉取可访问的非归档账本，构建选择卡片 HTML。
 *  返回 ``null`` 表示没有可用账本（已触发 ``location.reload()`` 兜底）。 */
async function fetchLedgerCards() {
  let ledgers = [];
  try {
    const data = await API.ledgers();
    ledgers = (data.ledgers || []).filter(l => !l.isArchived);
  } catch { /* 接口不可用，直接进入应用 */ }

  if (ledgers.length === 0) {
    location.reload();
    return null;
  }

  return ledgers.map(l => {
    const kindLabel = l.kind === 'personal' ? '个人' : (l.kind === 'team' ? '团队' : '企业');
    const roleLabel = { owner: '所有者', admin: '管理员', write: '可编辑', read: '只读' }[l.role] || l.role || '';
    return `<button type="button" class="ledger-pick-card" data-id="${l.id}">
      <span class="ledger-pick-icon" aria-hidden="true">📓</span>
      <span class="ledger-pick-info">
        <span class="ledger-pick-name">${escapeHtml(l.name)}</span>
        <span class="ledger-pick-meta">
          <span class="badge">${kindLabel}</span>
          <span class="badge">${roleLabel}</span>
          ${l.baseCurrency ? `<span class="muted small">${escapeHtml(l.baseCurrency)}</span>` : ''}
        </span>
        ${l.description ? `<span class="muted small">${escapeHtml(l.description)}</span>` : ''}
      </span>
    </button>`;
  }).join('');
}

/** 给已渲染的账本选择卡片挂点击：switchLedger → reload。 */
function wireLedgerCards(container) {
  container.querySelectorAll('.ledger-pick-card').forEach(card => {
    card.addEventListener('click', async () => {
      const id = card.dataset.id;
      try {
        /* 走统一入口：顺带把 defaultLedgerId 回写进缓存，
           否则登录后整个会话的「当前账本」都停留在登录那一刻的快照 */
        await switchLedger(id);
      } catch { /* 设置默认失败也允许进入 */ }
      location.reload();
    });
  });
}

async function showLedgerPicker() {
  const app = document.getElementById('app');
  if (!app) return;

  const cards = await fetchLedgerCards();
  if (cards === null) return;

  paint(app, `
    <div class="auth-page">
      <div class="auth-card auth-card-wide">
        <div class="auth-brand">
          <div class="brand-logo"></div>
          <div class="brand-name">选择账本</div>
          <div class="brand-sub">选择一个账本开始记账</div>
        </div>
        <div class="ledger-pick-list">${cards}</div>
      </div>
    </div>`);

  wireLedgerCards(app);
}

export function showLogin() {
  mode = 'login';
  render();
}

/* ============================================================
 * 首次初始化向导
 * ============================================================
 * 流程：创建管理员 → 数据库配置 → 选择账本 → 进入应用。
 *
 * 之所以最后一步是「选择账本」而不是直接进入：注册时后端会自动建一个
 * 演示账本并设为默认，但用户可能想先看一眼有哪些账本、或新建一个
 * 不同类型（个人 / 企业）的账本再开始。直接 reload 会跳过这个选择，
 * 用户被默认账本「绑死」到演示数据里，要换还得去设置中心翻。
 * 让向导的终点就是「选一本开始记」，与登录后的 showLedgerPicker 同构。
 */
let setupStep = 0; /* 0=创建管理员, 1=数据库配置, 2=选择账本 */

export async function showSetup() {
  setupStep = 0;
  await renderSetup();
}

async function renderSetup() {
  const app = document.getElementById('app');
  if (!app) return;

  if (setupStep === 0) {
    renderSetupAdmin(app);
  } else if (setupStep === 1) {
    await renderSetupDatabase(app);
  } else if (setupStep === 2) {
    await renderSetupPickLedger(app);
  }
}

function renderSetupAdmin(app) {
  paint(app, `
    <div class="auth-page">
      <div class="auth-card auth-card-wide">
        <div class="auth-brand">
          <div class="brand-logo"></div>
          <div class="brand-name">LedgerArk · 初始化</div>
          <div class="brand-sub">第 1 步 / 共 3 步 · 创建管理员账户</div>
        </div>
        <div class="setup-progress">
          <div class="setup-step active">1. 管理员</div>
          <div class="setup-step">2. 数据库</div>
          <div class="setup-step">3. 选择账本</div>
        </div>
        <form id="setup-form" class="auth-form">
          <p class="setup-desc">首次部署，请创建管理员账户。管理员可管理用户、配置系统。</p>
          <label class="auth-field">
            <span>用户名</span>
            <input type="text" id="setup-username" autocomplete="username" required
                   minlength="2" maxlength="64" pattern="[A-Za-z0-9_\\-]+"
                   placeholder="字母、数字、下划线、短横线">
          </label>
          <label class="auth-field">
            <span>密码</span>
            <input type="password" id="setup-password" autocomplete="new-password" required
                   minlength="6" maxlength="128" placeholder="至少 6 位">
          </label>
          <label class="auth-field">
            <span>显示名称（可选）</span>
            <input type="text" id="setup-display-name" maxlength="64" placeholder="留空则用用户名">
          </label>
          <button type="submit" class="auth-submit">创建管理员账户</button>
        </form>
      </div>
    </div>`);

  const form = app.querySelector('#setup-form');
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const username = app.querySelector('#setup-username').value.trim();
    const password = app.querySelector('#setup-password').value;
    const displayName = app.querySelector('#setup-display-name')?.value.trim() || null;
    const submitBtn = app.querySelector('.auth-submit');
    submitBtn.disabled = true;
    submitBtn.textContent = '创建中…';

    try {
      const resp = await API.register(username, password, displayName);
      setAuth(resp.token, resp.user);
      toast('管理员账户创建成功', 'success');
      setupStep = 1;
      await renderSetup();
    } catch (err) {
      toast(err.message || '创建失败', 'error');
      submitBtn.disabled = false;
      submitBtn.textContent = '创建管理员账户';
    }
  });

  app.querySelector('#setup-username')?.focus();
}

async function renderSetupDatabase(app) {
  let dbInfo = null;
  try {
    dbInfo = await API.dbInfo();
  } catch { /* 后端可能未启动，忽略 */ }

  const driver = dbInfo?.current?.driver || 'sqlite';
  const driverLabel = driver === 'postgres' ? 'PostgreSQL' : 'SQLite';
  const isPostgres = driver === 'postgres';

  paint(app, `
    <div class="auth-page">
      <div class="auth-card auth-card-wide">
        <div class="auth-brand">
          <div class="brand-logo"></div>
          <div class="brand-name">LedgerArk · 初始化</div>
          <div class="brand-sub">第 2 步 / 共 3 步 · 数据库配置</div>
        </div>
        <div class="setup-progress">
          <div class="setup-step done">1. 管理员 ✓</div>
          <div class="setup-step active">2. 数据库</div>
          <div class="setup-step">3. 选择账本</div>
        </div>
        <form id="setup-db-form" class="auth-form">
          <p class="setup-desc">选择数据存储方式。当前使用 <strong>${driverLabel}</strong>。</p>
          <div class="setup-db-options">
            <label class="setup-db-option ${!isPostgres ? 'selected' : ''}">
              <input type="radio" name="db-driver" value="sqlite" ${!isPostgres ? 'checked' : ''}>
              <div class="setup-db-info">
                <div class="setup-db-name">SQLite</div>
                <div class="setup-db-desc">零配置本地文件数据库，适合个人使用</div>
              </div>
            </label>
            <label class="setup-db-option ${isPostgres ? 'selected' : ''}">
              <input type="radio" name="db-driver" value="postgres" ${isPostgres ? 'checked' : ''}>
              <div class="setup-db-info">
                <div class="setup-db-name">PostgreSQL</div>
                <div class="setup-db-desc">企业级数据库，支持高并发与更大数据量</div>
              </div>
            </label>
          </div>
          <div id="pg-config" class="setup-pg-config" style="${isPostgres ? '' : 'display:none'}">
            <label class="auth-field">
              <span>主机</span>
              <input type="text" id="pg-host" value="${dbInfo?.current?.host || '127.0.0.1'}" placeholder="127.0.0.1">
            </label>
            <label class="auth-field">
              <span>端口</span>
              <input type="text" id="pg-port" value="${dbInfo?.current?.port || 5432}" placeholder="5432">
            </label>
            <label class="auth-field">
              <span>数据库名</span>
              <input type="text" id="pg-database" value="${dbInfo?.current?.database || 'ledgerark'}" placeholder="ledgerark">
            </label>
            <label class="auth-field">
              <span>用户名</span>
              <input type="text" id="pg-user" value="${dbInfo?.current?.user || 'postgres'}" placeholder="postgres">
            </label>
            <label class="auth-field">
              <span>密码</span>
              <input type="password" id="pg-password" placeholder="PostgreSQL 密码">
            </label>
            <button type="button" id="pg-test-btn" class="auth-submit auth-submit-secondary">测试连接</button>
            <div id="pg-test-result" class="setup-test-result"></div>
          </div>
          <button type="submit" class="auth-submit">下一步</button>
        </form>
      </div>
    </div>`);

  /* 驱动切换：显示/隐藏 PostgreSQL 配置 */
  app.querySelectorAll('input[name="db-driver"]').forEach(radio => {
    radio.addEventListener('change', () => {
      const isPg = radio.value === 'postgres';
      app.querySelector('#pg-config').style.display = isPg ? '' : 'none';
      app.querySelectorAll('.setup-db-option').forEach(opt => opt.classList.remove('selected'));
      radio.closest('.setup-db-option').classList.add('selected');
    });
  });

  /* 测试连接 */
  const testBtn = app.querySelector('#pg-test-btn');
  if (testBtn) {
    testBtn.addEventListener('click', async () => {
      testBtn.disabled = true;
      testBtn.textContent = '测试中…';
      const result = app.querySelector('#pg-test-result');
      try {
        await API.dbTest('postgres');
        result.textContent = '✓ 连接成功';
        result.className = 'setup-test-result success';
      } catch (err) {
        result.textContent = '✗ ' + (err.message || '连接失败');
        result.className = 'setup-test-result error';
      }
      testBtn.disabled = false;
      testBtn.textContent = '测试连接';
    });
  }

  /* 提交：切换驱动（如需）并进入下一步 */
  const form = app.querySelector('#setup-db-form');
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const selected = app.querySelector('input[name="db-driver"]:checked').value;
    const form = e.currentTarget;
    const submitBtn = app.querySelector('.auth-submit');
    const errEl = app.querySelector('#auth-error');
    const showError = (msg) => {
      if (!errEl) return;
      errEl.textContent = msg;
      errEl.hidden = false;
    };
    errEl.hidden = true;
    errEl.textContent = '';
    form.setAttribute('aria-busy', 'true');
    submitBtn.disabled = true;
    submitBtn.setAttribute('aria-busy', 'true');
    submitBtn.textContent = '处理中…';

    try {
      if (selected !== driver) {
        await API.dbSwitchDriver(selected);
        toast(`已切换到 ${selected === 'postgres' ? 'PostgreSQL' : 'SQLite'}，重启后生效`, 'success');
      }
      setupStep = 2;
      await renderSetup();
    } catch (err) {
      toast(err.message || '操作失败', 'error');
      submitBtn.disabled = false;
      submitBtn.textContent = '下一步';
    }
  });
}

async function renderSetupPickLedger(app) {
  /* 拉用户可访问的账本列表。注册时后端已自动建了一本演示账本，
     所以这里通常至少有一本；万一接口失败或为空，兜底直接进应用。 */
  const cards = await fetchLedgerCards();
  if (cards === null) return;

  paint(app, `
    <div class="auth-page">
      <div class="auth-card auth-card-wide">
        <div class="auth-brand">
          <div class="brand-logo"></div>
          <div class="brand-name">LedgerArk · 初始化</div>
          <div class="brand-sub">第 3 步 / 共 3 步 · 选择账本</div>
        </div>
        <div class="setup-progress">
          <div class="setup-step done">1. 管理员 ✓</div>
          <div class="setup-step done">2. 数据库 ✓</div>
          <div class="setup-step active">3. 选择账本</div>
        </div>
        <p class="setup-desc">初始化即将完成。选择一个账本开始记账，或新建一个属于你的账本。</p>
        <div class="ledger-pick-list">${cards}</div>
        <button type="button" class="auth-submit auth-submit-secondary" id="setup-new-ledger-btn">+ 新建账本</button>
      </div>
    </div>`);

  /* 选择已有账本：走 switchLedger 统一入口（回写 defaultLedgerId），再 reload */
  wireLedgerCards(app);

  /* 新建账本：内联一个简易表单，选个人 / 企业，建完即选它进入 */
  app.querySelector('#setup-new-ledger-btn').addEventListener('click', () => {
    renderSetupNewLedger(app);
  });
}

function renderSetupNewLedger(app) {
  paint(app, `
    <div class="auth-page">
      <div class="auth-card auth-card-wide">
        <div class="auth-brand">
          <div class="brand-logo"></div>
          <div class="brand-name">LedgerArk · 初始化</div>
          <div class="brand-sub">第 3 步 / 共 3 步 · 新建账本</div>
        </div>
        <div class="setup-progress">
          <div class="setup-step done">1. 管理员 ✓</div>
          <div class="setup-step done">2. 数据库 ✓</div>
          <div class="setup-step active">3. 选择账本</div>
        </div>
        <form id="setup-ledger-form" class="auth-form">
          <p class="setup-desc">创建一个新账本。个人账本适合家庭与个人财务，企业账本适合公司账务。</p>
          <label class="auth-field">
            <span>账本名称</span>
            <input type="text" id="setup-ledger-name" maxlength="64" required placeholder="如：我的账本">
          </label>
          <div class="form-group" style="margin-bottom:16px">
            <label>账本类型</label>
            <div class="setup-db-options" id="setup-ledger-kind-options">
              <label class="setup-db-option selected">
                <input type="radio" name="setup-ledger-kind" value="personal" checked>
                <div class="setup-db-info">
                  <div class="setup-db-name">个人账本</div>
                  <div class="setup-db-desc">个人日常记账，适合家庭财务与个人资产</div>
                </div>
              </label>
              <label class="setup-db-option">
                <input type="radio" name="setup-ledger-kind" value="enterprise">
                <div class="setup-db-info">
                  <div class="setup-db-name">企业账本</div>
                  <div class="setup-db-desc">企业级记账，适合公司账务与多成员协作</div>
                </div>
              </label>
            </div>
          </div>
          <label class="auth-field">
            <span>说明（可选）</span>
            <input type="text" id="setup-ledger-desc" maxlength="200" placeholder="备注">
          </label>
          <button type="submit" class="auth-submit">创建并进入</button>
          <button type="button" class="auth-submit auth-submit-secondary" id="setup-back-btn">返回选择账本</button>
        </form>
      </div>
    </div>`);

  /* 账本类型卡片切换 */
  const kindOptions = app.querySelector('#setup-ledger-kind-options');
  if (kindOptions) {
    kindOptions.querySelectorAll('input[name="setup-ledger-kind"]').forEach(radio => {
      radio.addEventListener('change', () => {
        kindOptions.querySelectorAll('.setup-db-option').forEach(opt => opt.classList.remove('selected'));
        radio.closest('.setup-db-option').classList.add('selected');
      });
    });
  }

  app.querySelector('#setup-back-btn').addEventListener('click', () => {
    renderSetupPickLedger(app);
  });

  const form = app.querySelector('#setup-ledger-form');
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const name = app.querySelector('#setup-ledger-name').value.trim();
    if (!name) return toast('请输入账本名称', 'warn');
    const kindEl = app.querySelector('input[name="setup-ledger-kind"]:checked');
    const kind = kindEl ? kindEl.value : 'personal';
    const description = app.querySelector('#setup-ledger-desc').value.trim();
    const submitBtn = app.querySelector('.auth-submit');
    submitBtn.disabled = true;
    submitBtn.textContent = '创建中…';
    try {
      const resp = await API.createLedger({ name, kind, baseCurrency: 'CNY', description, icon: '' });
      /* 建完即选它为默认，再 reload 进应用 */
      await switchLedger(resp.ledger.id);
      toast('账本已创建', 'success');
      location.reload();
    } catch (err) {
      toast(err.message || '创建失败', 'error');
      submitBtn.disabled = false;
      submitBtn.textContent = '创建并进入';
    }
  });

  app.querySelector('#setup-ledger-name')?.focus();
}

function render() {
  const app = document.getElementById('app');
  if (!app) return;

  const isLogin = mode === 'login';
  paint(app, `
    <div class="auth-page">
      <div class="auth-card">
        <div class="auth-brand">
          <div class="brand-logo"></div>
          <div class="brand-name">LedgerArk</div>
          <div class="brand-sub">多币种 · 分期 · 对账</div>
        </div>
        <form id="auth-form" class="auth-form">
          <div class="auth-tabs" role="tablist" aria-label="登录或注册">
            <button type="button" role="tab" id="auth-tab-login"
                    aria-selected="${isLogin ? 'true' : 'false'}" tabindex="${isLogin ? '0' : '-1'}"
                    class="auth-tab ${isLogin ? 'active' : ''}" data-mode="login">登录</button>
            <button type="button" role="tab" id="auth-tab-register"
                    aria-selected="${!isLogin ? 'true' : 'false'}" tabindex="${!isLogin ? '0' : '-1'}"
                    class="auth-tab ${!isLogin ? 'active' : ''}" data-mode="register">注册</button>
          </div>
          <div id="auth-error" class="auth-alert" role="alert" aria-live="assertive" hidden></div>
          <label class="auth-field">
            <span>用户名</span>
            <input type="text" id="auth-username" autocomplete="username" required
                   minlength="2" maxlength="64" pattern="[A-Za-z0-9_\\-]+"
                   placeholder="字母、数字、下划线、短横线">
          </label>
          <label class="auth-field">
            <span>密码</span>
            <div class="auth-input-wrap">
              <input type="password" id="auth-password" autocomplete="${isLogin ? 'current-password' : 'new-password'}" required
                     minlength="6" maxlength="128" placeholder="至少 6 位">
              ${AUTH_PW_TOGGLE}
            </div>
          </label>
          ${!isLogin ? `
          <label class="auth-field">
            <span>显示名称（可选）</span>
            <input type="text" id="auth-display-name" maxlength="64" placeholder="留空则用用户名">
          </label>` : ''}
          <button type="submit" class="auth-submit">${isLogin ? '登录' : '注册'}</button>
        </form>
        <div class="auth-hint">${isLogin ? '没有账号？点击上方「注册」' : '已有账号？点击上方「登录」'}</div>
      </div>
    </div>`);

  /* tab 切换：点击 + 左右方向键（WAI-ARIA tabs 的最小键盘路径）。
     切换后当前 tab 重新渲染并拿到焦点，Tab 继续进入用户名输入框。 */
  const tabs = [...app.querySelectorAll('.auth-tab')];
  const activateTab = (btn) => {
    if (!btn || btn.dataset.mode === mode) return;
    mode = btn.dataset.mode;
    render();
    const next = app.querySelector(`.auth-tab[data-mode="${mode}"]`);
    next?.focus();
  };
  tabs.forEach((btn, i) => {
    btn.addEventListener('click', () => activateTab(btn));
    btn.addEventListener('keydown', (e) => {
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight' && e.key !== 'Home' && e.key !== 'End') return;
      e.preventDefault();
      let idx = i;
      if (e.key === 'ArrowLeft') idx = (i - 1 + tabs.length) % tabs.length;
      if (e.key === 'ArrowRight') idx = (i + 1) % tabs.length;
      if (e.key === 'Home') idx = 0;
      if (e.key === 'End') idx = tabs.length - 1;
      activateTab(tabs[idx]);
    });
  });

  /* 密码显示 / 隐藏 */
  wirePasswordToggle(app);

  /* 表单提交 */
  const form = app.querySelector('#auth-form');
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const username = app.querySelector('#auth-username').value.trim();
    const password = app.querySelector('#auth-password').value;
    const form = e.currentTarget;
    const submitBtn = app.querySelector('.auth-submit');
    const errEl = app.querySelector('#auth-error');
    const showError = (msg) => {
      if (!errEl) return;
      errEl.textContent = msg;
      errEl.hidden = false;
    };
    errEl.hidden = true;
    errEl.textContent = '';
    form.setAttribute('aria-busy', 'true');
    submitBtn.disabled = true;
    submitBtn.setAttribute('aria-busy', 'true');
    submitBtn.textContent = '处理中…';

    try {
      let resp;
      if (mode === 'login') {
        resp = await API.login(username, password);
      } else {
        const displayName = app.querySelector('#auth-display-name')?.value.trim() || null;
        resp = await API.register(username, password, displayName);
      }
      setAuth(resp.token, resp.user);
      toast(mode === 'login' ? '登录成功' : '注册成功', 'success');
      /* 登录/注册后先选账本，再进入应用 */
      await showLedgerPicker();
    } catch (err) {
      /* 登录页的错误就近显示在表单内：toast 2.6 秒后消失，用户回看时
         已经找不到失败原因。role=alert 保证读屏立即播报。 */
      showError(err.message || '操作失败，请稍后重试');
      submitBtn.disabled = false;
      submitBtn.removeAttribute('aria-busy');
      submitBtn.textContent = mode === 'login' ? '登录' : '注册';
    } finally {
      form.removeAttribute('aria-busy');
    }
  });

  /* 自动聚焦用户名输入框 */
  app.querySelector('#auth-username')?.focus();
}

/* 登出：清除 token 并显示登录页 */
export function logout() {
  clearAuth();
  /* 附件图缓存按 URL 键控、不带身份，必须在这里清掉 ——
     否则下一个在这台机器上登录的人能看到上一个人的凭证照片。 */
  clearImageCache();
  showLogin();
}
