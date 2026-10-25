/* ============================================================
 * 视图：AI 助手「全屏聊天页」（#/ai_chat，不进侧栏）。
 * ------------------------------------------------------------
 * 为什么要有这一页：悬浮弹窗只有 400×600，把「历史会话列表」塞进去会把消息区挤没，
 * 长对话在手机上也很难读。这一页把历史会话与消息摆成左右两栏，但**不复制一份
 * 聊天实现** —— 消息渲染、SSE 流式、发送 / 停止、会话读写全部复用
 * core/ai-assistant.js 抽出的**模块级单例控制器**。本文件只负责三件事：
 *   ① 页面骨架（左栏会话列表 / 右栏消息与输入 / 移动端抽屉）；
 *   ② 把控制器状态映射成这个挂载点的 DOM；
 *   ③ 与弹窗互跳（放大进全屏、收起回弹窗）。
 *
 * 关于「回弹窗模式」的**两个入口**（按断点分工，每个断点只显示一个）：
 *   · #ai-chat-back（.ai-chat-back）—— **移动端返回按钮**，≤680px 显示、桌面隐藏；
 *   · #ai-chat-mini（.ai-chat-mini）—— 桌面「收起为悬浮弹窗」，桌面显示、≤680px 隐藏。
 *   两者调用同一个 backToPanel()。为什么不在两端各留一个都可见的重复入口：
 *   同一屏上两个长得不一样、做同一件事的按钮，只会让人犹豫点哪个。
 *   ⚠️ 显隐由 W3 的 CSS 决定（本文件不写内联 display）—— 若断点规则有变，
 *   改的是 style.css 的 .ai-chat-back / .ai-chat-mini 两条，不要在这里加内联样式。
 *
 * ------------------------------------------------------------
 * 接缝契约（与 core/ai-assistant.js 的共享控制器，2026-10-21 由 w1-core-chat 确认）
 * ------------------------------------------------------------
 *   getChatController() -> controller          // 模块级单例（弹窗与全屏页共用同一份状态）
 *   controller.attach(host) -> detach
 *       host = { messagesEl, inputEl, sendBtnEl, onState, onSessions, onTitle }
 *       · messagesEl 必给；inputEl / sendBtnEl 给了就由控制器自动绑 Enter 发送、
 *         自适应高度、发送/停止按钮切换 —— 本文件**不再写一遍**输入区行为。
 *       · 支持重复 attach（多挂载点同时渲染同一份状态）；detach 幂等。
 *   controller.getState() -> { conversationId, title, sending, stage, think, messages, error }
 *       · error: null | { kind: 'restore' | 'send', message } —— 恢复失败 / 发送失败
 *         从这里出，绝不静默（见下方错误条）。
 *   controller.subscribe(cb) -> unsub         // 任何状态变化都回调
 *   controller.listSessions() -> Promise<[{ id, title, createdAt, updatedAt, messageCount }]>
 *   controller.openSession(id) / newSession() / deleteSession(id) / clearSessions()
 *   controller.refreshSessions() -> Promise
 *   controller.send(text) / stop() / retry()
 *   controller.openPanel() / closePanel() / isPanelOpen()
 *
 * ⚠️ 本文件**只碰**上面这些方法，且全部收在下面「适配层」一节里。控制器签名若改，
 *    只改那一节；页面其余部分不该跟着动。**不要**在这里另写一套消息渲染 ——
 *    两份实现必然漂移（弹窗显示得出、全屏页显示不出，或反过来）。
 *
 * ⚠️ 为什么 id 与弹窗不同（#ai-chat-messages vs #ai-messages）：
 *    控制器是单例、两个挂载点，弹窗与全屏页会**同时存在于 DOM 里**。沿用同一套 id
 *    就是重复 id（非法 HTML），而且 $('#ai-input') 会抓到弹窗那一个，
 *    表现为「在全屏页打字，字进了弹窗」。所以 id 全部另起；class 沿用弹窗的
 *    （.ai-messages / .ai-input-area / .ai-input / .ai-send-btn），样式直接复用。
 *
 * ⚠️ 视图注册：VIEWS 里 hidden: true + module: 'ai_assistant'（见 catalog.js），
 *    渲染器在 registry.js 的 VIEW_RENDERERS.ai_chat —— 那里还带 guard/fallback
 *    （模块关停时后端不注册 /api/ai-assistant，硬进会渲染成 404 报错，必须先退回总览）。
 * ============================================================ */
