/* ============================================================
 * AI 助手：**共享聊天控制器** + 可拖动悬浮图标 + 聊天面板。
 * ------------------------------------------------------------
 * 悬浮按钮固定在右下角（位置可拖动，存 localStorage）。
 * 点击展开聊天面板：消息列表 + 输入框 + 流式渲染。
 * 未配置 LLM 时提示去设置页配置。
 * 模块关停时不渲染（由 initAiAssistant 判 moduleEnabled）。
 * 2026-10-27 起：当前账本**没配好 AI 框架**时也不渲染（判据 DB.settings.aiConfigured，
 * 与后端 POST /chat 的守卫同源）—— 形象是「配好了才出现」的入口，不是常驻装饰。
 *
 * ════════════════════════════════════════════════════════════
 * 2026-10-21 重构（用户报告：「刷新时正在进行的对话历史就没了」）
 * ════════════════════════════════════════════════════════════
 * 真因有两层，缺哪一层都修不掉：
 *
 *   ① 前端：会话状态（messages / conversationId）只活在内存里，
 *      **没有记住「当前会话 id」**。刷新后模块重新初始化，conversationId=null，
 *      面板连开都不开，用户点悬浮球看到的是一张空欢迎页 —— 数据其实还在后端。
 *   ② 后端：落库全押在请求末尾且从未提交，客户端中途刷新会把这条 SSE 丢掉，
 *      那一轮的写全部回滚（见 services/orchestrator.py 的模块文档）。
 *
 * 本文件因此做两件事：
 *
 *   · **记住当前会话**（localStorage，按账本区分）。刷新后恢复会话到内存
 *     （**不自动弹面板** —— 2026-10-24 用户要求：只有点图标才显示弹窗）；
 *     恢复失败**绝不静默** —— 置 state.error + toast，点开面板后可见错误条 + [重试]。
 *   · **抽出共享控制器**：消息渲染 / SSE 流 / 发消息 / 重试 / 会话切换收成一个
 *     模块级单例，弹窗与全屏页（views/ai-chat.js）**共用同一份状态与同一份渲染**。
 *     全屏页只需把 #ai-chat-messages / #ai-chat-input / #ai-chat-send 交给
 *     attach()，不必再写一遍消息渲染（双实现必然漂移）。
 *
 * ════════════════════════════════════════════════════════════
 * 对外契约（w2-fullpage / verifier 按这份断言；改动此处必须同步通知）
 * ════════════════════════════════════════════════════════════
 * 模块路径：frontend/js/core/ai-assistant.js
 *
 * 命名导出：
 *   getChatController()            -> 模块级单例 controller
 *   mountAiChat(host)              -> controller.attach(host)，返回 detach()
 *   getAiChatState()               -> controller.getState()
 *   newAiChatConversation()        -> controller.newSession()
 *   loadAiConversation(id)         -> controller.openSession(id)
 *   openAiChat() / openAiPanel()   -> 打开弹窗
 *   initAiAssistant() / destroyAiAssistant()   （原有，app.js 在用）
 *
 * controller：
 *   attach(host) -> detach()
 *       host = { messagesEl, inputEl, sendBtnEl, onState, onSessions, onTitle }
 *       · messagesEl 必给；inputEl / sendBtnEl 给了就自动绑 Enter 发送、
 *         自适应高度、发送/停止按钮切换（视图不必自己写）
 *       · 可重复 attach（弹窗 + 全屏页 = 两个挂载点，共用同一份状态）
 *       · detach 幂等；宿主元素将被 innerHTML 清掉前调用即可
 *   getState() -> { conversationId, title, sending, stage, think,
 *                   messages, error, loading, sessions }
 *       · messages: [{ role, content, name?, tool_calls?, pending? }] 只读快照
 *       · error: null | { kind: 'restore' | 'send', message }
 *   subscribe(cb) -> unsub        —— 订阅后**不立即回调**，请先 getState() 取当前值
 *   listSessions() -> Promise<[{ id, title, createdAt, updatedAt, messageCount }]>
 *   refreshSessions() -> Promise<list | null>   —— 内部已 catch，且一定会回调 onSessions
 *   openSession(id) -> Promise<boolean>   —— 失败：false + state.error + toast（不抛）
 *   newSession() -> void
 *   deleteSession(id) -> Promise<void>
 *   clearSessions() -> Promise<void>
 *   send(text) -> Promise<void>     —— 空串 / 生成中直接返回
 *   stop() -> void
 *   retry() -> Promise<void>        —— 语义见下方 retry 定义处
 *   openPanel() / closePanel() / isPanelOpen()
 *
 * 持久化键：
 *   ai_active_conv:<ledgerId>   —— 当前会话 id（按账本区分，切账本不串）
 *   ai_fab_pos                 —— 悬浮球位置（原有）
 *   ai_fab_style               —— 助手形象 id（吉祥物 id，见 core/ai-mascots.js；
 *                                存的是被删掉的老图标 id（如 robot）时会自动回落小熊）
 *   ai_panel_size               —— 聊天面板的自定义宽高（桌面端拖左上角把手；原有默认 400×600）
 *   sessionStorage: ai_chat_return_view —— 进全屏页前的视图 id（w2 的返回逻辑用）
 * ============================================================ */
import { API } from './api.js';
import { isLoggedIn, getUser } from './auth.js';
import { $, escapeHtml } from './dom.js';
import { handleError, toast } from './notify.js';
import { fmtDateTime } from './format.js';
import { DB, moduleEnabled, currentView } from './store.js';
import { navTo } from './router.js';
import { addPreRenderHook } from './render-hook.js';
import { renderAiContent, aiPostRender } from './ai-render.js';
import {
  getAppearances, getActiveAppearanceId, setActiveAppearance,
  renderAppearance, isMascot,
  primeActiveAppearance, loadAllAppearances,
  getAssistantSizePx, fabInnerPx,
} from './ai-mascots.js';
import { initMascot3D } from './ai-mascot3d.js';

const FAB_POS_KEY = 'ai_fab_pos';
/* 面板的自定义尺寸（桌面端拖左上角把手改宽高）。与悬浮球位置一样是**全局**偏好：
   它描述的是「这个人的界面」，不随账本切换而变（对比 ai_active_conv:<ledgerId>）。 */
const PANEL_SIZE_KEY = 'ai_panel_size';
/* 面板的自定义位置（桌面端拖头部移动）。与尺寸一样是全局偏好，不随账本切换而变。
   存 {x, y}（left / top）；没存过 ⇒ 退回 CSS 默认的 right:20px / bottom:20px。 */
const PANEL_POS_KEY = 'ai_panel_pos';
/* 面板最小尺寸与「贴边余量」：余量 40px 与 CSS 的 max-width:calc(100vw - 40px) 同口径
   （面板距视口右下角各 20px，两侧合计 40px）—— 两处必须一致，否则 JS 夹出来的尺寸
   会被 CSS 再夹一次，拖到边界时出现「拖了没反应」的错觉。 */
const PANEL_MIN_W = 320;
const PANEL_MIN_H = 320;
const PANEL_EDGE_MARGIN = 40;
/* 当前会话 id：**按账本区分**。写死一个全局键的话，在 A 账本聊到一半切到 B 账本，
 * 刷新后前端会拿着 A 的会话 id 去 B 的账本里取 —— 取不到，就是又一次「历史没了」。 */
const ACTIVE_CONV_PREFIX = 'ai_active_conv:';
/* 进全屏页前的视图 id。放 sessionStorage：随标签页走、刷新不丢，
 * 又不会让「另一个标签页从别处进的全屏」返回错误的地方。 */
const FULLSCREEN_RETURN_KEY = 'ai_chat_return_view';

/* ---------- 助手形象 ---------- */
/* 形象注册表在 core/ai-mascots.js：六只会动的吉祥物（kind='mascot'）。
   （kind='icon' 的经典小图标系列 2026-10-25 已整段撤掉，kind 判据保留着。）
   这里只负责把当前形象画到三个位置 —— 悬浮球 / 欢迎页 / 消息头像。
   选形象在「设置 → AI 助手 → 助手形象」与面板内选择器两处，都写同一个键。

   🚨 形象文件是**懒加载**的（见 ai-mascots.js）：启动时只下载存档里选中的那只，
      另外五只等打开选择器才拉。所以——
        · 建悬浮球**之前**要 `await primeActiveAppearance()`（下面 initAiAssistant 里），
          否则首屏那个球是空的（compact 形态在未加载时只能给空串）；
        · 打开选择器**之前**要 `await loadAllAppearances()`（见 toggleIconPicker）。 */

/** 消息头像 HTML：吉祥物走紧凑「只画头」形态（26px 整只熊会糊），经典图标走
 *  accent 渐变圆底 + 白图标（与旧 ::before 头像同视觉）。 */
function avatarHtml() {
  const id = getActiveAppearanceId();
  if (isMascot(id)) {
    return '<span class="ai-avatar ai-avatar--mascot">' + renderAppearance(id, 26, { compact: true }) + '</span>';
  }
  return '<span class="ai-avatar">' + renderAppearance(id, 22) + '</span>';
}

/** 用户头像 HTML：有 avatarUrl 就用图片，否则取用户名首字母做圆形占位。
 *  与设置页 profile.js 的 avatarHTML() 同逻辑，但尺寸 / class 跟 AI 头像对齐
 *  （.ai-avatar 26px 圆），保证两侧头像视觉一致。 */
function userAvatarHtml() {
  const u = getUser();
  if (!u) return '';
  if (u.avatarUrl) {
    return '<span class="ai-avatar ai-avatar--user"><img src="' + escapeHtml(u.avatarUrl) + '" alt="我"></span>';
  }
  const ch = (u.username || u.displayName || '?').charAt(0).toUpperCase();
  return '<span class="ai-avatar ai-avatar--user ai-avatar--fallback">' + escapeHtml(ch) + '</span>';
}

/* ============================================================
 * 一、控制器状态（**唯一真相源**）
 * ------------------------------------------------------------
 * 弹窗与全屏页只是两个「挂载点」，状态只此一份 —— 两处各自持有一份 messages
 * 就必然出现「弹窗里是新的、全屏页还是旧的」这类不一致。
 * ============================================================ */
const state = {
  conversationId: null,   // 当前会话 id（后端给）
  convUpdatedAt: null,    // 当前会话的最后活动时刻（ISO）—— 会话超时自动新开用它判陈旧
  title: '',              // 会话标题（后端自动命名后会回填）
  messages: [],           // 消息列表（内部对象可能带 _pending 等 UI 标记）
  sending: false,         // 是否正在生成
  stage: '',              // 「正在思考 / 正在调用工具」文案；空 = 不显示
  think: '',              // 本轮推理文本；只在本轮累积，**不入 messages**
  error: null,            // { kind: 'restore' | 'send', message }
  loading: false,         // 正在拉取历史
  sessions: null,         // 最近一次 listSessions 的结果
  drafting: false,        // 用户主动点了「新对话」⇒ 打开面板时不要自动载入最近会话
  /* 刷新恢复**失败**后置真：禁止 openPanel() 自动退到「最近一个会话」。
   *
   * 为什么必须有这个开关（实测踩到）：恢复失败会置 state.error，紧接着 openPanel()
   * 又会因为「当前没有会话」去 loadMostRecent()，而 openSession() 开头有一句
   * state.error = null —— 于是刚摆出来的错误提示被自己抹掉，用户看到一段**别的**
   * 会话，以为恢复成功了。这正是验收里点名要避免的「留假象」。
   * 置真期间错误条一直留在面板上（它自带「重试」）。
   * 清除时机 = 一切「用户明确表达意图」的入口：点重试 / 点新对话 / 在会话列表里
   * 主动选了某个会话（都收敛到 openSession 与 newSession）。 */
  suppressAutoLoad: false,
  /* 正在恢复中的会话 id（'' = 没有恢复在飞）。
   *
   * 它与「锚点」的区别：锚点（localStorage）是**持久**的意图，restoringId 是
   * **这一次进程里正在执行**的那次恢复。refreshSessions 的自动打开必须同时看两者 ——
   * 只看 localStorage 的话，生产路径（启动时恢复还在飞、挂载触发的刷新就进来了）
   * 会因为「锚点还在、恢复还没写完」而被挡住，结果右栏一直空着（实测踩过）。 */
  restoringId: '',
  /* 恢复失败的会话 id —— **刻意不复用 conversationId**。
   *
   * 为什么必须另存一个字段：恢复失败时我们会把 state.conversationId 置空、
   * 并调 saveActiveConversation()（它的 else 分支会 removeItem 掉 localStorage）。
   * 于是「刚才想恢复的那个 id」在两处都消失了 —— 点「重试」时拿不到它，
   * 只能退到「什么都没记过」那条分支：界面毫无变化、错误条也不动，
   * [重试] 成了一个**按了没反应的死按钮**（w2 实测抓到）。
   *
   * 它在失败时写下、在**成功打开** / 主动新会话 / 清空会话时清掉，
   * 是「还在等重试的那个目标」的唯一凭据。 */
  lastRestoreId: '',
};

