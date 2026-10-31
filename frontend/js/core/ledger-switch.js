/* ============================================================
 * 账本切换：可感知的切换器 + 全屏过渡层。
 * ------------------------------------------------------------
 * 2026-10-27（用户需求：「账本切换要有更丰富的样式，让用户能感知到
 * 切换过程」）。此前切换是顶栏一个原生 <select> + 一句 toast ——
 * 切换的几十到几百毫秒里（switchLedger 两次网络往返 + reload 快照重取），
 * 界面停在中途态：菜单还是旧账本的、数据混着旧值，用户只能靠 toast
 * 事后知道「切过了」。这一层把过程本身变成界面的一部分：
 *
 *   ① 切换器（本文件 renderLedgerSwitcher）：原生 select 换成「按钮 +
 *      下拉面板」的自绘组件 —— 顶栏一格里能看到当前账本的类型徽标与
 *      名称，展开后有账本卡片（类型 / 基准币 / 当前勾）。原生 select 的
 *      选项样式在各浏览器都改不动，这是唯一能做出「丰富样式」的路。
 *      键盘可达性保留：按钮可 Tab / Enter 展开，选项是 <button>，走天然
 *      焦点序即可 ↑↓ 导航。
 *   ② 过渡层（showLedgerSwitching / hideLedgerSwitching）：全屏遮罩
 *      显示「正在切换到《账本名》」+ 账本类型徽标 + 进度条 + 阶段文案，
 *      把数据替换的空窗盖住；reload 完成后淡出。**不是装饰**：它挡住的是
 *      「旧账本菜单还没拆 / 新数据还没画」这个真实存在的中间态。
 *      2026-10-31（用户需求）：切换动画至少 1 秒，让用户感知切换过程。
 *      `hideLedgerSwitching` 接受 `minDuration`（默认 1000ms），未达则延迟收起。
 *
 * ⚠️ 两个刻意决定：
 *   · 过渡层不 await 网络细节 —— show/hide 由调用方（app.js 的切换
 *     处理）夹住整段 switchLedger→reload，本文件只管画与收。
 *     最长 4s 强制收起：网络卡死时不能把用户永久挡在遮罩后。
 *   · 移动端（≤680px）不渲染自绘切换器 —— 顶栏空间不足，CSS 隐藏自绘、
 *     显示原生 select，避免两套交互抢同一格。过渡层两端都生效。
 * ============================================================ */
import { escapeHtml } from './dom.js';
import { getUser } from './auth.js';
import { LEDGERS } from './store.js';

/* 账本类型 → 徽标文案与配色（与顶栏口径一致，别两处各写一份）。 */
const KIND_META = {
  personal: { label: '个人', cls: 'lsw-badge--personal' },
  enterprise: { label: '企业', cls: 'lsw-badge--enterprise' },
  team: { label: '团队', cls: 'lsw-badge--team' },
};

const kindMeta = k => KIND_META[k] || { label: '', cls: '' };

/* ---------- ① 顶栏切换器 ---------- */

/** 把 #ledger-switcher 那格画成自绘切换器。
 *  registry.renderShell 每次重绘都会调用（与旧 select 的 innerHTML 填充
 *  同一个时机）。容器 #ledger-switch-wrap 由本函数就地创建 / 复用，
 *  原生 select 保留在 DOM 里（移动端回退 + 表单语义），桌面端 CSS 隐藏。 */