import { escapeHtml } from '../core/dom.js';
import { navTo } from '../core/router.js';
import { toast } from '../core/notify.js';
import * as aiCore from '../core/ai-assistant.js';

/* ---------- 视图私有状态（模块级：registry 用同一个函数反复渲染本视图） ---------- */
let hostEl = null;        // 当前挂载的页面根节点（.ai-chat-full）
let detach = null;        // controller.attach() 返回的解绑函数
let offSub = null;        // controller.subscribe() 返回的退订函数
let lastSessions = [];    // 最近一次会话列表（删除确认要拿标题）
let paintedSessions = false;  // 是否已画过列表：onSessions 没回调时用它兜底
let lastConvId = '';      // 上一次的会话 id：用来发现「首次发送后才落库的新会话」

/* 返回弹窗模式时回到哪个视图：由弹窗头部的放大按钮写入（只有它知道用户当时在哪一页）。
   读不到就回总览 —— 这是「不知道从哪来」时的安全落点，别用 history.back()
   （直链 / 刷新进入 #/ai_chat 时会把用户退出应用）。 */
const RETURN_KEY = 'ai_chat_return_view';
const returnView = () => {
    try {
        const v = sessionStorage.getItem(RETURN_KEY);
        return v && v !== 'ai_chat' ? v : 'dashboard';
    } catch { return 'dashboard'; }
};

/* ------------------------------------------------------------
 * 适配层：**唯一**接触 core/ai-assistant.js 的地方。
 * ------------------------------------------------------------ */
const controller = () => {
    const fn = aiCore.getChatController;
    return typeof fn === 'function' ? fn() : null;
};

/** 需要时刷新左栏：优先 refreshSessions（结果会走 onSessions 回调），
 *  它不存在就退回 listSessions 自己画 —— 保证「列表有没有回调」都不会停在旧数据上。 */
async function reloadSessions(c) {
    if (!c) return;
    if (typeof c.refreshSessions === 'function') {
        try { await c.refreshSessions(); } catch { /* 取数失败不该炸页面，列表保持原样 */ }
    }
    // refreshSessions 走的是 onSessions 回调；若它没回（或没有这个方法），自己补一次
    if (!paintedSessions && typeof c.listSessions === 'function') {
        try { paintSessions(hostEl, await c.listSessions()); } catch { /* 同上 */ }
    }
}

/* ---------- 图标（内联 SVG：项目没有图标字体，弹窗同款风格） ---------- */
const ICON = {
    menu: '<path d="M3 6h18M3 12h18M3 18h18"/>',
    back: '<path d="M19 12H5M12 19l-7-7 7-7"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    close: '<path d="M15 18l-6-6 6-6"/>',
    /* 「收起为悬浮弹窗」：四角向内的收缩箭头，与弹窗头部「放大」按钮互为反义 */
    shrink: '<path d="M9 3v6H3M15 21v-6h6"/>',
    gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    send: '<path d="M22 2L11 13M22 2l-7 20-4-9-9-4z"/>',
    mic: '<path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2M12 19v4M8 23h8"/>',
};
const icon = (body, size = 16) =>
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="' + size + '" height="' + size + '">' + body + '</svg>';