let abortController = null;

/** 订阅者与挂载点。 */
const subscribers = new Set();
const mounts = new Set();

/* ---------- 持久化：当前会话 id ---------- */

/** 当前账本 id（拿不到就给 'default'，至少不会在账本之间串）。 */
function activeConvKey() {
  let lid = '';
  try { lid = getUser()?.defaultLedgerId || ''; } catch {}
  return ACTIVE_CONV_PREFIX + (lid || 'default');
}

function saveActiveConversation() {
  try {
    const key = activeConvKey();
    if (state.conversationId) localStorage.setItem(key, state.conversationId);
    else localStorage.removeItem(key);
  } catch {}
}

function savedActiveConversation() {
  try { return localStorage.getItem(activeConvKey()) || ''; } catch { return ''; }
}

/* ---------- 通知：订阅者 + 各挂载点 ---------- */

function publicMessage(m) {
  return {
    role: m.role,
    content: m.content,
    name: m.name,
    tool_calls: m.tool_calls,
    pending: !!m._pending,
  };
}

/** 只读状态快照。每次现算 —— 调用方拿到的是**拷贝**，改它不会污染真相源。 */
function getState() {
  return {
    conversationId: state.conversationId,
    title: state.title,
    sending: state.sending,
    stage: state.stage,
    think: state.think,
    messages: state.messages.map(publicMessage),
    error: state.error ? { kind: state.error.kind, message: state.error.message } : null,
    loading: state.loading,
    sessions: state.sessions ? state.sessions.map(s => Object.assign({}, s)) : null,
  };
}

function notify() {
  const snap = getState();
  subscribers.forEach(cb => { try { cb(snap); } catch (err) { console.error('[ai] 订阅回调异常', err); } });
  mounts.forEach(m => {
    if (!m.onState) return;
    try { m.onState(snap); } catch (err) { console.error('[ai] onState 回调异常', err); }
  });
  renderAll();
}

function emitSessions(list) {
  mounts.forEach(m => {
    if (!m.onSessions) return;
    try { m.onSessions(list); } catch (err) { console.error('[ai] onSessions 回调异常', err); }
  });
}

function emitTitle() {
  mounts.forEach(m => {
    if (!m.onTitle) return;
    try { m.onTitle(state.title); } catch (err) { console.error('[ai] onTitle 回调异常', err); }
  });
}

function subscribe(cb) {
  if (typeof cb !== 'function') return () => {};
  subscribers.add(cb);
  /* 刻意**不**立即回调：订阅者通常在渲染函数里调用，立刻回调会变成
   * 「渲染 → 回调 → 再渲染」的隐式重入。要当前值请显式 getState()。 */
  return () => subscribers.delete(cb);
}

/* ============================================================
 * 二、挂载点（弹窗 / 全屏页共用同一份渲染）
 * ============================================================ */

function attach(host) {
  const h = host || {};
  if (!h.messagesEl) return () => {};

  const mount = {
    messagesEl: h.messagesEl,
    inputEl: h.inputEl || null,
    sendBtnEl: h.sendBtnEl || null,
    micBtnEl: h.micBtnEl || null,
    onState: typeof h.onState === 'function' ? h.onState : null,
    onSessions: typeof h.onSessions === 'function' ? h.onSessions : null,
    onTitle: typeof h.onTitle === 'function' ? h.onTitle : null,
    _cleanup: [],
  };
  mounts.add(mount);
  bindHostInput(mount);
  renderMount(mount);
  updateSendButtons();
  if (mount.onState) { try { mount.onState(getState()); } catch {} }
  if (mount.onSessions && state.sessions) { try { mount.onSessions(state.sessions); } catch {} }

  let done = false;
  return () => {
    if (done) return;
    done = true;
    detachMount(mount);
  };
}

function detachMount(mount) {
  if (!mounts.has(mount)) return;
  mounts.delete(mount);
  mount._cleanup.forEach(fn => { try { fn(); } catch {} });
  mount._cleanup = [];
}

/** 给一个挂载点绑输入区行为（Enter 发送 / 自适应高度 / 发送↔停止）。 */
function bindHostInput(m) {
  const input = m.inputEl;
  const btn = m.sendBtnEl;

  if (input) {
    /* Enter 发送，Shift+Enter 换行（textarea 默认行为，不 preventDefault 即可）。
       占位符也提示了 Shift+Enter。 */
    const onKey = (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        send(input.value);
      }
    };
    /* 自适应高度：单行时一行高，多行时跟着长，最高 160px 后出滚动条。
       120→160：换行写多行指令（如记账备注）时能多看到两行，不至于刚换行就滚动。 */
    const onInput = () => {
      input.style.height = 'auto';
      input.style.height = Math.min(input.scrollHeight, 160) + 'px';
    };
    /* 禁用输入框上的滚轮滚动（用户反馈「输入框上下滑滚轮不需要」）：
       多行内容仍可用方向键 / 拖滚动条查看，只拦滚轮，避免误触把输入框内容
       滚走、或在与消息区交界处抢滚动。passive:false 才能 preventDefault。 */
    const onWheel = (e) => { e.preventDefault(); };
    input.addEventListener('wheel', onWheel, { passive: false });
    input.addEventListener('keydown', onKey);
    input.addEventListener('input', onInput);
    m._cleanup.push(() => {
      input.removeEventListener('wheel', onWheel);
      input.removeEventListener('keydown', onKey);
      input.removeEventListener('input', onInput);
    });
  }

  if (btn) {
    const onClick = () => {
      if (state.sending) stop();
      else send(input ? input.value : '');
    };
    btn.addEventListener('click', onClick);
    m._cleanup.push(() => btn.removeEventListener('click', onClick));
  }

  /* 语音输入（Web Speech API）：浏览器不支持时按钮自动隐藏。 */
  if (input && m.micBtnEl) {
    const unbindVoice = bindVoiceInput(input, m.micBtnEl);
    m._cleanup.push(unbindVoice);
  }
}

/* ---------- 语音输入（Web Speech API） ----------
 * 用 window.SpeechRecognition / webkitSpeechRecognition 做语音转文字。
 * · 点麦克风按钮开始听，再点一次停止；
 * · 听的过程中 interim（临时）结果实时填进输入框，final 结果追加到基础文本；
 * · continuous + 自动重启：浏览器在一段静默后会主动 end，onend 里若仍在录音就重启，
 *   否则用户说一句停一下就要反复点按钮；
 * · 不支持 SpeechRecognition 的浏览器（如 Firefox）⇒ 按钮隐藏，不报错。
 * · 语言取浏览器语言，回退 zh-CN（本项目主要中文用户）。 */
function bindVoiceInput(inputEl, micBtnEl) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    micBtnEl.style.display = 'none';
    return () => {};
  }

  let recognition = null;
  let recording = false;
  let baseText = '';       // 录音前输入框已有的文字（final 结果追加在这后面）

  const setRecording = (on) => {
    recording = on;
    micBtnEl.classList.toggle('recording', on);
    micBtnEl.title = on ? '停止语音输入' : '语音输入';
  };

  const stop = () => {
    setRecording(false);
    if (recognition) {
      try { recognition.onresult = null; recognition.onerror = null; recognition.onend = null; } catch {}
      try { recognition.stop(); } catch {}
      recognition = null;
    }
  };

  const start = () => {
    recognition = new SR();
    recognition.lang = (navigator.language || 'zh-CN').replace('_', '-');
    recognition.continuous = true;
    recognition.interimResults = true;

    baseText = inputEl.value;
    if (baseText && !baseText.endsWith(' ') && !baseText.endsWith('\n')) baseText += ' ';

    recognition.onresult = (e) => {
      let interim = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) {
          baseText += r[0].transcript;
          if (!baseText.endsWith(' ')) baseText += ' ';
        } else {
          interim += r[0].transcript;
        }
      }
      inputEl.value = baseText + interim;
      inputEl.dispatchEvent(new Event('input', { bubbles: true }));
    };

    recognition.onerror = (e) => {
      if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
        toast('麦克风权限被拒绝，请在浏览器设置中允许后重试', 'error');
        stop();
      } else if (e.error === 'no-speech') {
        /* 没检测到语音是正常的（用户还没开口），不报错 —— onend 会自动重启 */
      } else {
        stop();
      }
    };

    recognition.onend = () => {
      /* 仍在录音状态 ⇒ 浏览器因静默主动结束了，重启继续听 */
      if (recording) {
        try { recognition.start(); } catch { stop(); }
      }
    };

    try {
      recognition.start();
      setRecording(true);
    } catch (err) {
      toast('无法启动语音输入：' + (err.message || err), 'error');
      stop();
    }
  };

  const onClick = () => {
    if (recording) stop();
    else start();
  };

  micBtnEl.addEventListener('click', onClick);
  return () => {
    stop();
    micBtnEl.removeEventListener('click', onClick);
  };
}

/** 清空所有挂载点的输入框（发出去之后不能留在屏幕上）。 */
function clearInputs() {
  mounts.forEach(m => {
    if (!m.inputEl) return;
    m.inputEl.value = '';
    m.inputEl.style.height = 'auto';
  });
}

function renderAll() {
  mounts.forEach(renderMount);
  updateSendButtons();
}

/* ============================================================
 * 三、消息渲染
 * ============================================================ */

function renderWelcome() {
  const id = getActiveAppearanceId();
  const mascot = isMascot(id);
  /* 吉祥物：透明底直接画整只（56px 看得清肚子）；经典图标：accent 渐变圆底 + 白图标。 */
  const icon = mascot
    ? '<div class="ai-welcome-icon ai-welcome-icon--mascot">' + renderAppearance(id, 80) + '</div>'
    : '<div class="ai-welcome-icon">' + renderAppearance(id, 28) + '</div>';
  return '<div class="ai-welcome">' +
    icon +
    '<div class="ai-welcome-title">你好，我是 AI 助手</div>' +
    '<div class="ai-welcome-desc">可以帮你查账、记账、修改设置、操作报表中心。<br>试试问我：「本月收支情况」「记一笔午餐支出 35 元」</div>' +
    '</div>';
}

/** 恢复 / 发送失败的可见提示。**这是「不许静默」的落点**：
 *  不写成一条普通消息 —— 那会混进对话历史被当成上下文重放；
 *  也不只写 toast —— 用户切走一下回来就看不见了。 */
function renderErrorNotice() {
  if (!state.error) return '';
  const isRestore = state.error.kind === 'restore';
  return '<div class="ai-error-notice" style="margin:0 0 10px;padding:8px 10px;border:1px solid var(--exp,#e5484d);border-radius:8px;color:var(--exp,#e5484d);background:var(--exp-soft,rgba(229,72,77,.12));font-size:12.5px;line-height:1.55">'
    + '<strong>' + (isRestore ? '历史恢复失败' : '这一轮没能完成') + '</strong>：'
    + escapeHtml(state.error.message || '')
    + ' <a href="javascript:void(0)" data-ai-retry="1" style="color:inherit;text-decoration:underline;cursor:pointer">重试</a>'
    + '</div>';
}

function renderLoading() {
  return '<div class="ai-welcome"><div class="ai-welcome-desc">正在载入会话历史…</div></div>';
}

/** 当前是否已有正文在流式输出（决定要不要继续显示「思考中」那行）。 */
function hasStreamingText() {
  const last = state.messages[state.messages.length - 1];
  return !!(last && last.role === 'assistant' && String(last.content || '').trim());
}