export function renderLedgerSwitcher() {
  let host = document.getElementById('ledger-switcher');
  if (!host) return;
  const ledgers = (LEDGERS || []).filter(l => !l.isArchived);
  if (!ledgers.length) { host.innerHTML = ''; return; }

  let wrap = document.getElementById('ledger-switch-wrap');
  if (!wrap) {
    wrap = document.createElement('span');
    wrap.id = 'ledger-switch-wrap';
    wrap.className = 'lsw';
    host.replaceWith(wrap);
    // 原生 select 移进 wrap 藏起来：移动端 CSS 会把它换回来（见 style.css）。
    wrap.appendChild(host);
    host.className = 'lsw-native';
    // id 保留在 select 上：app.js 在 DOMContentLoaded 时给它挂的 change 监听
    // 绑的是**这个元素对象**，移进 wrap 不丢（元素身份不变）。
    host.id = 'ledger-switcher';
  } else {
    // 🚨 复用路径必须先把 select 摘出来：下面 wrap.innerHTML = … 会把整棵
    //    子树清掉 —— 第一次实现就是漏了这一步，第二次重绘时 select 被一起
    //    销毁（getElementById 从此找不到 host、change 监听也没了），切换器
    //    永远停在第一次画的内容（实测：切到 B 账后按钮名还显示 A 账）。
    host.remove();
  }

  // 自绘部分画进一个**独立容器**，select 重新追加到 wrap 末尾 —— 两棵子树
  // 互不覆盖，重绘永远安全。
  let skin = wrap.querySelector('.lsw-skin');
  if (!skin) {
    skin = document.createElement('span');
    skin.className = 'lsw-skin';
    wrap.appendChild(skin);
  }
  wrap.appendChild(host);   // select 回到 wrap（顺序在 skin 之后）

  const currentId = getUser()?.defaultLedgerId || '';
  const cur = ledgers.find(l => l.id === currentId) || ledgers[0];
  const meta = kindMeta(cur.kind);

  skin.innerHTML =
    '<button type="button" class="lsw-btn" id="lsw-btn" '
    + 'aria-haspopup="listbox" aria-expanded="false" '
    + 'title="切换账本">'
    + (meta.label ? '<span class="lsw-badge ' + meta.cls + '">' + meta.label + '</span>' : '')
    + '<span class="lsw-name">' + escapeHtml(cur.name || '账本') + '</span>'
    + '<svg class="lsw-caret" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="M6 9l6 6 6-6"/></svg>'
    + '</button>'
    + '<div class="lsw-pop" id="lsw-pop" role="listbox" aria-label="选择账本">'
    + ledgers.map(l => {
      const m = kindMeta(l.kind);
      const active = l.id === cur.id ? ' is-active' : '';
      return '<button type="button" class="lsw-item' + active + '" role="option" data-lsw-id="' + escapeHtml(l.id) + '"'
        + ' aria-selected="' + (l.id === cur.id) + '">'
        + (m.label ? '<span class="lsw-badge ' + m.cls + '">' + m.label + '</span>' : '')
        + '<span class="lsw-item-main">'
        + '<span class="lsw-item-name">' + escapeHtml(l.name) + '</span>'
        + (l.baseCurrency ? '<span class="lsw-item-meta">' + escapeHtml(l.baseCurrency) + '</span>' : '')
        + '</span>'
        + '<svg class="lsw-check" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6"><path d="M20 6L9 17l-5-5"/></svg>'
        + '</button>';
    }).join('')
    + '</div>';

  // 同步原生 select 的选项（移动端 / 回退路径仍读它）。
  host.innerHTML = ledgers.map(l => {
    const m = kindMeta(l.kind);
    return '<option value="' + escapeHtml(l.id) + '" ' + (l.id === cur.id ? 'selected' : '') + '>'
      + (m.label ? '[' + m.label + '] ' : '') + escapeHtml(l.name) + '</option>';
  }).join('');

  const btn = skin.querySelector('#lsw-btn');
  const pop = skin.querySelector('#lsw-pop');
  if (!btn || !pop) return;

  const setOpen = open => {
    pop.classList.toggle('open', open);
    btn.setAttribute('aria-expanded', String(open));
  };
  btn.addEventListener('click', e => {
    e.stopPropagation();
    setOpen(!pop.classList.contains('open'));
  });
  // 点外部收起：document 级监听（与通知面板同一姿势）。
  document.addEventListener('click', e => {
    if (!wrap.contains(e.target)) setOpen(false);
  });
  skin.querySelectorAll('.lsw-item').forEach(item => {
    item.addEventListener('click', () => {
      setOpen(false);
      if (item.dataset.lswId === cur.id) return;   // 点当前账本 = 不切
      // 与原生 select 同一出口：改 value 再派 change，app.js 的监听原样接住。
      host.value = item.dataset.lswId;
      host.dispatchEvent(new Event('change', { bubbles: true }));
    });
  });
}

/* ---------- ② 全屏切换过渡层 ---------- */

let forceHideTimer = null;
/** 过渡层展示的开始时间戳（`showLedgerSwitching` 时记录）。
 *  `hideLedgerSwitching` 用它与 `minDuration` 对比：未达最小时长就延迟收起，
 *  保证用户能感知切换过程。 */
let switchStartTime = 0;

/** 强制超时：网络卡死时不能把用户永久挡在遮罩后。
 *  4s 给 1s 最少展示 + 余量。 */
const FORCE_HIDE_MS = 4000;