/* ---------- 页面骨架 ---------- */
function pageHtml() {
    return ''
    + '<div class="ai-chat-full" id="ai-chat-root">'
    +   '<aside class="ai-chat-side" id="ai-chat-side">'
    +     '<div class="ai-chat-side-head">'
    +       '<button type="button" class="btn primary ai-chat-new" id="ai-chat-new">' + icon(ICON.plus) + '<span>新对话</span></button>'
    +       '<button type="button" class="ai-icon-btn ai-chat-side-close" id="ai-chat-side-close" title="收起会话列表">' + icon(ICON.close) + '</button>'
    +     '</div>'
    +     '<div class="ai-chat-conv-list" id="ai-chat-conv-list">'
    +       '<div class="ai-chat-conv-empty muted small">正在加载会话…</div>'
    +     '</div>'
    +     '<div class="ai-chat-side-foot">'
    +       '<button type="button" class="btn ai-chat-clear" id="ai-chat-clear" title="删除全部历史会话">清空全部会话</button>'
    +     '</div>'
    +   '</aside>'
    +   '<div class="ai-chat-backdrop" id="ai-chat-backdrop"></div>'
    +   '<main class="ai-chat-main">'
    +     '<header class="ai-chat-main-head">'
    +       '<button type="button" class="ai-icon-btn ai-chat-menu" id="ai-chat-menu" title="会话列表">' + icon(ICON.menu, 18) + '</button>'
    +       '<button type="button" class="ai-icon-btn ai-chat-back" id="ai-chat-back" title="返回弹窗模式">' + icon(ICON.back, 18) + '</button>'
    +       '<div class="ai-chat-title" id="ai-chat-title">新对话</div>'
    +       '<div class="ai-chat-head-actions">'
    +         '<button type="button" class="ai-icon-btn" id="ai-chat-new-top" title="新对话">' + icon(ICON.plus, 18) + '</button>'
    +         '<button type="button" class="ai-icon-btn" id="ai-chat-settings" title="AI 设置">' + icon(ICON.gear, 18) + '</button>'
    +         '<button type="button" class="ai-icon-btn ai-chat-mini" id="ai-chat-mini" title="收起为悬浮弹窗">' + icon(ICON.shrink, 18) + '</button>'
    +       '</div>'
    +     '</header>'
    /* 错误条：state.error（恢复历史失败 / 发送失败）在这里显形。
       只有 toast 的话，恢复失败时页面看起来就是「一个空会话」，用户不知道发生了什么。 */
    +     '<div class="ai-chat-error" id="ai-chat-error" style="display:none"></div>'
    /* 消息区与输入区**复用弹窗的 class**：消息由控制器渲染，样式直接吃现成的规则。
       id 必须另起（见抬头说明）。 */
    +     '<div class="ai-messages" id="ai-chat-messages"></div>'
    +     '<div class="ai-input-area">'
    +       '<textarea class="ai-input" id="ai-chat-input" placeholder="输入消息，Enter 发送，Shift+Enter 换行…" rows="1"></textarea>'
    +       '<button class="ai-mic-btn" id="ai-chat-mic" title="语音输入">' + icon(ICON.mic, 18) + '</button>'
    +       '<button class="ai-send-btn" id="ai-chat-send" title="发送">' + icon(ICON.send, 18) + '</button>'
    +     '</div>'
    +   '</main>'
    + '</div>';
}

/* ---------- 会话列表（本视图自己的 UI，不由控制器渲染） ---------- */

/* 日期分组：把会话按「今天 / 昨天 / 更早」分堆。
   后端返回的列表**已按 updatedAt 倒序**，所以同一个桶必然是连续的一段 ——
   顺序扫一遍、桶一变就插一个标签即可，不必先归并再排序。
   算日期用「本地日期串」比对：updatedAt 是本地 isoformat，直接切前 10 位最稳
   （用 Date 解析再比时间戳会掉进时区坑）。 */
const _pad2 = (n) => String(n).padStart(2, '0');
const _dayStr = (d) => d.getFullYear() + '-' + _pad2(d.getMonth() + 1) + '-' + _pad2(d.getDate());
const dayBucket = (s) => {
    const day = String((s && (s.updatedAt || s.createdAt)) || '').slice(0, 10);
    if (!day) return '更早';
    const now = new Date();
    if (day === _dayStr(now)) return '今天';
    if (day === _dayStr(new Date(now.getTime() - 86400000))) return '昨天';
    return '更早';
};

/* 元信息：桶已经把日期说出了口（今天 / 昨天 / 更早），这两桶的行只留「几点」；
   更早的行仍带 MM-DD，否则「更早」堆里几月几号全得靠猜。
   后端给的是 isoformat（如 2026-10-21T10:05:00）—— 不引 format.js，
   以免为了一个短字符串多一条依赖。 */