/** 「正在思考 / 正在调用工具」提示 —— 一闪；有正文时自动让位。
 *
 *  这是纯 UI 状态，不进 state.messages：它不该被当成一条消息落库 / 重放。 */
function renderPending() {
  if (!state.sending) return '';
  const stage = state.stage || (state.messages.length ? '' : '正在思考…');
  const think = state.think
    ? '<details class="ai-think"><summary>思考过程</summary><div class="ai-think-body">'
      + escapeHtml(state.think.slice(-2000)) + '</div></details>'
    : '';
  // 已有正文在流式输出时，只留推理折叠（若有），不再挂"思考中"那行
  if (!stage && !think) return '';
  const dots = '<span class="ai-dots"><i></i><i></i><i></i></span>';
  return '<div class="ai-msg ai-msg-pending">'
    + avatarHtml()
    + '<div class="ai-msg-bubble">' + dots
    + (stage ? '<span class="ai-pending-text">' + escapeHtml(stage) + '</span>' : '')
    + '</div>' + think + '</div>';
}

function renderMessage(m) {
  if (m.role === 'user') {
    /* 用户消息保持纯文本（pre-wrap）：用户在输入框里敲的换行要原样显示，
       不该被 Markdown 解释成段落 / 列表（否则「1. 」开头的记账指令会被吃成列表项）。 */
    return '<div class="ai-msg ai-msg-user">' + userAvatarHtml()
      + '<div class="ai-msg-bubble">' + escapeHtml(m.content) + '</div></div>';
  }
  if (m.role === 'assistant') {
    const content = m.content || '';
    if (!content && m.tool_calls) return '';
    /* 助手消息走 Markdown 渲染（core/ai-render.js）：标题 / 列表 / 代码块 / 表格 /
       围栏组件（chart / map 等，按注册表分发）。不再 escapeHtml 成纯文本。 */
    return '<div class="ai-msg ai-msg-ai">' + avatarHtml()
      + '<div class="ai-msg-bubble">' + renderAiContent(content) + '</div></div>';
  }
  if (m.role === 'tool') {
    return renderToolResult(m);
  }
  return '';
}

const TOOL_LABELS = {
  get_dashboard: '获取总览', get_accounts: '查询账户', get_transactions: '查询流水',
  get_trial_balance: '试算平衡', get_account_overview: '账户概览',
  create_transaction: '记账', create_voucher: '创建凭证',
  get_settings: '读取设置', update_settings: '修改设置', toggle_module: '切换模块',
  get_report_panels: '查询面板', create_report_panel: '创建面板',
  add_report_widget: '添加组件', delete_report_panel: '删除面板',
};

function renderToolResult(m) {
  let result;
  try { result = JSON.parse(m.content); } catch { return ''; }
  const label = TOOL_LABELS[m.name] || m.name || '';
  const ok = result.success !== false;
  const summary = result.summary || result.error || '';
  return '<div class="ai-msg ai-msg-tool ' + (ok ? '' : 'failed') + '">' +
    '<div class="ai-tool-icon">' + (ok ? '✓' : '✗') + '</div>' +
    '<div class="ai-tool-text"><span class="ai-tool-name">' + escapeHtml(label) + '</span>' +
    (summary ? '<span class="ai-tool-summary">' + escapeHtml(summary) + '</span>' : '') +
    '</div></div>';
}

function renderMount(m) {
  if (!m || !m.messagesEl) return;
  const box = m.messagesEl;
  if (!state.messages.length && !state.sending) {
    box.innerHTML = renderErrorNotice() + (state.loading ? renderLoading() : renderWelcome());
  } else {
    box.innerHTML = renderErrorNotice()
      + state.messages.map(renderMessage).join('')
      + renderPending();
  }
  box.scrollTop = box.scrollHeight;
  /* 欢迎页的 3D 吉祥物画布需要 DOM 就位后初始化（消息头像走 2D，无画布时 no-op）。 */
  initMascot3D(box);
  /* 组件占位（.ai-component）需要 DOM 就位后才能初始化（Chart.js / Leaflet 等）。
     innerHTML 刚写完，趁此刻跑一遍渲染后钩子。无注册钩子时是 no-op。 */
  aiPostRender(box);
  const retryEl = box.querySelector('[data-ai-retry]');
  if (retryEl) {
    retryEl.addEventListener('click', (e) => { e.preventDefault(); retry(); });
  }
}

/* 发送 / 停止 是**同一个按钮**：空闲时是「发送」，生成中变成「停止」（方形图标）。
   这样不占额外空间，也让「生成中」这件事在按钮上一眼可见。 */
const SEND_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="18" height="18"><path d="M22 2L11 13M22 2l-7 20-4-9-9-4z"/></svg>';
const STOP_ICON = '<svg viewBox="0 0 24 24" fill="currentColor" width="16" height="16"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>';
/* 语音输入按钮图标（麦克风）。 */
const MIC_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="18" height="18"><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2M12 19v4M8 23h8"/></svg>';

function updateSendButtons() {
  mounts.forEach(m => {
    const btn = m.sendBtnEl;
    if (!btn) return;
    btn.disabled = false;                       // 生成中不禁用：那一下正好用来「停止」
    btn.classList.toggle('sending', state.sending);
    btn.title = state.sending ? '停止生成' : '发送';
    btn.innerHTML = state.sending ? STOP_ICON : SEND_ICON;
  });
}

/* ---------- 消息写入（内部） ---------- */

function appendMessage(m) {
  state.messages.push(m);
}

function appendContentDelta(delta) {
  let last = state.messages[state.messages.length - 1];
  if (!last || last.role !== 'assistant' || last._toolPhase) {
    last = { role: 'assistant', content: '' };
    state.messages.push(last);
  }
  last.content = (last.content || '') + delta;
}

/* ============================================================
 * 四、会话管理
 * ============================================================ */

async function listSessions() {
  const res = await API.aiConversations();
  const list = (res && res.conversations) || [];
  state.sessions = list;
  emitSessions(list);
  return list;
}

/** 供视图在渲染时调用。**内部已 catch**（视图不该因为一次列表失败就白屏），
 *  且一定会回调 onSessions —— 否则视图拿不到「拉过了但没有会话」这个事实。 */
async function refreshSessions() {
  let list = null;
  try {
    list = await listSessions();
  } catch (err) {
    console.warn('[ai] 会话列表获取失败', err);
    state.sessions = [];
    emitSessions([]);
    return null;
  }

  /* 有挂载点、却没有当前会话 ⇒ 自动打开最近一个。
   *
   * 为什么落在这里而不是让每个视图各写一遍：**直接访问 #/ai_chat**（收藏夹、
   * 聊天记录里的链接、手打地址）时，控制器手里没有任何会话 —— 全屏页的左栏有
   * 列表、右栏却一片空白，看起来像「历史全没了」。这条让右栏跟着左栏走。
   *
   * 四个前置条件缺一不可：
   *   · mounts.size —— 没有挂载点说明这个页面根本没显示聊天（例如启动时顺手
   *     刷一次列表），不为一次「没人看」的取数多拉一个会话；
   *   · !drafting —— 用户刚点了「新对话」，不许把草稿顶掉；
   *   · !suppressAutoLoad —— 刚刚恢复失败（见 state 里那条说明），此时自动打开
   *     一个别的会话，正好把错误条和「他说的是哪个会话」一起抹掉；
   *   · !savedActiveConversation() —— 🚨 **别抢在「恢复锚点会话」前面**。
   *
   * 最后这一条是补出来的（w2 用拦截 setItem 的调用栈抓到，verifier §9 撞上）：
   *   冷启动带锚点时，openSession(saved) 与挂载触发的 refreshSessions() 是两条并发路径。
   *   恢复还没返回的那个窗口里，本函数的其它条件**全都成立**（conversationId 还是 null、
   *   没人点新对话、没恢复失败、loading 已复位）—— 于是它抢先装上「列表第一条」
   *   （较新那个），既显示了**错的会话**，又把这个 id 写回 localStorage，
   *   把用户明确点名的那条锚点**覆盖掉**。单会话时两者恰好是同一条，所以一直隐身。
   *
   * 「锚点还在就不自动打开」是安全的，因为：
   *   · 锚点有效 ⇒ 恢复流程本来就会打开它（这里本就不该插手）；
   *   · 锚点不存在 ⇒ 恢复会走 b)/c) 分支：b) 置 suppressAutoLoad 挡住自动打开；
   *     c) 清掉锚点 —— 于是**下一次** refreshSessions（挂载时那次之后还会有：
   *     发送/删除后的刷新等）就能正常接手，右栏不会永远空着。
   *   代价只是「锚点指向一个已删会话」时，右栏要多等一次列表刷新才自动打开 ——
   *   相对于「显示了错的会话并且把锚点改写掉」，这个代价小得多。 */
  /* 谁是「该自动打开的那一个」：
   *   · 有锚点（含生产中正被恢复的那个）⇒ 就是**锚点本身**，且锚点还在恢复手上，
   *     这里最多只是**兜底补一次**（计划外的刷新可能刚好卡在恢复完成之前溜进来）；
   *   · 没有锚点 ⇒ 列表第一条。
   *  打开 list[0] 而不是锚点是错的：那正是「显示了**别的**会话并把锚点改写掉」的来源。 */
  const anchor = state.restoringId || savedActiveConversation();
  const target = anchor && list.some(c => c.id === anchor)
    ? anchor                                   // 锚点还在 ⇒ 打开它（而不是较新的那条）
    : (anchor ? '' : (list[0] || {}).id);       // 锚点没了 ⇒ 等恢复流程裁决，别乱开
  if (!state.conversationId && !state.drafting && !state.suppressAutoLoad
      && !state.loading && target && mounts.size) {
    await openSession(target);
  } else {
    notify();
  }
  return list;
}

/** 打开（切换）某个会话：拉完整历史并渲染。
 *  失败**不抛**（视图里 await 它不该炸），但一定置 state.error + toast。 */
async function openSession(id) {
  if (!id) return false;
  if (state.sending) stop();      // 切会话前先收掉正在跑的流，否则两条流会写进同一个列表
  /* 走到这里 = 用户明确要打开某个会话（点错误条重试 / 在列表里选 / 删除后退到最近一个），
   * 所以解除恢复失败的抑制 —— 否则会出现「他明明选了 B，界面却不肯打开 B」。 */
  state.suppressAutoLoad = false;
  state.error = null;
  state.loading = true;
  notify();
  try {
    const conv = await API.aiGetConversation(id);
    state.conversationId = conv.id;
    state.convUpdatedAt = conv.updatedAt || null;
    state.title = conv.title || '';
    state.messages = (conv.messages || []).map(m => Object.assign({}, m));
    state.loading = false;
    state.drafting = false;
    state.lastRestoreId = '';   // 真的打开了 ⇒ 没有「还在等重试」的目标了
    saveActiveConversation();
    emitTitle();
    notify();
    return true;
  } catch (err) {
    state.loading = false;
    // 记下这个 id：这一次没打开，但它正是「重试」该去够的东西（见 lastRestoreId 的说明）。
    state.lastRestoreId = id;
    state.error = { kind: 'restore', message: '打不开这个会话：' + (err.message || err) };
    notify();
    handleError(err);
    return false;
  }
}

/** 新会话：conversationId 置空，真正 id 由首次发送时后端 SSE 下发。 */
function newSession() {
  if (state.sending) stop();
  state.suppressAutoLoad = false;
  state.lastRestoreId = '';   // 主动开新对话 ⇒ 不再有「等重试」的目标
  state.conversationId = null;
  state.convUpdatedAt = null;
  state.title = '';
  state.messages = [];
  state.error = null;
  state.stage = '';
  state.think = '';
  state.loading = false;
  /* 标记「这是一张用户主动开的新对话」：此后打开面板不要自动载入最近一个会话，
   * 否则「点新对话 → 关掉 → 再打开」会莫名其妙回到旧对话。 */
  state.drafting = true;
  saveActiveConversation();
  emitTitle();
  notify();
}

async function deleteSession(id) {
  if (!id) return;
  await API.aiDeleteConversation(id);
  if (id === state.conversationId) {
    state.conversationId = null;
    state.convUpdatedAt = null;
    state.messages = [];
    state.title = '';
  }
  saveActiveConversation();
  emitTitle();
  const list = await refreshSessions();
  /* 删掉的正是当前会话时，退到最近一个会话（**显式**走 openSession，
   * 这样历史是不是真的还在由接口说了算，而不是前端假装还在）。 */
  if (!state.conversationId && list && list.length) {
    await openSession(list[0].id);
  } else {
    notify();
  }
}

