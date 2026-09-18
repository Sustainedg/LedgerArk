// AI生成
/* ============================================================
 * LedgerArk · 登录 / 注册页 / 首次初始化向导
 * ------------------------------------------------------------
 * 未认证时替换整个 #app 内容，提供登录/注册表单。
 * 首次部署（无用户）时显示初始化向导：创建管理员 → 数据库配置 → 进入应用。
 * 认证成功后刷新页面，让 app.js 重新走正常启动流程。
 * ============================================================ */
'use strict';

import { API } from './api.js';
import { setAuth, clearAuth, getToken } from './auth.js';
import { toast } from './notify.js';

let mode = 'login'; /* 'login' | 'register' */

export function showLogin() {
  mode = 'login';
  render();
}

/* ============================================================
 * 首次初始化向导
 * ============================================================ */
let setupStep = 0; /* 0=创建管理员, 1=数据库配置, 2=完成 */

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
    renderSetupDone(app);
  }
}

function renderSetupAdmin(app) {
  app.innerHTML = `
    <div class="auth-page">
      <div class="auth-card auth-card-wide">
        <div class="auth-brand">
          <div class="brand-logo">记</div>
          <div class="brand-name">LedgerArk · 初始化</div>
          <div class="brand-sub">第 1 步 / 共 3 步 · 创建管理员账户</div>
        </div>
        <div class="setup-progress">
          <div class="setup-step active">1. 管理员</div>
          <div class="setup-step">2. 数据库</div>
          <div class="setup-step">3. 完成</div>
        </div>
        <form id="setup-form" class="auth-form">
          <p class="setup-desc">首次部署，请创建管理员账户。管理员可管理用户、配置系统。</p>
          <label class="auth-field">
            <span>用户名</span>
            <input type="text" id="setup-username" autocomplete="username" required
                   minlength="2" maxlength="64" pattern="[A-Za-z0-9_-]+"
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
    </div>`;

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

  app.innerHTML = `
    <div class="auth-page">
      <div class="auth-card auth-card-wide">
        <div class="auth-brand">
          <div class="brand-logo">记</div>
          <div class="brand-name">LedgerArk · 初始化</div>
          <div class="brand-sub">第 2 步 / 共 3 步 · 数据库配置</div>
        </div>
        <div class="setup-progress">
          <div class="setup-step done">1. 管理员 ✓</div>
          <div class="setup-step active">2. 数据库</div>
          <div class="setup-step">3. 完成</div>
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
    </div>`;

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
    const submitBtn = app.querySelector('.auth-submit');
    submitBtn.disabled = true;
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

function renderSetupDone(app) {
  app.innerHTML = `
    <div class="auth-page">
      <div class="auth-card auth-card-wide">
        <div class="auth-brand">
          <div class="brand-logo">记</div>
          <div class="brand-name">LedgerArk · 初始化</div>
          <div class="brand-sub">第 3 步 / 共 3 步 · 完成</div>
        </div>
        <div class="setup-progress">
          <div class="setup-step done">1. 管理员 ✓</div>
          <div class="setup-step done">2. 数据库 ✓</div>
          <div class="setup-step active">3. 完成</div>
        </div>
        <div class="setup-done">
          <div class="setup-done-icon">✓</div>
          <h2>初始化完成！</h2>
          <p>管理员账户已创建，数据库已配置。</p>
          <p class="muted">如需切换数据库，可稍后在「设置 → 存储与数据」中修改。</p>
          <button type="button" class="auth-submit" id="setup-enter-btn">进入 LedgerArk</button>
        </div>
      </div>
    </div>`;

  app.querySelector('#setup-enter-btn').addEventListener('click', () => {
    location.reload();
  });
}

function render() {
  const app = document.getElementById('app');
  if (!app) return;

  const isLogin = mode === 'login';
  app.innerHTML = `
    <div class="auth-page">
      <div class="auth-card">
        <div class="auth-brand">
          <div class="brand-logo">记</div>
          <div class="brand-name">LedgerArk</div>
          <div class="brand-sub">多币种 · 分期 · 对账</div>
        </div>
        <form id="auth-form" class="auth-form">
          <div class="auth-tabs">
            <button type="button" class="auth-tab ${isLogin ? 'active' : ''}" data-mode="login">登录</button>
            <button type="button" class="auth-tab ${!isLogin ? 'active' : ''}" data-mode="register">注册</button>
          </div>
          <label class="auth-field">
            <span>用户名</span>
            <input type="text" id="auth-username" autocomplete="username" required
                   minlength="2" maxlength="64" pattern="[A-Za-z0-9_-]+"
                   placeholder="字母、数字、下划线、短横线">
          </label>
          <label class="auth-field">
            <span>密码</span>
            <input type="password" id="auth-password" autocomplete="${isLogin ? 'current-password' : 'new-password'}" required
                   minlength="6" maxlength="128" placeholder="至少 6 位">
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
    </div>`;

  /* tab 切换 */
  app.querySelectorAll('.auth-tab').forEach(btn => {
    btn.addEventListener('click', () => {
      mode = btn.dataset.mode;
      render();
    });
  });

  /* 表单提交 */
  const form = app.querySelector('#auth-form');
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const username = app.querySelector('#auth-username').value.trim();
    const password = app.querySelector('#auth-password').value;
    const submitBtn = app.querySelector('.auth-submit');
    submitBtn.disabled = true;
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
      /* 刷新页面，重新走 app.js 启动流程 */
      location.reload();
    } catch (err) {
      toast(err.message || '操作失败', 'error');
      submitBtn.disabled = false;
      submitBtn.textContent = isLogin ? '登录' : '注册';
    }
  });

  /* 自动聚焦用户名输入框 */
  app.querySelector('#auth-username')?.focus();
}

/* 登出：清除 token 并显示登录页 */
export function logout() {
  clearAuth();
  showLogin();
}