const convMeta = (s, bucket) => {
    const n = s && s.messageCount ? s.messageCount : 0;
    const t = s && s.updatedAt ? String(s.updatedAt).replace('T', ' ').slice(5, 16) : '';
    if (!t) return n + ' 条';
    const recent = bucket === '今天' || bucket === '昨天';
    return n + ' 条 · ' + (recent && t.length > 6 ? t.slice(6) : t);
};

function paintSessions(root, list) {
    paintedSessions = true;
    lastSessions = Array.isArray(list) ? list : [];
    if (!root || !root.isConnected) return;
    const box = root.querySelector('#ai-chat-conv-list');
    if (!box) return;
    if (!lastSessions.length) {
        box.innerHTML = '<div class="ai-chat-conv-empty muted small">还没有历史会话，开始对话后会自动出现</div>';
        return;
    }
    const cur = (controller()?.getState?.() || {}).conversationId || '';
    /* 按日期分堆：桶一变就插一个分组标签。
       ⚠️ 标签**不挂** data-conv-id、也不用 .ai-chat-conv 类 —— 那两样是「一条会话」的
          判据（e2e 按它们数条数、找每行的删除入口），挂上去会让条数虚增。 */
    let html = '';
    let lastBucket = '';
    lastSessions.forEach((s) => {
        const bucket = dayBucket(s);
        if (bucket !== lastBucket) {
            html += '<div class="ai-chat-conv-group">' + bucket + '</div>';
            lastBucket = bucket;
        }
        const active = s.id && s.id === cur ? ' is-active' : '';
        html += ''
        + '<div class="ai-chat-conv' + active + '" data-conv-id="' + escapeHtml(s.id) + '">'
        +   '<button type="button" class="ai-chat-conv-open" data-conv-open="' + escapeHtml(s.id) + '">'
        +     '<span class="ai-chat-conv-title">' + escapeHtml(s.title || '新对话') + '</span>'
        +     '<span class="ai-chat-conv-meta">' + escapeHtml(convMeta(s, bucket)) + '</span>'
        +   '</button>'
        +   '<button type="button" class="ai-chat-conv-del" data-conv-del="' + escapeHtml(s.id) + '" title="删除会话">✕</button>'
        + '</div>';
    });
    box.innerHTML = html;
}

/* ---------- 状态 → DOM ---------- */
function applyState(root, st) {
    /* 视图已被 registry 换成别的页面（#view.innerHTML 被重写）：立刻自我拆卸。
       不拆的话，弹窗那边每次状态变化都会回调到这里，去写一棵已经离线的 DOM 树。 */
    if (!root || !root.isConnected) { teardownAiChat(); return; }

    const title = root.querySelector('#ai-chat-title');
    if (title) title.textContent = (st && st.title) || '新对话';

    const cur = (st && st.conversationId) || '';
    root.querySelectorAll('#ai-chat-conv-list .ai-chat-conv').forEach((el) => {
        el.classList.toggle('is-active', !!cur && el.getAttribute('data-conv-id') === cur);
    });

    /* 新会话的 id 是**首次发送后**由后端经 SSE 下发的（newSession 只清空内存状态）。
       id 一变就刷新左栏，否则刚建的会话要等下次进页面才出现在列表里。 */
    if (cur !== lastConvId) {
        lastConvId = cur;
        if (cur) reloadSessions(controller());
    }

    paintError(root, st && st.error);
}

function paintError(root, err) {
    const box = root.querySelector('#ai-chat-error');
    if (!box) return;
    if (!err) { box.style.display = 'none'; box.innerHTML = ''; return; }
    box.style.display = '';
    box.innerHTML = '<span class="ai-chat-error-text">⚠️ ' + escapeHtml(err.message || '出错了') + '</span>';
    /* 只有「恢复历史失败」给重试：重发最后一条消息由输入区旁边的发送按钮承担，
       这里再放一个重试会让人分不清它重试的是哪一件事。 */
    if (err.kind === 'restore' && typeof controller()?.retry === 'function') {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'btn';
        btn.textContent = '重试';
        btn.addEventListener('click', () => {
            const c = controller();
            try { c.retry(); } catch { /* 控制器内部已兜底 */ }
        });
        box.appendChild(btn);
    }
}