async function clearSessions() {
  await API.aiClearConversations();
  state.lastRestoreId = '';
  state.conversationId = null;
  state.convUpdatedAt = null;
  state.messages = [];
  state.title = '';
  state.error = null;
  saveActiveConversation();
  emitTitle();
  await refreshSessions();
  notify();
}

/* ============================================================
 * 五、发送消息 / SSE
 * ============================================================ */

async function send(text) {
  if (state.sending) return;
  const body = String(text == null ? '' : text).trim();
  if (!body) return;

  clearInputs();
  appendMessage({ role: 'user', content: body });
  state.drafting = false;
  state.convUpdatedAt = new Date().toISOString();   // 刚发过话 ⇒ 会)会话不陈旧
  state.error = null;
  state.sending = true;
  state.stage = '正在思考…';   // 立即给出等待反馈（不等第一个字节）
  state.think = '';
  notify();

  abortController = new AbortController();
  const signal = abortController.signal;
  try {
    const stream = API.aiChatStream(body, state.conversationId, { signal });
    for await (const event of stream) {
      handleSSEEvent(event);
    }
  } catch (err) {
    if (err && err.name === 'AbortError') {
      appendMessage({ role: 'assistant', content: '（已停止）' });
    } else {
      appendMessage({ role: 'assistant', content: '出错了：' + (err.message || err) });
      state.error = { kind: 'send', message: (err && err.message) || String(err) };
      handleError(err);
    }
  } finally {
    state.sending = false;
    state.stage = '';
    state.think = '';
    abortController = null;
    notify();
    /* 跑完（含失败）刷一次会话列表：标题是后端按第一条用户消息自动命名的，
     * 不重取的话全屏页左栏会一直显示「新对话」。 */
    refreshSessions().catch(() => {});
  }
}

/** 用户点「停止」：中断本次流。已收到的部分内容保留。 */
function stop() {
  if (abortController) {
    try { abortController.abort(); } catch { /* ignore */ }
  }
}

/** 重试上一次没做成的事：
 *   · 恢复类失败（打不开会话）⇒ 重新按**记住的**会话 id 拉一次；
 *   · 发送类失败 ⇒ 重新发一次最后那条用户消息。
 *  刻意不做「续写」：后端一次请求就是一轮完整问答，没有可续的中间态。 */
async function retry() {
  const kind = state.error ? state.error.kind : '';
  if (kind === 'restore') {
    /* 顺序要紧：**lastRestoreId 优先**。恢复失败时 localStorage 里的 id 已经被
     * saveActiveConversation() 抹掉、conversationId 也置空了，只剩下它。 */
    const saved = state.lastRestoreId || savedActiveConversation() || state.conversationId;
    if (saved) {
      const ok = await openSession(saved);
      if (!ok) {
        /* 仍然打不开 —— 必须**让用户看见**（错误条换一句新的文案）。
         * 这里早先是「不 ok 就改文案」，但 saved 永远为空 ⇒ 走不到，
         * 表现为「点重试完全没反应」。 */
        state.error = { kind: 'restore',
                        message: '仍然打不开会话 ' + saved + '（它可能已被删除）。' };
        notify();
      }
      return;
    }
    /* 真的一无所知（例如用户手动清了 localStorage）：不要静默地什么都不做，
     * 至少把「没有可恢复的会话」这句话摆出来，再把状态收干净。 */
    state.error = { kind: 'restore',
                    message: '没有可恢复的会话记录了：请点「新对话」重新开始。' };
    notify();
    return;
  }
  const lastUser = [...state.messages].reverse().find(m => m.role === 'user');
  if (!lastUser) return;
  /* 去掉上一条失败留下的「出错了：…」气泡 —— 留着它，用户会以为重试前那条也失败了。 */
  const tail = state.messages[state.messages.length - 1];
  if (tail && tail.role === 'assistant' && !tail.tool_calls && tail.content
      && String(tail.content).startsWith('出错了：')) {
    state.messages.pop();
  }
  state.error = null;
  await send(lastUser.content);
}

function handleSSEEvent(event) {
  switch (event.type) {
    case 'conversation_id':
      state.conversationId = event.id;
      saveActiveConversation();
      break;
    case 'status':
      // 进度事件（DSH 会发 turn_start / step_start 等）—— 只用来刷新等待文案
      if (!hasStreamingText()) state.stage = '正在思考…';
      notify();
      break;
    case 'thinking':
      // 推理文本：给个折叠块，不打断正文
      state.think += (event.text || '');
      state.stage = '正在思考…';
      notify();
      break;
    case 'content_delta':
      state.stage = '';           // 正文来了，收起"思考中"
      appendContentDelta(event.content);
      notify();
      break;
    case 'tool_start':
      state.stage = '正在调用工具：' + (TOOL_LABELS[event.name] || event.name || '') + '…';
      state.messages.push({ role: 'tool', name: event.name, content: JSON.stringify({ success: true, summary: '执行中…' }), _pending: true });
      notify();
      break;
    case 'tool_result': {
      const idx = state.messages.findIndex(m => m._pending);
      if (idx >= 0) {
        state.messages[idx] = { role: 'tool', name: event.name, content: JSON.stringify(event.result) };
      } else {
        state.messages.push({ role: 'tool', name: event.name, content: JSON.stringify(event.result) });
      }
      state.stage = '正在思考…';   // 工具回来了，等模型继续
      notify();
      break;
    }
    case 'error':
      appendMessage({ role: 'assistant', content: '⚠️ ' + event.message });
      // 服务端说失败了 —— 同样要留下可见痕迹 + 可重试入口，不能只当一条普通消息
      state.error = { kind: 'send', message: event.message };
      notify();
      break;
    case 'done':
      break;
  }
}

/* ============================================================
 * 六、刷新恢复
 * ------------------------------------------------------------
 * 刷新后**只恢复会话状态**（messages / conversationId 载入内存），**不自动弹出
 * 面板** —— 面板只在用户点悬浮球时才显示（2026-10-24 用户要求）。恢复出的历史
 * 在用户点开面板时立即可见，不会丢；失败绝不静默（toast + state.error，点开面板
 * 后错误条可见）。三种情形分开对待：
 *   a) 记着会话 id 且拉得到  ⇒ 载入历史到内存（不弹面板），点悬浮球即见
 *   b) 记着会话 id 但拉不到  ⇒ toast 报错 + state.error（不弹面板），点开面板见错误条
 *   c) 没记过 / 会话被删光   ⇒ 不打扰用户（不动 UI），后台刷一次列表
 * ============================================================ */
async function restoreActiveConversation() {
  const saved = savedActiveConversation();
  /* 标记「恢复在飞」：并发进来的任何一次 refreshSessions 都会看到它，
   * 从而不抢着打开别的会话（见 refreshSessions 里对 anchor 的说明）。
   * finally 里清掉：无论是成功、失败抛错，还是中途 return，都不会把它永久挂着。 */
  state.restoringId = saved || '';
  try {

  if (!saved) {
    // c) 从没用过 AI 助手（或主动清空过会话 / 上次的会话已被删除）：不要凭空弹出
    //    一个空面板吓人。但仍要刷列表 —— 全屏页 #/ai_chat 的左栏靠它。
    //
    //    ⚠️ 顺手清掉「恢复失败」态：不清的话，一旦走到这条分支就再也回不到正常态了
    //    （错误条一直挂着，而这里根本没有可恢复的目标）。只清 restore 类；
    //    发送类错误（kind='send'）不该被一次列表刷新抹掉。
    if (state.error && state.error.kind === 'restore') {
      state.error = null;
      state.suppressAutoLoad = false;
      notify();
    }
    refreshSessions().catch(() => {});
    return false;
  }

  const ok = await openSession(saved);

  if (!ok) {
    // b) 恢复失败：把面板打开、**把错误摆出来**，并给出下一步（新对话 / 重试）。
    //    早先这里是静默 catch ⇒ 用户看到一张空欢迎页，以为「对话被删了」。
    const gone = state.error && /404|不存在|Not Found/i.test(state.error.message || '');
    state.error = {
      kind: 'restore',
      message: gone
        ? '上次的会话（' + saved + '）已经不存在了，可能被删除了。'
        : '没能取回上次的会话（' + saved + '）：' + ((state.error && state.error.message) || '未知原因'),
    };
    /* 清掉对话内容，让面板呈现**空态 + 错误条**。
     *
     * 为什么不是「保留已载入的消息、只加一条错误提示」：恢复失败时手里那段消息
     * 属于**另一个**会话。把它继续摆在原会话标题下，用户会当成「历史还在」——
     * 那还是假象，只是换了个形式。宁可空着并把原因写在明处（错误条自带「重试」），
     * 也不要让他对着一份来历不明的对话继续提问（上下文还不是这一轮的）。 */
    state.messages = [];
    state.conversationId = null;
    state.convUpdatedAt = null;
    state.title = '';
    state.suppressAutoLoad = true;   // 见 state 里对这个开关的说明
    /* 此刻 intentionally 清掉「记住的会话」：它已经不存在了，留着只会在下次启动时
     * 再报一次同样的错。但 openSession 失败时已经把 id 记进 lastRestoreId，
     * [重试] 因此仍然够得到它 —— 两个字段分工不同，别合并。 */
    saveActiveConversation();
    /* 不自动弹面板（2026-10-24 用户要求：只有点图标才显示弹窗）。
     * 错误仍不静默：toast 立刻提示 + state.error 落地 —— 用户点开悬浮球时
     * renderMount 会把 .ai-error-notice 画出来，自带 [重试] 入口。 */
    notify();
    toast('对话历史恢复失败，点 AI 图标查看详情', 'error');
    return false;
  }

  // a) 成功：历史已载入内存，**不自动弹面板**（2026-10-24 用户要求：
  //    只有点图标才显示弹窗）。用户点悬浮球时 openPanel → renderMount 立刻画出历史。
  state.error = null;
  emitTitle();
  notify();
  return true;

  } finally {
    // 恢复这一段结束了（无论成败）—— 放开自动打开，让后续的列表刷新正常工作。
    state.restoringId = '';
  }
}

/* ============================================================
 * 七、悬浮图标
 * ============================================================ */

let fabEl = null;
let panelEl = null;

/* ---------- 站内提醒并入 AI 助手 ----------
 * 待办到期的站内信通知（与顶栏铃铛同一数据源 /api/todo/notifications）现在也
 * 在 AI 悬浮球上露出来：右上一个未读数角标 .ai-fab-badge，上方一条文字提醒
 * .ai-fab-hint（最近一条未读通知的标题）。打开聊天面板即视为「已看到」，
 * 全部标记已读并清掉角标（与铃铛同源，通过 ledger:notifications-changed 事件
 * 让顶栏铃铛角标同步刷新）。
 *
 * 仅在 todo 模块开启时拉取（关了就不会有通知，也不必请求）。静默失败：网络
 * 断了不该让悬浮球报错。
 *
 * 📌 模块独立性：这是**前端 REST 消费** todo 的已公开通知 API，不是后端 import
 *    （后端 ai_assistant 模块没有 import todo，modules-no-cross 契约不红）。
 *    与顶栏铃铛同源 —— AI 助手本就是集成入口（executor 已派发 personal/enterprise）。
 *    关 todo ⇒ moduleEnabled('todo') 守住、不调不崩；关 ai_assistant ⇒ 球拆掉、提醒回铃铛。
 *    详见 docs/模块/待办提醒模块.md §七「站内信的消费者」。 */
let reminderState = { count: 0, title: '' };
let reminderTimer = null;
const REMINDER_INTERVAL_MS = 60000;

/** 在悬浮球里幂等地补上「未读角标 + 文字提醒」两个装饰元素。
 *  createFab / rebuildFabIcon 每次重写 innerHTML 后都要调一次 —— 它们把球
 *  内容换成新形象时会把这两个元素一起冲掉。追加在吉祥物之后，保证
 *  fabEl.firstElementChild 仍是吉祥物（previewFabSize 按它跟手缩放）。 */