/** 默认最少展示时长。用户需求（2026-10-31）：切换动画至少 1 秒，
 *  让用户能感知切换过程，不会一闪而过。 */
const DEFAULT_MIN_DURATION = 1000;

/** 切换阶段文案（配合进度条，让 1 秒等待有层次感而非卡顿）。 */
const PHASES = [
  { at: 0,    text: '正在保存切换',   pct: 20 },
  { at: 200,  text: '正在加载数据',   pct: 60 },
  { at: 500,  text: '正在渲染界面',   pct: 90 },
  { at: 800,  text: '即将完成',       pct: 100 },
];

/** 展示「正在切换账本」过渡层。
 *  @param name 目标账本名（用于文案）
 *  @param kind 目标账本类型（用于徽标）
 *  幂等：已在展示就只更新文案。最长 FORCE_HIDE_MS 自动收起（见文件头注释）。 */
export function showLedgerSwitching(name, kind) {
  let el = document.getElementById('ledger-switching');
  if (!el) {
    el = document.createElement('div');
    el.id = 'ledger-switching';
    el.className = 'lsw-overlay';
    el.setAttribute('aria-live', 'polite');
    document.body.appendChild(el);
  }
  const meta = kindMeta(kind);
  el.innerHTML =
    '<div class="lsw-card">'
    + '<div class="lsw-orbit" aria-hidden="true"><span></span><span></span><span></span></div>'
    + '<div class="lsw-title">正在切换账本</div>'
    + '<div class="lsw-target">'
    + (meta.label ? '<span class="lsw-badge ' + meta.cls + '">' + meta.label + '</span>' : '')
    + '<span class="lsw-target-name">' + escapeHtml(name || '') + '</span>'
    + '</div>'
    + '<div class="lsw-progress" aria-hidden="true">'
    + '<div class="lsw-progress-bar" id="lsw-progress-bar"></div>'
    + '</div>'
    + '<div class="lsw-phase" id="lsw-phase">正在保存切换</div>'
    + '</div>';
  // 双 rAF：先让元素带着初始（透明）样式进文档，下一帧再加类 ——
  // transition 才会跑；直接同时加类会被浏览器合并成一帧，动画被吞。
  requestAnimationFrame(() => requestAnimationFrame(() => {
    el.classList.add('show');
  }));

  // 记录开始时间，供 hideLedgerSwitching 的 minDuration 判断使用。
  switchStartTime = Date.now();

  // 启动阶段文案 + 进度条推进，让 3 秒等待有节奏感。
  startPhaseAnimation();

  if (forceHideTimer) clearTimeout(forceHideTimer);
  forceHideTimer = setTimeout(() => hideLedgerSwitching(), FORCE_HIDE_MS);
}

/** 按 PHASES 时间表推进进度条与阶段文案。 */
function startPhaseAnimation() {
  for (const p of PHASES) {
    setTimeout(() => {
      const b = document.getElementById('lsw-progress-bar');
      const ph = document.getElementById('lsw-phase');
      if (b) b.style.width = p.pct + '%';
      if (ph) ph.textContent = p.text;
    }, p.at);
  }
}

/**
 * 收起过渡层（淡出后移除 DOM）。幂等。
 *
 * @param minDuration 最少展示时长（毫秒）。若从 `showLedgerSwitching` 到现在
 *   不足此时长，则延迟到满才收起 —— 保证用户能感知切换过程。
 *   默认 3000ms（用户需求：3 秒切换动画）。传 0 则立即收起。
 */
export function hideLedgerSwitching(minDuration = DEFAULT_MIN_DURATION) {
  if (forceHideTimer) { clearTimeout(forceHideTimer); forceHideTimer = null; }

  const elapsed = switchStartTime ? Date.now() - switchStartTime : FORCE_HIDE_MS;
  const remaining = minDuration - elapsed;
  if (remaining > 0) {
    // 还没达到最少展示时长，延迟收起。保留过渡层当前状态（进度条继续推进）。
    setTimeout(() => _actuallyHide(), remaining);
    return;
  }
  _actuallyHide();
}

function _actuallyHide() {
  const el = document.getElementById('ledger-switching');
  if (!el) return;
  el.classList.remove('show');
  // 淡出动画走完再摘 DOM（320ms 与 CSS 的 transition 同口径）。快速连续
  // 切换时新层是新元素，不受本定时器影响。
  setTimeout(() => { el.remove(); }, 320);
}