/* ---------- 抽屉（≤680px 由 W3 的 CSS 变成 off-canvas；桌面端这些类名是 no-op） ---------- */
function setDrawer(root, open) {
    if (!root) return;
    root.classList.toggle('side-open', !!open);
    const bd = root.querySelector('#ai-chat-backdrop');
    if (bd) bd.classList.toggle('show', !!open);
}

/* ---------- 交互 ---------- */
function newConv(root) {
    const c = controller();
    if (!c) return;
    c.newSession();          // id 为 null，真正落库在首次发送时（SSE 下发 id）
    lastConvId = '';
    applyState(root, c.getState ? c.getState() : {});
    setDrawer(root, false);  // 移动端选完就收起，直接把焦点还给消息区
}

async function openConv(root, id) {
    const c = controller();
    if (!c || !id) return;
    setDrawer(root, false);
    try {
        await c.openSession(id);
    } catch (err) {
        toast('打开会话失败：' + (err.message || err), 'error');
    }
    await reloadSessions(c);
}

async function deleteConv(root, id) {
    const c = controller();
    if (!c || !id) return;
    const s = lastSessions.find((x) => x.id === id);
    if (!confirm('删除会话「' + ((s && s.title) || '新对话') + '」？删除后无法恢复。')) return;
    try {
        await c.deleteSession(id);
        toast('已删除', 'success');
    } catch (err) {
        toast('删除失败：' + (err.message || err), 'error');
    }
    paintedSessions = false;
    await reloadSessions(c);
}

async function clearConvs() {
    const c = controller();
    if (!c) return;
    if (!confirm('清空全部历史会话？删除后无法恢复。')) return;
    try {
        await c.clearSessions();
        toast('已清空会话', 'success');
    } catch (err) {
        toast('清空失败：' + (err.message || err), 'error');
    }
    paintedSessions = false;
    await reloadSessions(c);
}

/** 回到弹窗模式：把全局悬浮面板打开，再回到「进全屏页之前的视图」。
 *  面板是 fixed 覆盖层，不占 #view，所以先开面板再导航，顺序都不影响观感。 */
async function backToPanel() {
    const c = controller();
    try {
        if (c && typeof c.openPanel === 'function') c.openPanel();
        else if (typeof aiCore.openAiPanel === 'function') aiCore.openAiPanel();
        else if (typeof aiCore.openAiChat === 'function') aiCore.openAiChat();
    } catch { /* 面板打不开也别挡导航：至少不能让用户卡在全屏页 */ }
    await navTo(returnView());
}

function bindChrome(root) {
    const on = (sel, ev, fn) => {
        const el = root.querySelector(sel);
        if (el) el.addEventListener(ev, fn);
    };

    on('#ai-chat-menu', 'click', () => setDrawer(root, true));
    on('#ai-chat-side-close', 'click', () => setDrawer(root, false));
    on('#ai-chat-backdrop', 'click', () => setDrawer(root, false));
    on('#ai-chat-new', 'click', () => newConv(root));
    on('#ai-chat-new-top', 'click', () => newConv(root));
    on('#ai-chat-clear', 'click', () => clearConvs());
    on('#ai-chat-back', 'click', () => backToPanel());
    on('#ai-chat-mini', 'click', () => backToPanel());
    on('#ai-chat-settings', 'click', () => {
        /* 与弹窗头部的齿轮同一个去处。⚠️ 必须 navTo（改内存状态 + 写规范 hash + 重绘）：
           直接改 location.hash 不会派发 hashchange（pushState 静默），页面不会切。
           AI 助手设置已移到模块管理的齿轮弹窗（2026-10-25）。 */
        navTo('settings', { tab: 'modules' });
    });

    /* 会话列表用**事件委托**：列表会被 paintSessions 反复重建，
       逐项挂监听会在每次重画后丢掉（与 registry.js 的 renderShell 同一类坑）。 */
    const list = root.querySelector('#ai-chat-conv-list');
    if (list) {
        list.addEventListener('click', (e) => {
            const del = e.target.closest('[data-conv-del]');
            if (del) { e.stopPropagation(); deleteConv(root, del.getAttribute('data-conv-del')); return; }
            const op = e.target.closest('[data-conv-open]');
            if (op) openConv(root, op.getAttribute('data-conv-open'));
        });
    }

    /* Esc 收起抽屉：keydown 会从输入框冒泡到这里，不必在 document 上挂全局监听
       （全局监听还要在拆卸时摘掉，多一处泄漏点）。 */
    root.addEventListener('keydown', (e) => { if (e.key === 'Escape') setDrawer(root, false); });
}