function ensureFabDecor() {
  if (!fabEl) return;
  if (!fabEl.querySelector('#ai-fab-badge')) {
    const badge = document.createElement('span');
    badge.className = 'ai-fab-badge';
    badge.id = 'ai-fab-badge';
    badge.style.display = 'none';
    fabEl.appendChild(badge);
  }
  if (!fabEl.querySelector('#ai-fab-hint')) {
    const hint = document.createElement('div');
    hint.className = 'ai-fab-hint';
    hint.id = 'ai-fab-hint';
    hint.style.display = 'none';
    fabEl.appendChild(hint);
  }
  applyFabReminder();
}

/** 把 reminderState 反映到角标 / 文字提醒的可见性与内容。 */
function applyFabReminder() {
  if (!fabEl) return;
  const badge = fabEl.querySelector('#ai-fab-badge');
  const hint = fabEl.querySelector('#ai-fab-hint');
  const n = reminderState.count;
  if (badge) {
    if (n > 0) {
      badge.textContent = n > 99 ? '99+' : String(n);
      badge.style.display = '';
    } else {
      badge.style.display = 'none';
    }
  }
  if (hint) {
    if (n > 0 && reminderState.title) {
      hint.textContent = reminderState.title;
      hint.style.display = '';
    } else {
      hint.style.display = 'none';
    }
  }
}

/** 拉一次未读数 + 最近一条未读通知标题，刷新悬浮球角标 / 文字提醒。
 *  静默失败：网络断了不该让悬浮球报错。 */
async function refreshAiReminder() {
  if (!fabEl) return;
  if (!moduleEnabled('todo')) {
    if (reminderState.count || reminderState.title) {
      reminderState = { count: 0, title: '' };
      applyFabReminder();
    }
    return;
  }
  try {
    const [unread, latest] = await Promise.all([
      API.todoUnreadCount(),
      API.todoNotifications({ unread_only: true, limit: 1 }),
    ]);
    const count = (unread && unread.count) || 0;
    const list = latest || [];
    const title = list.length ? (list[0].title || '') : '';
    reminderState = { count, title };
    applyFabReminder();
    /* 同步顶栏铃铛角标（同一数据源，避免两边数字不一致）。 */
    try { window.dispatchEvent(new CustomEvent('ledger:notifications-changed', { detail: { count } })); } catch {}
  } catch { /* 静默 */ }
}

function onVisibilityForReminder() {
  if (document.visibilityState === 'visible') refreshAiReminder();
}

function startReminderTimer() {
  stopReminderTimer();
  refreshAiReminder();
  reminderTimer = setInterval(refreshAiReminder, REMINDER_INTERVAL_MS);
  /* 标签页回到前台时立刻刷一次：用户切走再切回，期间可能新到了提醒。 */
  document.addEventListener('visibilitychange', onVisibilityForReminder);
}

function stopReminderTimer() {
  if (reminderTimer) { clearInterval(reminderTimer); reminderTimer = null; }
  document.removeEventListener('visibilitychange', onVisibilityForReminder);
}

/** 打开面板即视为「已看到提醒」：全部标记已读，清角标 / 文字提醒。
 *  与铃铛面板的「全部已读」同接口；铃铛角标由 ledger:notifications-changed 事件同步。
 *  不 await：标记失败也不影响开面板聊天。 */
/** 打开面板时把未读提醒**列出来给用户看**，再标记已读。
 *  这是「站内提醒并入 AI 助手」的落点：光在悬浮球上挂角标 / 文字不够 ——
 *  用户点开助手得看到提醒**内容**（标题 / 正文 / 时间），否则就是「有提醒却看不到」。
 *  提醒区 #ai-reminders 是面板里独立于 #ai-messages 的一块，renderMount 不会冲掉它。
 *
 *  顺序：先取未读列表 → 渲染 → 再标记已读（先标记再取就空了）。标记失败不影响查看。
 *  没有 #ai-reminders（全屏页没这块）或没有未读 ⇒ 静默跳过。 */
function showRemindersInPanel() {
  const box = panelEl ? panelEl.querySelector('#ai-reminders') : null;
  if (!box) return;
  if (!moduleEnabled('todo') || !reminderState.count) {
    box.style.display = 'none';
    return;
  }
  API.todoNotifications({ unread_only: true, limit: 20 }).then((list) => {
    const items = (list || []).filter(n => n && n.title);
    if (!items.length) { box.style.display = 'none'; return; }
    box.innerHTML =
      '<div class="ai-reminders-h"><span>待办提醒 · ' + items.length + ' 条未读</span>' +
      '<button class="ai-reminders-x" id="ai-reminders-x" title="收起"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="14" height="14"><path d="M18 6L6 18M6 6l12 12"/></svg></button></div>' +
      '<div class="ai-reminders-list">' +
      items.map(n =>
        '<div class="ai-reminder-item">' +
        '<div class="ai-reminder-title">' + escapeHtml(n.title) + '</div>' +
        (n.body ? '<div class="ai-reminder-body">' + escapeHtml(n.body) + '</div>' : '') +
        '<div class="ai-reminder-time">' + (n.createdAt ? fmtDateTime(n.createdAt) : '') + '</div>' +
        '</div>'
      ).join('') +
      '</div>';
    box.style.display = '';
    const x = box.querySelector('#ai-reminders-x');
    if (x) x.addEventListener('click', () => { box.style.display = 'none'; });
    /* 看过了 ⇒ 全部标记已读，清角标 / 文字提醒（与铃铛同源，事件同步） */
    API.markAllTodoNotificationsRead().then(() => {
      reminderState = { count: 0, title: '' };
      applyFabReminder();
      try { window.dispatchEvent(new CustomEvent('ledger:notifications-changed', { detail: { count: 0 } })); } catch {}
    }).catch(() => { /* 静默：标记失败不影响查看 */ });
  }).catch(() => { box.style.display = 'none'; /* 静默 */ });
}

function getSavedPos() {
  try {
    const s = localStorage.getItem(FAB_POS_KEY);
    if (s) {
      const pos = JSON.parse(s);
      // 校验位置在视口内，否则丢弃（窗口缩小后旧位置可能越界）
      /* 🚨 边界要按**当前球尺寸**减，不能只判左上角在视口内：滑轨上限 200px
         之后，一个 64px 时代存的「贴右下角」位置会把大半只球顶到视口外面。
         越界就丢掉这份存档（回到 CSS 默认的 right/bottom），窗口缩小同理。 */
      const lx = Math.max(0, window.innerWidth - getAssistantSizePx());
      const ly = Math.max(0, window.innerHeight - getAssistantSizePx());
      if (pos && typeof pos.x === 'number' && typeof pos.y === 'number'
          && pos.x > 0 && pos.y > 0 && pos.x <= lx && pos.y <= ly) {
        return pos;
      }
      localStorage.removeItem(FAB_POS_KEY);
    }
  } catch {}
  return null;
}

function savePos(pos) {
  try { localStorage.setItem(FAB_POS_KEY, JSON.stringify(pos)); } catch {}
}

/**
 * 悬浮球的盒子尺寸与内容尺寸 —— 按「助手大小」滑轨的像素值算（见 ai-mascots.js）。
 * 🚨 两者必须一起改：只改内容尺寸，拖到大像素时 svg / 画布会溢出圆底；
 *    只改盒子，图形会缩在中间留一圈白边。
 */
function fabMetrics(id) {
  const mascot = isMascot(id);
  const boxPx = getAssistantSizePx();
  return { mascot, boxPx, innerPx: fabInnerPx(boxPx) };
}

/** 拖动滑轨时的**轻量**跟手：只改盒子与内部图形的尺寸，不重建 DOM。
 *  🚨 这里绝对不能调 refreshAiAppearance()：它会把悬浮球的 innerHTML 重写一遍，
 *  每拖一格就新建一个 WebGL 上下文，滑一次就能把浏览器的上下文上限顶爆（后面
 *  那些画布会一个个变白）。收手（change）时才走那次重画，把画布按新分辨率重建。
 *  🚨 也只改 CSS 尺寸、不改 canvas 的 width/height 属性：属性一改，绘图缓冲被重置，
 *  而 renderer 还按旧尺寸渲染 —— 拖动过程中会闪一下白。CSS 放大只是略糊，
 *  松手就按新像素重画，视觉上更稳。 */
export function previewFabSize(px) {
  if (!fabEl) return;
  const ip = fabInnerPx(px);
  fabEl.style.width = px + 'px';
  fabEl.style.height = px + 'px';
  const inner = fabEl.firstElementChild;
  if (inner) {
    inner.style.width = ip + 'px';
    inner.style.height = ip + 'px';
  }
}

function createFab() {
  if (fabEl) return;
  const root = $('#ai-fab-root');
  if (!root) return;
  const savedPos = getSavedPos();
  const hasSavedPos = !!savedPos;
  const apId = getActiveAppearanceId();
  const { mascot, boxPx, innerPx } = fabMetrics(apId);
  /* 吉祥物：透明底（3D 画布自带边缘）；经典图标：accent 渐变底 + 白图标。
     盒子尺寸走内联 style，因为尺寸是用户偏好、在 CSS 里没有常量可写。 */
  root.innerHTML =
    '<button class="ai-fab' + (mascot ? ' ai-fab--mascot' : '') + '" id="ai-fab" title="AI 助手"'
    + ' aria-label="AI 助手" style="width:' + boxPx + 'px;height:' + boxPx + 'px">' +
    renderAppearance(apId, innerPx) +
    '</button>';
  fabEl = $('#ai-fab');
  if (mascot) initMascot3D(root);
  ensureFabDecor();          // 站内提醒角标 + 文字提醒（见上方 reminder 段）
  // 只有用户拖动过才用 left/top 覆盖 CSS 默认的 right/bottom
  if (hasSavedPos) {
    fabEl.style.left = savedPos.x + 'px';
    fabEl.style.top = savedPos.y + 'px';
    fabEl.style.right = 'auto';
    fabEl.style.bottom = 'auto';
  }

  let dragging = false;
  let dragStart = null;
  let pointerDownPos = null;
  let activePointerId = null;

  /* 用 Pointer Events 统一鼠标 / 触摸 / 手写笔。
     移动端触摸不会产生 mousedown/mousemove，旧的鼠标实现导致拖不动。 */
  fabEl.addEventListener('pointerdown', (e) => {
    const rect = fabEl.getBoundingClientRect();
    pointerDownPos = { x: e.clientX, y: e.clientY };
    dragStart = { x: e.clientX - rect.left, y: e.clientY - rect.top };
    activePointerId = e.pointerId;
    /* 捕获指针，确保拖动中即使移出按钮也能收到 move/up */
    try { fabEl.setPointerCapture(e.pointerId); } catch {}
  });

  fabEl.addEventListener('pointermove', (e) => {
    if (!dragStart || !pointerDownPos || e.pointerId !== activePointerId) return;
    const dx = Math.abs(e.clientX - pointerDownPos.x);
    const dy = Math.abs(e.clientY - pointerDownPos.y);
    if (dx > 4 || dy > 4) dragging = true;
    if (dragging) {
      /* 🚨 边界用球的**实测尺寸**（offsetWidth 反映当前 CSS 尺寸，滑轨拖动中
         刚改过的也准），不能写死 64 —— 球调到 200px 时按 64 算会把它拖出视口
         右下一大截，再也拖不回来。 */
      const bw = fabEl.offsetWidth || 64, bh = fabEl.offsetHeight || 64;
      const newX = Math.max(0, Math.min(window.innerWidth - bw, e.clientX - dragStart.x));
      const newY = Math.max(0, Math.min(window.innerHeight - bh, e.clientY - dragStart.y));
      fabEl.style.left = newX + 'px';
      fabEl.style.top = newY + 'px';
      fabEl.style.right = 'auto';
      fabEl.style.bottom = 'auto';
    }
  });

  fabEl.addEventListener('pointerup', (e) => {
    if (e.pointerId !== activePointerId) return;
    if (dragging) {
      savePos({ x: parseInt(fabEl.style.left), y: parseInt(fabEl.style.top) });
    } else if (pointerDownPos) {
      togglePanel();
    }
    try { fabEl.releasePointerCapture(e.pointerId); } catch {}
    dragging = false;
    dragStart = null;
    pointerDownPos = null;
    activePointerId = null;
  });
}

/* ============================================================
 * 八、聊天面板（控制器的一个挂载点）
 * ============================================================ */

function isPanelOpen() {
  return !!(panelEl && panelEl.style.display !== 'none');
}

/* 移动端断点，与 CSS 的 @media(max-width:680px) 同口径。
   用 matchMedia 而非 innerWidth：窗口拖拽跨过断点时 CSS 已切、
   JS 也要同步切，innerWidth 只在点击那一刻读一次会滞后。 */
function isMobileViewport() {
  return !!(window.matchMedia && window.matchMedia('(max-width: 680px)').matches);
}

/** 会话超时自动新开（2026-10-26）：点 AI 图标打开前判一次 —— 当前会话的最后活动
 *  距今超过阈值 ⇒ 主动 newSession()，用户看到的是一条新对话而不是接着旧会话。
 *  · 只在「打开」时判（关闭 / 已在全屏页再点返回 不触发）。
 *  · 不影响待办提醒：showRemindersInPanel 照常在 openPanel 里跑，两件事独立。
 *  · 设置在「设置 · AI 助手 → 高级设置」里：aiAutoNewSession（默认开）+ aiAutoNewSessionMins（默认 60）。 */
function maybeAutoNewSession() {
  const s = (DB && DB.settings) || {};
  if (s.aiAutoNewSession === false) return;          // 显式关
  const mins = s.aiAutoNewSessionMins != null ? s.aiAutoNewSessionMins : 60;
  if (!mins || mins <= 0) return;
  if (!state.conversationId || !state.convUpdatedAt) return;
  let ageMs;
  try { ageMs = Date.now() - new Date(state.convUpdatedAt).getTime(); } catch { return; }
  if (isNaN(ageMs)) return;
  if (ageMs >= mins * 60 * 1000) newSession();
}

function togglePanel() {
  /* 移动端：点悬浮球直接进全屏聊天页（#/ai_chat），不开弹窗。
     弹窗在移动端虽已 inset:0 全屏，但它是浮在 #ai-fab-root 里的覆盖层 ——
     没有路由、没有返回键语义，用户进得去出不来。全屏页有 #ai-chat-back
     返回键、有路由历史，才是移动端正确的入口（2026-10-24 用户要求）。
     已在全屏页时再点悬浮球 ⇒ 回到进全屏前的视图（与全屏页里的返回键同逻辑）。 */
  if (isMobileViewport()) {
    if (currentView === 'ai_chat') {
      backFromFullscreen();
    } else {
      maybeAutoNewSession();
      goToFullscreen();
    }
    return;
  }
  if (isPanelOpen()) closePanel();
  else { maybeAutoNewSession(); openPanel(); }
}

/** 进全屏聊天页：记住「从哪来」，再导航过去。
 *  与弹窗头部 #ai-fullscreen 按钮完全同逻辑，抽出来避免两处各写一份漂移。 */
function goToFullscreen() {
  try { sessionStorage.setItem(FULLSCREEN_RETURN_KEY, currentView || 'dashboard'); } catch {}
  navTo('ai_chat');
}

/** 从全屏聊天页返回：回到进全屏前的视图。
 *  读不到就回总览 —— 与 views/ai-chat.js 的 returnView() 同口径。 */
async function backFromFullscreen() {
  let v = 'dashboard';
  try {
    const saved = sessionStorage.getItem(FULLSCREEN_RETURN_KEY);
    if (saved && saved !== 'ai_chat') v = saved;
  } catch {}
  await navTo(v);
}

function openPanel() {
  if (!panelEl) createPanel();
  if (!panelEl) return;
  panelEl.style.display = 'flex';
  /* 打开 AI 助手时把未读提醒**列在面板里给用户看**，看完再标记已读。
     不 await —— 取 / 标记失败也不影响开面板聊天。 */
  showRemindersInPanel();
  /* 复用同一次创建的面板时（关闭再打开）这里再套一次：窗口可能在这期间变小了，
     记下的尺寸要按当前视口重新夹一遍。 */
  applyPanelSize();
  applyPanelPos();
  renderMount(panelMount);
  setTimeout(() => {
    const input = panelEl.querySelector('#ai-input');
    if (input) input.focus();
  }, 100);

  /* 面板刚开、又还没有会话，且用户不是主动开的「新对话」⇒ 载入最近一个会话。
   * 这条是**兜底**（老用户没存过 id / 换了设备）；正常路径是启动时
   * restoreActiveConversation() 已经把会话恢复好了。 */
  if (!state.conversationId && !state.drafting && !state.suppressAutoLoad && !state.loading) {
    loadMostRecent();
  }
}

function closePanel() {
  if (panelEl) panelEl.style.display = 'none';
}

/** 没记住会话时，退回「最近一个会话」。失败置 state.error（不静默）。 */
async function loadMostRecent() {
  state.loading = true;
  notify();
  try {
    const list = await listSessions();
    if (list.length) {
      await openSession(list[0].id);
    } else {
      state.loading = false;
      notify();
    }
  } catch (err) {
    state.loading = false;
    state.error = { kind: 'restore', message: '会话列表读取失败：' + (err.message || err) };
    notify();
    handleError(err);
  }
}

/* ------------------------------------------------------------
 * 面板自定义尺寸（2026-10-24）：桌面端拖**左上角 / 上边 / 左边**把手改宽高。
 * ------------------------------------------------------------
 * 为什么把手只在左上：面板是**贴在视口右下角**的覆盖层（CSS bottom/right:20px），
 * 往右下方向根本没有可生长的空间 —— 那里放一个右下角把手会变成「拖了面板不动」
 * （尺寸被夹在 max-width/max-height 上），比没有把手更让人困惑。
 * 所以：往左上拖 = 变大，把手始终跟着指针走。
 *
 * 尺寸落 localStorage（全局偏好，随人走），开面板时套用；移动端不参与 ——
 * ≤680px 时 CSS 把面板改成 inset:0 全屏，尺寸由布局定，把手也不渲染显示。
 * ------------------------------------------------------------ */
const clampNum = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

/** 尺寸上下限：上限跟着视口走（与 CSS 的 max-width / max-height 同一口径）。 */
function panelSizeBounds() {
    return {
        minW: PANEL_MIN_W, minH: PANEL_MIN_H,
        maxW: Math.max(PANEL_MIN_W, window.innerWidth - PANEL_EDGE_MARGIN),
        maxH: Math.max(PANEL_MIN_H, window.innerHeight - PANEL_EDGE_MARGIN),
    };
}

function getSavedPanelSize() {
    try {
        const s = localStorage.getItem(PANEL_SIZE_KEY);
        if (!s) return null;
        const v = JSON.parse(s);
        /* 非数值 / 非正数一律当没存过（旧版本写坏的键、手改的键都别让界面变形） */
        if (v && typeof v.w === 'number' && typeof v.h === 'number' && v.w > 0 && v.h > 0) return v;
        localStorage.removeItem(PANEL_SIZE_KEY);
    } catch {}
    return null;
}

function savePanelSize(w, h) {
    try { localStorage.setItem(PANEL_SIZE_KEY, JSON.stringify({ w: Math.round(w), h: Math.round(h) })); } catch {}
}

/** 开面板时套用记下的尺寸。没存过就**清掉内联宽高**，退回 CSS 的默认 400×600 ——
 *  这样「用户从没调过」与「调过又清掉」都落在同一份默认值上，不会残留上一次的内联值。 */
function applyPanelSize() {
    if (!panelEl) return;
    /* 移动端面板是 inset:0 的**全屏**覆盖层，尺寸交给布局 —— 这里必须把内联宽高清掉：
       内联样式优先级高于 CSS，留着上一次桌面端调过的 400/600，全屏规则会**静默失效**
       （手机上看就是一个 400px 宽的浮窗，而不是整屏）。 */
    if (isMobileViewport()) { panelEl.style.width = ''; panelEl.style.height = ''; return; }
    const s = getSavedPanelSize();
    if (!s) { panelEl.style.width = ''; panelEl.style.height = ''; return; }
    const b = panelSizeBounds();
    panelEl.style.width = clampNum(s.w, b.minW, b.maxW) + 'px';
    panelEl.style.height = clampNum(s.h, b.minH, b.maxH) + 'px';
}

/* ------------------------------------------------------------
 * 面板自定义位置（2026-10-25）：桌面端拖**面板头部**移动整个面板。
 * ------------------------------------------------------------
 * 与悬浮球拖动同理：Pointer Events + setPointerCapture，位置存 localStorage。
 * 拖动把手是 .ai-panel-header，但头部里的按钮（关闭 / 新对话 / 全屏 / 设置 / 图标）
 * 不该触发拖动 —— pointerdown 时用 e.target.closest('button') 排除。
 *
 * 位置落 localStorage（全局偏好），开面板时套用；移动端不参与 ——
 * ≤680px 时面板是 inset:0 全屏，位置由布局定。
 * ------------------------------------------------------------ */

function getSavedPanelPos() {
    try {
        const s = localStorage.getItem(PANEL_POS_KEY);
        if (!s) return null;
        const v = JSON.parse(s);
        if (v && typeof v.x === 'number' && typeof v.y === 'number' && v.x >= 0 && v.y >= 0) return v;
        localStorage.removeItem(PANEL_POS_KEY);
    } catch {}
    return null;
}

function savePanelPos(x, y) {
    try { localStorage.setItem(PANEL_POS_KEY, JSON.stringify({ x: Math.round(x), y: Math.round(y) })); } catch {}
}

/** 开面板时套用记下的位置。没存过就**清掉内联 left/top**，退回 CSS 默认的 right/bottom。 */
function applyPanelPos() {
    if (!panelEl) return;
    /* 移动端面板是 inset:0 全屏，位置交给布局 —— 清掉内联 left/top/right/bottom，
       否则内联样式优先级高于 CSS，全屏规则会静默失效。 */
    if (isMobileViewport()) {
        panelEl.style.left = ''; panelEl.style.top = '';
        panelEl.style.right = ''; panelEl.style.bottom = '';
        return;
    }
    const p = getSavedPanelPos();
    if (!p) {
        /* 没存过位置 ⇒ 清掉内联定位，退回 CSS 的 right:20px / bottom:20px */
        panelEl.style.left = ''; panelEl.style.top = '';
        panelEl.style.right = ''; panelEl.style.bottom = '';
        return;
    }
    /* 按当前面板尺寸与视口夹取，防止窗口缩小后面板跑到视口外 */
    const bw = panelEl.offsetWidth || 400, bh = panelEl.offsetHeight || 600;
    const x = clampNum(p.x, 0, Math.max(0, window.innerWidth - bw));
    const y = clampNum(p.y, 0, Math.max(0, window.innerHeight - bh));
    panelEl.style.left = x + 'px';
    panelEl.style.top = y + 'px';
    panelEl.style.right = 'auto';
    panelEl.style.bottom = 'auto';
}

/** 拖面板头部移动整个面板。用 Pointer Events + setPointerCapture（与悬浮球 / 把手同一套）。 */
function bindPanelDrag(panel) {
    const header = panel.querySelector('.ai-panel-header');
    if (!header) return;
    let drag = null;
    header.addEventListener('pointerdown', (e) => {
        /* 头部里的按钮不触发拖动（关闭 / 新对话 / 全屏 / 设置 / 图标选择器） */
        if (e.target.closest('button')) return;
        if (isMobileViewport()) return;       // 移动端面板全屏，拖动无意义
        const rect = panel.getBoundingClientRect();
        drag = {
            id: e.pointerId,
            offsetX: e.clientX - rect.left,   // 指针相对面板左上角的偏移
            offsetY: e.clientY - rect.top,
            downX: e.clientX,                  // 用于判断「拖动 vs 点击」
            downY: e.clientY,
            moved: false,
        };
        try { header.setPointerCapture(e.pointerId); } catch {}
    });
    header.addEventListener('pointermove', (e) => {
        if (!drag || e.pointerId !== drag.id) return;
        const dx = Math.abs(e.clientX - drag.downX);
        const dy = Math.abs(e.clientY - drag.downY);
        if (dx > 4 || dy > 4) drag.moved = true;
        if (!drag.moved) return;
        const bw = panel.offsetWidth || 400, bh = panel.offsetHeight || 600;
        const x = clampNum(e.clientX - drag.offsetX, 0, Math.max(0, window.innerWidth - bw));
        const y = clampNum(e.clientY - drag.offsetY, 0, Math.max(0, window.innerHeight - bh));
        panel.style.left = x + 'px';
        panel.style.top = y + 'px';
        panel.style.right = 'auto';
        panel.style.bottom = 'auto';
        panel.classList.add('is-dragging');
    });
    const endDrag = (e) => {
        if (!drag || e.pointerId !== drag.id) return;
        if (drag.moved) {
            savePanelPos(parseFloat(panel.style.left) || 0, parseFloat(panel.style.top) || 0);
        }
        panel.classList.remove('is-dragging');
        try { header.releasePointerCapture(e.pointerId); } catch {}
        drag = null;
    };
    header.addEventListener('pointerup', endDrag);
    header.addEventListener('pointercancel', endDrag);
}