/* ---------- 控制器缺席时的降级（W1 尚未落地时页面不能白屏 / 不能抛异常） ---------- */
function showControllerMissing(root) {
    const box = root.querySelector('#ai-chat-messages');
    if (box) box.innerHTML = '<div class="empty" style="border:0;background:transparent">聊天控制器尚未就绪，暂时无法在这里继续对话。</div>';
    const list = root.querySelector('#ai-chat-conv-list');
    if (list) list.innerHTML = '<div class="ai-chat-conv-empty muted small">暂时读不到会话列表</div>';
    ['#ai-chat-input', '#ai-chat-send', '#ai-chat-new', '#ai-chat-new-top', '#ai-chat-clear'].forEach((sel) => {
        const el = root.querySelector(sel);
        if (el) el.disabled = true;
    });
}

/* ---------- 入口 / 出口 ---------- */
export function renderAiChat(view) {
    teardownAiChat();               // 重复进入本视图时先解绑上一次（detach 幂等）
    view.innerHTML = pageHtml();
    const root = view.querySelector('#ai-chat-root');
    if (!root) return;
    hostEl = root;
    paintedSessions = false;
    lastConvId = '';
    bindChrome(root);

    const c = controller();
    if (!c) { showControllerMissing(root); return; }

    try {
        detach = c.attach({
            messagesEl: root.querySelector('#ai-chat-messages'),
            inputEl: root.querySelector('#ai-chat-input'),
            sendBtnEl: root.querySelector('#ai-chat-send'),
            micBtnEl: root.querySelector('#ai-chat-mic'),
            /* 只收会话列表与标题：其余状态统一走 subscribe（一条通道，
               免得 onState 与 subscribe 同时回调把同一帧画两遍）。 */
            onSessions: (list) => paintSessions(root, list),
            onTitle: (t) => {
                const el = root.querySelector('#ai-chat-title');
                if (el) el.textContent = t || '新对话';
            },
        });
    } catch (err) {
        /* attach 失败（契约漂移 / 控制器内部异常）：降级，不要让 registry 显示
           「加载失败」——那会让用户以为整页坏了，其实只是接缝对不上。 */
        showControllerMissing(root);
        return;
    }

    /* 全屏页与弹窗是**同一份状态的两个挂载点**，同时可见就会重复渲染同一段对话。
       刷新恢复时控制器只把历史载入内存、不自动弹面板（2026-10-24 起：只有点图标
       才显示弹窗）—— 但用户从弹窗「放大」进全屏页时弹窗可能还开着，这里主动收起，
       保证一屏只有一个聊天界面。 */
    if (typeof c.isPanelOpen === 'function' && c.isPanelOpen() && typeof c.closePanel === 'function') {
        try { c.closePanel(); } catch { /* 关不掉也不该挡住渲染 */ }
    }
    if (typeof c.subscribe === 'function') {
        offSub = c.subscribe((st) => applyState(root, st));
    }
    /* 首帧：attach 之前可能已经有状态（弹窗正开着 / 刷新刚恢复），先按现状画一次 */
    if (typeof c.getState === 'function') applyState(root, c.getState());
    /* 左栏列表由控制器取数（它是会话的唯一来源，全屏页不自己打接口） */
    reloadSessions(c);
}

/** 拆卸：由 registry.js 在切走本视图时调用（也可能是 applyState 发现 DOM 已离线时自调）。
 *  **幂等**：重复调用是安全的（两个触发点会重叠）。 */
export function teardownAiChat() {
    if (typeof offSub === 'function') {
        try { offSub(); } catch { /* 退订失败不该阻断拆卸 */ }
    }
    offSub = null;
    if (typeof detach === 'function') {
        try { detach(); } catch { /* 同上 */ }
    }
    detach = null;
    hostEl = null;
    lastSessions = [];
    paintedSessions = false;
    lastConvId = '';
}