/** 装把手（八方向）。用 Pointer Events + setPointerCapture（与悬浮球拖动同一套）：
 *  不捕获的话指针一移出那 16px 的小把手，pointermove/pointerup 就收不到了。
 *
 *  八个方向：n（上）/ s（下）/ w（左）/ e（右）/ + 四个角。
 *  · w / n 方向：拖动侧的**对边**不动 —— 要同步改 left / top，否则面板会往
 *    错误的方向长（面板被移动到屏幕中间后，只改宽高、不改 left/top 会让它
 *    始终往右下扩张，而不是往拖动的方向扩张）。
 *  · e / s 方向：左 / 上不动，只改宽 / 高。
 *  开始拖动时先把面板从 right/bottom 锚定切换成 left/top 定位（读 getBoundingClientRect），
 *  这样不管面板在默认位置还是被拖动过，resize 逻辑都统一。 */
function bindPanelResize(panel) {
    let drag = null;
    const onDown = (axes) => (e) => {
        if (isMobileViewport()) return;      // 移动端面板是全屏，尺寸由 CSS inset:0 定
        const rect = panel.getBoundingClientRect();
        /* 统一切到 left/top 定位：否则 right/bottom 锚定时改 width 会让面板
           往左长（right 不动），与 e / s 方向的预期相反。 */
        panel.style.left = rect.left + 'px';
        panel.style.top = rect.top + 'px';
        panel.style.right = 'auto';
        panel.style.bottom = 'auto';
        drag = {
            id: e.pointerId,
            x: e.clientX, y: e.clientY,     // 指针起始位置
            w: rect.width, h: rect.height,   // 面板起始尺寸
            left: rect.left, top: rect.top,  // 面板起始位置
            axes,
        };
        try { e.currentTarget.setPointerCapture(e.pointerId); } catch {}
        panel.classList.add('is-resizing');
        e.preventDefault();                  // 别让拖动变成选中文字
        e.stopPropagation();
    };
    const onMove = (e) => {
        if (!drag || e.pointerId !== drag.id) return;
        const b = panelSizeBounds();
        const dx = e.clientX - drag.x;
        const dy = e.clientY - drag.y;
        let w = drag.w, h = drag.h, left = drag.left, top = drag.top;
        const hasW = drag.axes.indexOf('w') >= 0;
        const hasN = drag.axes.indexOf('n') >= 0;
        const hasE = drag.axes.indexOf('e') >= 0;
        const hasS = drag.axes.indexOf('s') >= 0;
        if (hasW) { w = drag.w - dx; left = drag.left + dx; }   // 往左拖 ⇒ 变宽，左边跟着指针
        if (hasN) { h = drag.h - dy; top = drag.top + dy; }     // 往上拖 ⇒ 变高，上边跟着指针
        if (hasE) { w = drag.w + dx; }                          // 往右拖 ⇒ 变宽，左边不动
        if (hasS) { h = drag.h + dy; }                          // 往下拖 ⇒ 变高，上边不动
        /* 夹取尺寸到上下限 */
        w = clampNum(w, b.minW, b.maxW);
        h = clampNum(h, b.minH, b.maxH);
        /* w / n 方向夹取后要回补 left / top，防止面板超出视口 */
        if (hasW) left = Math.max(0, drag.left + (drag.w - w));
        if (hasN) top  = Math.max(0, drag.top + (drag.h - h));
        panel.style.width = w + 'px';
        panel.style.height = h + 'px';
        panel.style.left = left + 'px';
        panel.style.top = top + 'px';
    };
    const onUp = (e) => {
        if (!drag || e.pointerId !== drag.id) return;
        panel.classList.remove('is-resizing');
        try { e.currentTarget.releasePointerCapture(e.pointerId); } catch {}
        const rect = panel.getBoundingClientRect();
        savePanelSize(rect.width, rect.height);
        savePanelPos(rect.left, rect.top);   // resize 也会改位置，一并存
        drag = null;
    };
    [
        [panel.querySelector('#ai-panel-rs-nw'), ['n', 'w']],   // 左上角
        [panel.querySelector('#ai-panel-rs-n') , ['n']],          // 上边
        [panel.querySelector('#ai-panel-rs-ne'), ['n', 'e']],   // 右上角
        [panel.querySelector('#ai-panel-rs-w') , ['w']],          // 左边
        [panel.querySelector('#ai-panel-rs-e') , ['e']],          // 右边
        [panel.querySelector('#ai-panel-rs-sw'), ['s', 'w']],   // 左下角
        [panel.querySelector('#ai-panel-rs-s') , ['s']],          // 下边
        [panel.querySelector('#ai-panel-rs-se'), ['s', 'e']],   // 右下角
    ].forEach(([el, axes]) => {
        if (!el) return;
        el.addEventListener('pointerdown', onDown(axes));
        el.addEventListener('pointermove', onMove);
        el.addEventListener('pointerup', onUp);
        el.addEventListener('pointercancel', onUp);
    });
}

/** 跨断点时把面板尺寸同步一遍：进移动端要清内联宽高（否则盖过 inset:0 全屏），
 *  回桌面端再把用户记下的尺寸套回来。
 *  只注册一次（createPanel 可能因面板被销毁而重跑；重复注册会攒下一堆闭包）。 */
let panelBreakpointBound = false;
function bindPanelBreakpoint() {
    if (panelBreakpointBound || !window.matchMedia) return;
    panelBreakpointBound = true;
    const mq = window.matchMedia('(max-width: 680px)');
    const sync = () => { if (panelEl) { applyPanelSize(); applyPanelPos(); } };
    if (mq.addEventListener) mq.addEventListener('change', sync);
    else if (mq.addListener) mq.addListener(sync);   // 老 Safari 只有 addListener
}

/* 面板里的消息区 / 输入区就是控制器的一个挂载点。 */
let panelMount = null;

function createPanel() {
  const root = $('#ai-fab-root');
  if (!root) return;
  const panelDiv = document.createElement('div');
  panelDiv.className = 'ai-panel';
  panelDiv.innerHTML =
    '<div class="ai-panel-header">' +
    '<div class="ai-panel-title">AI 助手</div>' +
    '<div class="ai-panel-actions">' +
    '<button class="ai-icon-btn" id="ai-icon-picker" title="切换图标"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="16" height="16"><circle cx="12" cy="12" r="9"/><path d="M8 14s1.5 2 4 2 4-2 4-2"/><circle cx="9" cy="9" r="1" fill="currentColor"/><circle cx="15" cy="9" r="1" fill="currentColor"/></svg></button>' +
    '<button class="ai-icon-btn" id="ai-new-chat" title="新对话"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="16" height="16"><path d="M12 5v14M5 12h14"/></svg></button>' +
    /* 全屏：把当前会话交给 #/ai_chat 全屏页继续聊。按钮在这里而不在视图里，
       是为了让「从弹窗放大」这一步不依赖任何视图模块（视图还没加载也能点）。 */
    '<button class="ai-icon-btn" id="ai-fullscreen" title="全屏"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="16" height="16"><path d="M8 3H5a2 2 0 0 0-2 2v3M16 3h3a2 2 0 0 1 2 2v3M8 21H5a2 2 0 0 1-2-2v-3M16 21h3a2 2 0 0 0 2-2v-3"/></svg></button>' +
    '<button class="ai-icon-btn" id="ai-settings" title="AI 设置"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="16" height="16"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg></button>' +
    '<button class="ai-icon-btn" id="ai-close" title="关闭"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="16" height="16"><path d="M18 6L6 18M6 6l12 12"/></svg></button>' +
    '</div></div>' +
    '<div class="ai-icon-picker-popup" id="ai-icon-picker-popup" style="display:none"></div>' +
    /* 站内提醒区：打开面板时有未读提醒就列在这里（标题 / 正文 / 时间），
       独立于 #ai-messages —— 后者由 renderMount 重写，这里由 showRemindersInPanel 单独管。 */
    '<div class="ai-reminders" id="ai-reminders" style="display:none"></div>' +
    '<div class="ai-messages" id="ai-messages"></div>' +
    '<div class="ai-input-area">' +
    '<textarea class="ai-input" id="ai-input" placeholder="输入消息，Enter 发送，Shift+Enter 换行…" rows="1"></textarea>' +
    '<button class="ai-mic-btn" id="ai-mic" title="语音输入">' + MIC_ICON + '</button>' +
    '<button class="ai-send-btn" id="ai-send" title="发送"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="18" height="18"><path d="M22 2L11 13M22 2l-7 20-4-9-9-4z"/></svg></button>' +
    '</div>' +
    /* 拖拽改尺寸的八个把手（四边 + 四角）。面板可拖动到任意位置后全方向都可调整。 */
    '<div class="ai-panel-rs ai-panel-rs-nw" id="ai-panel-rs-nw" title="拖动调整窗口大小"></div>' +
    '<div class="ai-panel-rs ai-panel-rs-n"  id="ai-panel-rs-n"></div>' +
    '<div class="ai-panel-rs ai-panel-rs-ne" id="ai-panel-rs-ne"></div>' +
    '<div class="ai-panel-rs ai-panel-rs-w"  id="ai-panel-rs-w"></div>' +
    '<div class="ai-panel-rs ai-panel-rs-e"  id="ai-panel-rs-e"></div>' +
    '<div class="ai-panel-rs ai-panel-rs-sw" id="ai-panel-rs-sw"></div>' +
    '<div class="ai-panel-rs ai-panel-rs-s"  id="ai-panel-rs-s"></div>' +
    '<div class="ai-panel-rs ai-panel-rs-se" id="ai-panel-rs-se"></div>';
  root.appendChild(panelDiv);
  panelEl = panelDiv;
  bindPanelResize(panelDiv);   // 先把把手接上，再套用记下的尺寸（首帧就是用户调过的大小）
  bindPanelDrag(panelDiv);      // 头部拖动移动面板（与把手同一套 Pointer Events）
  bindPanelBreakpoint();
  applyPanelSize();
  applyPanelPos();

  panelEl.querySelector('#ai-close').addEventListener('click', closePanel);
  panelEl.querySelector('#ai-new-chat').addEventListener('click', () => newSession());
  panelEl.querySelector('#ai-fullscreen').addEventListener('click', () => {
    closePanel();                 // 进全屏页前收起弹窗，避免一屏两个聊天界面
    goToFullscreen();
  });
  panelEl.querySelector('#ai-settings').addEventListener('click', async () => {
    closePanel();
    /* ⚠️ 必须用 navTo（改内存状态 + 重绘 + 写规范 hash）。
       AI 助手设置已从设置中心移到模块管理的齿轮弹窗（2026-10-25），
       这里导航到模块管理标签，用户可点 AI 助手模块卡上的齿轮进设置。 */
    await navTo('settings', { tab: 'modules' });
  });
  // 图标样式选择器
  panelEl.querySelector('#ai-icon-picker').addEventListener('click', (e) => {
    e.stopPropagation();
    toggleIconPicker();
  });

  /* 把面板挂成控制器的一个挂载点：消息渲染、输入行为、发送/停止按钮
     全都走与全屏页**同一份**代码。 */
  panelMount = {
    messagesEl: panelEl.querySelector('#ai-messages'),
    inputEl: panelEl.querySelector('#ai-input'),
    sendBtnEl: panelEl.querySelector('#ai-send'),
    micBtnEl: panelEl.querySelector('#ai-mic'),
  };
  mountPanel();
}

/* 面板是动态创建 / 销毁的，所以单独记一个「当前面板挂载点的 detach」。 */
let detachPanelMount = null;

function mountPanel() {
  if (detachPanelMount) detachPanelMount();
  detachPanelMount = attach(panelMount);
}

function unmountPanel() {
  if (detachPanelMount) { detachPanelMount(); detachPanelMount = null; }
  panelMount = null;
}

/* ---------- 图标样式选择器 ---------- */

async function toggleIconPicker() {
  const popup = panelEl.querySelector('#ai-icon-picker-popup');
  if (!popup) return;
  if (popup.style.display !== 'none') {
    popup.style.display = 'none';
    return;
  }
  /* 先显示再等：弹出动画不被下面那个 await 卡住，而且等待期间再点一次能立刻收起。 */
  popup.style.display = '';
  popup.innerHTML = '<div class="ai-icon-picker-grid">'
    + '<span class="muted small">载入形象…</span></div>';
  /* 六只形象的代码**到这里才下载**（首屏只下了选中的那只）。 */
  await loadAllAppearances();
  if (popup.style.display === 'none') return;   // 等待期间被收起了
  const currentId = getActiveAppearanceId();
  const list = getAppearances();
  popup.innerHTML = '<div class="ai-icon-picker-grid">' +
    list.map(s => {
      const active = s.id === currentId ? ' active' : '';
      const mascotCls = s.kind === 'mascot' ? ' ai-icon-option--mascot' : '';
      const preview = renderAppearance(s.id, s.kind === 'mascot' ? 48 : 28);
      return '<button class="ai-icon-option' + active + mascotCls + '" data-icon-id="' + s.id + '" title="' + s.label + '">' +
        preview + '<span class="ai-icon-option-label">' + s.label + '</span>' +
        '</button>';
    }).join('') +
    '</div>';
  initMascot3D(popup);
  popup.querySelectorAll('.ai-icon-option').forEach(btn => {
    btn.addEventListener('click', () => {
      const id = btn.dataset.iconId;
      setActiveAppearance(id);
      popup.style.display = 'none';
      rebuildFabIcon();
    });
  });
}

function rebuildFabIcon() {
  if (!fabEl) return;
  const id = getActiveAppearanceId();
  const { mascot, boxPx, innerPx } = fabMetrics(id);
  fabEl.classList.toggle('ai-fab--mascot', mascot);
  /* 尺寸也在这里同步：换形象 ≠ 换大小，但「助手大小」同样是就地刷新（refreshAiAppearance） */
  fabEl.style.width = boxPx + 'px';
  fabEl.style.height = boxPx + 'px';
  fabEl.innerHTML = renderAppearance(id, innerPx);
  if (mascot) initMascot3D(fabEl);
  ensureFabDecor();          // 换形象重写了 innerHTML，把角标 / 文字提醒补回来
}

/* ============================================================
 * 九、对外 API
 * ============================================================ */

const controller = {
  attach,
  detach: (host) => {
    if (!host || !host.messagesEl) return;
    for (const m of mounts) {
      if (m.messagesEl === host.messagesEl) { detachMount(m); return; }
    }
  },
  getState,
  subscribe,
  listSessions,
  refreshSessions,
  openSession,
  newSession,
  deleteSession,
  clearSessions,
  send,
  stop,
  retry,
  openPanel,
  closePanel,
  isPanelOpen,
};

/** 模块级**单例**：弹窗与全屏页拿到的是同一个对象、同一份状态。 */
export function getChatController() {
  return controller;
}

/** 形象切换后由设置页调用：重画悬浮球 + 重渲染消息（更新头像）。
 *  幂等、无网络 —— 纯本地偏好，存 localStorage（与悬浮球位置同口径）。 */
export function refreshAiAppearance() {
  rebuildFabIcon();
  renderAll();
}

/** 挂载到宿主容器：给元素就自动在里面找消息区 / 输入区；也可直接给 host 对象。
 *  返回 detach()。典型用法见 views/ai-chat.js 的适配层。 */
export function mountAiChat(hostOrEl) {
  const host = (hostOrEl && hostOrEl.nodeType === 1)
    ? {
        messagesEl: hostOrEl.querySelector('#ai-chat-messages, [data-ai-messages]'),
        inputEl: hostOrEl.querySelector('#ai-chat-input, [data-ai-input]'),
        sendBtnEl: hostOrEl.querySelector('#ai-chat-send, [data-ai-send]'),
      }
    : hostOrEl;
  return attach(host);
}

export function getAiChatState() { return getState(); }

export function newAiChatConversation() { return newSession(); }

export function loadAiConversation(id) { return openSession(id); }

export function openAiChat() { return openPanel(); }

/** 旧名保留：external 代码 / 老文档里用的是 openAiPanel()。 */
export function openAiPanel() { return openPanel(); }

/* ============================================================
 * 十、初始化 / 随模块开关与配置状态的启停
 * ------------------------------------------------------------
 * 用户报告（verifier §9b 实测报红）：在「设置 → 模块管理」里**热关停** AI 助手后，
 * 悬浮球照旧留在页面上 —— 而后端 MODULES 的 impact 文案承诺的是
 * 「悬浮 AI 图标与聊天面板消失」。
 *
 * 为什么早先没生效：initAiAssistant() 只在**启动时**判了一次 moduleEnabled，
 * 而模块开关是运行期的（PUT /api/modules 后 refreshMeta + reload，
 * 不会重跑 app.js 的启动流程）；destroyAiAssistant 虽然早就导出，却**没有任何调用点**。
 *
 * 现在补一个「按当前模块状态对齐 DOM」的收口：syncAiAssistant()。
 * 开着就保证有悬浮球、关了就保证 DOM 里没有 #ai-fab。
 *
 * 2026-10-27 起判据从一道变两道（都是「该不该有悬浮球」的硬条件）：
 *   ① moduleEnabled('ai_assistant') —— 与菜单 / 路由 guard 同源；
 *   ② aiConfigured —— 当前账本的 AI 框架**配好了没有**（后端
 *      GET /api/state.settings.aiConfigured 下发，判据与 POST /chat 的守卫
 *      同源：按框架各判各的）。没配就别把形象摆出来 —— 点开也只有一句
 *      「尚未配置」，对还没接 AI 的用户来说那个球只是噪音（用户需求）。
 *      两条判据都过 syncAiAssistant() 收口，所以「在设置里配好 / 清空
 *      凭据 + reload」之后球会跟着出现 / 消失，与模块开关同一条路。
 * ============================================================ */

/** 悬浮球是否已经渲染在 DOM 里。
 *
 *  判据刻意看 **DOM** 而不是内存变量（fabEl）：内存里的那个是「我们以为的」，
 *  DOM 才是用户看得见的。两者一旦分叉（例如上一次 createFab 时 #ai-fab-root
 *  还没进文档，或者浏览器把面板整块换掉），只有看 DOM 才判得准。 */
function fabMounted() {
  return !!$('#ai-fab');
}

/** 当前账本的 AI 框架配好了没（「该不该有悬浮球」的第二道判据）。
 *
 *  读 DB.settings.aiConfigured —— 后端 settings_out 下发，判据与 POST /chat
 *  的守卫同源（llm.is_configured → frameworks.is_configured，按框架各判各的）。
 *
 *  ⚠️ **不要**改拿 aiApiKeyConfigured 判：那只看 api_key 一个键，echo 框架
 *     （零配置自检）与 ACP 框架（看 WebSocket 端点）都会被错判成「未配置」。
 *     同理不要在这里复制判据逻辑 —— 两边各写一份迟早分叉。
 *
 *  DB 还没拉到（null / undefined）时按「未配置」处理（fail-closed）：
 *  宁可球晚一拍出现（loadState 完成后 sync 会补上），也不要给没配 AI 的
 *  用户闪一个随即消失的球。 */
function aiConfigured() {
  return !!(DB && DB.settings && DB.settings.aiConfigured);
}

/* 形象代码还在路上的那一段时间。
   🚨 没有它就会叠出第二个球：initAiAssistant 变异步之后，「启动路径」与
      「重绘前的 syncAiAssistant 钩子」会各调一次，两次都看到 fabMounted()==false
      （球还没建），于是各自 createFab() 一次 —— 页面右下角两个球，且不报任何错。
      有这个闸门，第二次直接返回，由第一次负责建球。 */
let fabBooting = false;

export async function initAiAssistant() {
  if (!isLoggedIn()) return;
  if (!moduleEnabled('ai_assistant')) return;
  if (!aiConfigured()) return;      // 没配框架：形象不出现（见上方分节注释）
  if (fabMounted()) return;        // 幂等：重复 init 不会叠出第二个悬浮球
  if (fabBooting) return;
  fabBooting = true;
  try {
    /* 先把**当前选中的那只**形象代码拉到手，再建球 —— 首屏只下载这一只。
       失败也照样往下走：球会画成 canvas 占位，3D 渲染器稍后会再试一次。 */
    await primeActiveAppearance();
  } catch { /* 形象加载失败不该拖住悬浮球：占位 + 渲染器重试 */ }
  fabBooting = false;
  if (!fabMounted()) createFab();
  /* 站内提醒角标 / 文字提醒：建好球就开始轮询未读数（60s 一次 + 回前台即刷）。 */
  startReminderTimer();

  /* 刷新恢复：**不 await** —— 启动路径不该为一次网络往返停在半路。
     失败会在 restoreActiveConversation 里显式报出来（toast + 面板提示条）。 */
  restoreActiveConversation().catch(err => {
    console.error('[ai] 刷新恢复异常', err);
    state.error = { kind: 'restore', message: (err && err.message) || String(err) };
    notify();
    toast('对话历史恢复失败：' + ((err && err.message) || err), 'error');
  });
}

export function destroyAiAssistant() {
  if (abortController) abortController.abort();
  abortController = null;
  stopReminderTimer();
  reminderState = { count: 0, title: '' };
  unmountPanel();
  mounts.clear();
  subscribers.clear();
  const root = $('#ai-fab-root');
  if (root) root.innerHTML = '';
  fabEl = null;
  panelEl = null;
  state.conversationId = null;
  state.convUpdatedAt = null;
  state.title = '';
  state.messages = [];
  state.sending = false;
  state.stage = '';
  state.think = '';
  state.error = null;
  state.loading = false;
  state.sessions = null;
  state.drafting = false;
  state.suppressAutoLoad = false;
  state.lastRestoreId = '';
  state.restoringId = '';
}

/**
 * 按当前模块与配置状态对齐 AI 助手的 DOM。**模块开关 / 配置变化之后调用它。**
 *
 * 它的存在是为了让「关停 = 真的不见了」有一个**幂等的单一出口**，
 * 而不是把 init / destroy 的判断散落到每个调用点上 —— 散着写，早晚会出现
 * 「关的时候忘了拆」「开的时候忘了建」，而两种都只表现为界面不对劲、不报错
 * （这次的 bug 就是后一种：destroy 一直躺在导出里，没人调）。
 *
 * 两道判据都在这里收口：
 *   moduleEnabled('ai_assistant') —— 与菜单过滤 / 路由 guard 同源；
 *   aiConfigured() —— 本账框架配好了没（见上）。
 * 各处若各判各的，就会冒出「菜单没了、悬浮球还在」这类半关停。
 */
export function syncAiAssistant() {
  if (!isLoggedIn()) { destroyAiAssistant(); return; }
  if (moduleEnabled('ai_assistant') && aiConfigured()) initAiAssistant();
  else destroyAiAssistant();
}

/* 把 syncAiAssistant 挂上「每次重绘前」的钩子。
 *
 * ⚠️ 必须在**模块作用域**注册，只注册一次。放进 initAiAssistant / syncAiAssistant
 *    里面注册，每调一次就会多挂一个钩子 —— 那种泄漏不报错，只是重绘越来越慢，
 *    而且同一个函数被跑 N 遍（这里幂等，所以只表现为浪费；换成有副作用的钩子就是 bug）。
 *
 * 为什么需要它：模块开关走 refreshMeta() + reload() → requestRender()，
 * 关停后必须在这一刻把悬浮球拆掉（verifier §9b：不拆就是「菜单没了、悬浮球还在」）。
 * 钩子注入而非 import，是为了不把 render-hook ↔ ai-assistant 连成环（见 render-hook.js）。 */
addPreRenderHook(syncAiAssistant);
