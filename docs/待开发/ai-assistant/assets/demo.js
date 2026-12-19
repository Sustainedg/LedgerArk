/* LedgerArk · AI 记账搭子 demo 交互
 *
 * 页面只声明 data-*，这里负责：
 *   1. 按 data-layout 渲染 5 种主界面结构；
 *   2. 注入对应动物 SVG，并驱动眨眼/呼吸/开心状态；
 *   3. 聊天、快捷记账、账本、预算进度等本地假数据交互。
 *
 * 所有金额都只存在浏览器内存里，刷新即复位；不请求任何后端。
 */
(function () {
  'use strict';

  const body = document.body;
  const app = document.getElementById('app');
  const preview = new URLSearchParams(location.search).has('preview');

  if (preview) body.classList.add('is-preview');

  const cfg = {
    name: body.dataset.name || '奶油',
    fullName: body.dataset.fullName || '奶油橘猫',
    animal: body.dataset.mascot || 'cat',
    emoji: body.dataset.emoji || '🐱',
    layout: body.dataset.layout || 'hero',
    spent: Number(body.dataset.initialSpent || body.dataset.spent || 86),
    budget: Number(body.dataset.initialBudget || body.dataset.budget || 200)
  };

  const CATEGORIES = {
    餐饮: { emoji: '🍜', note: '番茄牛腩饭' },
    交通: { emoji: '🚇', note: '地铁通勤' },
    咖啡: { emoji: '☕', note: '冰美式' },
    购物: { emoji: '🛍️', note: '日用品补给' },
    娱乐: { emoji: '🎮', note: '周末电影' },
    日用: { emoji: '🧻', note: '生活小物' }
  };

  const state = {
    spent: cfg.spent,
    budget: cfg.budget,
    tx: seedTransactions(cfg.spent),
    cat: '餐饮',
    listening: false,
    bubbleIndex: 0
  };

  /* ---------- 工具 ---------- */
  function money(n) {
    return '¥' + Number(n || 0).toFixed(2);
  }

  function compactMoney(n) {
    const v = Number(n || 0);
    return v % 1 === 0 ? '¥' + v : money(v);
  }

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function pct() {
    if (!state.budget) return 0;
    return Math.max(0, Math.min(100, Math.round((state.spent / state.budget) * 100)));
  }

  function seedTransactions(spent) {
    const parts = [0.42, 0.28, 0.12];
    const list = [];
    let acc = 0;
    const cats = ['餐饮', '咖啡', '交通'];
    const times = ['12:08', '09:40', '08:15', '昨天'];
    parts.forEach((p, i) => {
      const amount = Math.round(spent * p);
      acc += amount;
      const cat = cats[i];
      list.push({ cat, emoji: CATEGORIES[cat].emoji, amount, time: times[i], note: CATEGORIES[cat].note });
    });
    list.push({
      cat: '购物',
      emoji: CATEGORIES['购物'].emoji,
      amount: Math.max(0, Math.round(spent - acc)),
      time: times[3],
      note: CATEGORIES['购物'].note
    });
    return list;
  }

  function nowTime() {
    const d = new Date();
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  }

  function spentText() { return money(state.spent); }
  function leftText() { return money(Math.max(0, state.budget - state.spent)); }

  /* ---------- 外壳模板 ---------- */
  function statusbar() {
    return `
      <div class="statusbar" aria-hidden="true">
        <span>9:41</span>
        <span class="status-right">
          <span class="sig"><i></i><i></i><i></i><i></i></span>
          <span>5G</span>
          <span class="battery"></span>
        </span>
      </div>`;
  }

  function topbar() {
    return `
      <header class="topbar">
        <div class="brand">
          <div class="avatar" aria-hidden="true"><span>${cfg.emoji}</span></div>
          <div class="brand-text">
            <p class="hello">YOUR MONEY BUDDY</p>
            <h1 class="assistant-name">${escapeHtml(cfg.fullName)}<span class="tag">AI</span></h1>
          </div>
        </div>
        <div class="top-actions">
          <button class="icon-btn" type="button" data-action="notify" aria-label="查看提醒">🔔<span class="dot"></span></button>
          <button class="icon-btn" type="button" data-action="settings" aria-label="设置">⚙️</button>
        </div>
      </header>`;
  }

  function stage(compact) {
    const bubble = `今天已经花 <b>${spentText()}</b> 啦，预算还剩 <b>${leftText()}</b>。`;
    return `
      <section class="stage">
        <div class="stage-glow"></div>
        <div class="bubble" data-bubble>${bubble}</div>
        <div class="mascot-wrap" data-mascot aria-hidden="true"></div>
        <div class="stage-foot">
          <div class="today">
            <span>今日支出</span>
            <b><span data-spent>${spentText()}</span>${compact ? '' : `<small> / ${compactMoney(state.budget)}</small>`}</b>
          </div>
          <div class="ring" data-ring style="--pct:${pct()}"><span data-pct>${pct()}%</span></div>
        </div>
      </section>`;
  }

  function quickRow() {
    return `
      <div class="quick-row" role="group" aria-label="快捷操作">
        <button class="chip accent" type="button" data-action="record"><span class="emoji">✏️</span>记一笔</button>
        <button class="chip" type="button" data-action="today"><span class="emoji">💸</span>今天花了多少</button>
        <button class="chip" type="button" data-action="budget"><span class="emoji">🎯</span>预算还剩多少</button>
        <button class="chip" type="button" data-action="report"><span class="emoji">📊</span>看报表</button>
        <button class="chip" type="button" data-action="talk"><span class="emoji">💬</span>陪我聊聊</button>
      </div>`;
  }

  function chatCard(title, extraClass) {
    return `
      <section class="card chat-card ${extraClass || ''}">
        <div class="card-head"><span>${escapeHtml(title)}</span><span class="live">ONLINE</span></div>
        <div class="feed" id="feed" aria-live="polite"></div>
      </section>`;
  }

  function statsCard() {
    const bars = [34, 52, 44, 68, 58, 38, 88];
    return `
      <section class="stats-card">
        <div class="stats-main">
          <span class="label">TODAY · 今日支出</span>
          <div class="value" data-spent>${spentText()}</div>
          <div class="sub">预算 ${compactMoney(state.budget)} · 还剩 <b data-left>${leftText()}</b></div>
          <div class="stats-bars" aria-hidden="true">
            ${bars.map((h, i) => `<i style="--h:${h}%" class="${i === bars.length - 1 ? 'hot' : ''}"></i>`).join('')}
          </div>
        </div>
        <div class="ring big" data-ring style="--pct:${pct()}"><span data-pct>${pct()}%</span></div>
      </section>`;
  }

  function quickGrid() {
    return `
      <div class="quick-grid" role="group" aria-label="快捷入口">
        <button class="quick-tile" type="button" data-action="record">
          <span class="ico accent">✏️</span>
          <span>记一笔<small>说一句就能记</small></span>
        </button>
        <button class="quick-tile" type="button" data-action="chat">
          <span class="ico">💬</span>
          <span>聊聊天<small>今天心情如何</small></span>
        </button>
        <button class="quick-tile" type="button" data-action="report">
          <span class="ico">📊</span>
          <span>看报表<small>钱花在哪了</small></span>
        </button>
        <button class="quick-tile" type="button" data-action="budget">
          <span class="ico">🎯</span>
          <span>预算进度<small>还剩 ${leftText()}</small></span>
        </button>
      </div>`;
  }

  function recentCard() {
    const rows = state.tx.slice(0, 3).map(txRow).join('');
    return `
      <section class="card recent">
        <div class="recent-head"><span>最近流水</span><button type="button" data-action="ledger">全部 →</button></div>
        ${rows}
      </section>`;
  }

  function txRow(t) {
    return `
      <div class="tx-row">
        <span class="tx-ico" aria-hidden="true">${t.emoji}</span>
        <span class="tx-main"><b>${t.cat}</b><small>${t.note} · ${t.time}</small></span>
        <span class="tx-amount exp">-${money(t.amount)}</span>
      </div>`;
  }

  function recentTile() {
    return `
      <div class="tile wide tile-mini-recent">
        <div class="recent-head"><span>最近流水</span><button type="button" data-action="ledger">全部 →</button></div>
        ${state.tx.slice(0, 2).map(txRow).join('')}
      </div>`;
  }

  function bento() {
    return `
      <div class="bento">
        <div class="tile mascot-tile">
          <div class="bubble" data-bubble>今天想记点什么？</div>
          <div class="mascot-wrap" data-mascot aria-hidden="true"></div>
        </div>
        <div class="tile tile-money">
          <span class="tile-label">TODAY SPENT</span>
          <div class="big"><span data-spent>${spentText()}</span><small> / ${compactMoney(state.budget)}</small></div>
          <div class="foot"><span>预算已用</span><span class="ring" data-ring style="--pct:${pct()}"><span data-pct>${pct()}%</span></span></div>
        </div>
        <button class="tile tile-action" type="button" data-action="record">
          <span class="ico">✏️</span>
          <span><b>记一笔</b><small>一句话搞定</small></span>
        </button>
        <button class="tile tile-action" type="button" data-action="chat">
          <span class="ico">💬</span>
          <span><b>聊聊天</b><small>${cfg.name}在听</small></span>
        </button>
        <div class="tile wide tile-chat">
          <div class="card-head"><span>和 ${escapeHtml(cfg.name)} 的对话</span><span class="live">AI</span></div>
          <div class="feed" id="feed" aria-live="polite"></div>
        </div>
        ${recentTile()}
      </div>`;
  }

  function petStage() {
    return `
      <section class="pet-stage">
        <div class="pet-hearts" aria-hidden="true"><span>💛</span><span>✨</span><span>💗</span><span>✦</span></div>
        <div class="bubble" data-bubble>今天也辛苦了，先把小账记一下？</div>
        <div class="mascot-wrap" data-mascot aria-hidden="true"></div>
      </section>`;
  }

  function petStats() {
    return `
      <div class="pet-stats">
        <div class="pet-stat"><span>今日支出</span><b data-spent>${spentText()}</b></div>
        <div class="pet-stat"><span>预算剩余</span><b data-left>${leftText()}</b></div>
        <div class="pet-stat"><span>连续记账</span><b>7 天</b></div>
      </div>`;
  }

  function mascotDock() {
    return `
      <div class="mascot-dock" aria-hidden="true">
        <div class="bubble" data-bubble>今天想记点什么？</div>
        <div class="mascot-wrap" data-mascot></div>
      </div>`;
  }

  function composer() {
    return `
      <form class="composer" id="composer" autocomplete="off">
        <button class="composer-btn mic" type="button" id="mic" aria-label="语音输入">🎙️</button>
        <div class="composer-field">
          <span class="spark" aria-hidden="true">✦</span>
          <input id="chat-input" type="text" placeholder="跟${escapeHtml(cfg.name)}说句话…" aria-label="和 AI 助手聊天" />
        </div>
        <button class="send-btn" type="submit" aria-label="发送">↑</button>
      </form>`;
  }

  function tabbar() {
    return `
      <nav class="tabbar" aria-label="底部导航">
        <button class="tab" type="button" data-tab="home"><span class="ico">🏠</span>首页</button>
        <button class="tab" type="button" data-tab="ledger"><span class="ico">📒</span>账本</button>
        <button class="tab active" type="button" data-tab="ai"><span class="ico">🐾</span>AI</button>
        <button class="tab" type="button" data-tab="me"><span class="ico">🙂</span>我的</button>
      </nav>`;
  }

  function recordSheet() {
    return `
      <div class="sheet-mask" data-sheet="record" hidden aria-hidden="true">
        <div class="sheet" role="dialog" aria-modal="true" aria-labelledby="record-title">
          <div class="sheet-grab"></div>
          <div class="sheet-head">
            <h2 id="record-title">记一笔</h2>
            <button class="sheet-close" type="button" data-close="record" aria-label="关闭">✕</button>
          </div>
          <div class="amount-box" id="amount-box">
            <span class="cny">¥</span>
            <input id="amount" type="text" inputmode="decimal" placeholder="0.00" aria-label="金额" />
          </div>
          <div class="quick-amounts" role="group" aria-label="快捷金额">
            ${[10, 20, 30, 50].map(v => `<button type="button" data-quick="${v}">¥${v}</button>`).join('')}
          </div>
          <span class="field-label">花在哪了</span>
          <div class="cat-grid" role="group" aria-label="支出分类">
            ${Object.keys(CATEGORIES).map((name, i) => `
              <button class="cat-btn ${i === 0 ? 'active' : ''}" type="button" data-cat="${name}">
                <span class="emoji">${CATEGORIES[name].emoji}</span>${name}
              </button>`).join('')}
          </div>
          <span class="field-label">备注</span>
          <input class="note-input" id="note" type="text" placeholder="中午吃了什么？" aria-label="备注" />
          <button class="primary-btn" type="button" id="confirm-record">记好啦 ✦</button>
        </div>
      </div>`;
  }

  function ledgerSheet() {
    return `
      <div class="sheet-mask" data-sheet="ledger" hidden aria-hidden="true">
        <div class="sheet" role="dialog" aria-modal="true" aria-labelledby="ledger-title">
          <div class="sheet-grab"></div>
          <div class="sheet-head">
            <h2 id="ledger-title">今天的小账本</h2>
            <button class="sheet-close" type="button" data-close="ledger" aria-label="关闭">✕</button>
          </div>
          <div class="ledger-total"><span>今日累计支出</span><b data-spent>${spentText()}</b></div>
          <div class="ledger-list" id="ledger-list"></div>
        </div>
      </div>`;
  }

  /* ---------- 组装 ---------- */
  let screenHtml = '';
  switch (cfg.layout) {
    case 'chat':
      screenHtml = chatCard(cfg.name + ' 在线', '') + quickRow() + mascotDock();
      break;
    case 'dashboard':
      screenHtml = statsCard() + stage(true) + quickGrid() + recentCard() + chatCard('快捷对话', '');
      break;
    case 'cards':
      screenHtml = bento();
      break;
    case 'pet':
      screenHtml = petStage() + petStats() + quickRow() + chatCard('悄悄话', '');
      break;
    default:
      screenHtml = stage(false) + quickRow() + chatCard('和 ' + cfg.name + ' 聊聊', '');
  }

  app.innerHTML = `
    ${statusbar()}
    ${topbar()}
    <main class="screen">${screenHtml}</main>
    ${composer()}
    ${tabbar()}
    ${recordSheet()}
    ${ledgerSheet()}
    <div class="toast" id="toast" role="status" aria-live="polite"></div>`;

  /* ---------- 动物形象 ---------- */
  app.querySelectorAll('[data-mascot]').forEach(el => {
    if (!el.innerHTML.trim() && window.Mascots) {
      el.innerHTML = window.Mascots.render(cfg.animal);
    }
  });

  /* ---------- DOM 引用 ---------- */
  const input = document.getElementById('chat-input');
  const form = document.getElementById('composer');
  const toastEl = document.getElementById('toast');
  const mic = document.getElementById('mic');
  const amountBox = document.getElementById('amount-box');
  const amountInput = document.getElementById('amount');
  const noteInput = document.getElementById('note');
  const recordMask = document.querySelector('[data-sheet="record"]');
  const ledgerMask = document.querySelector('[data-sheet="ledger"]');
  const ledgerList = document.getElementById('ledger-list');

  /* ---------- 消息 ---------- */
  function addMsg(role, content, opts) {
    opts = opts || {};
    const feed = app.querySelector('#feed');
    if (!feed) return null;
    const el = document.createElement('div');
    el.className = 'msg ' + (role === 'me' ? 'me' : 'ai');
    const avatar = role === 'ai' ? `<span class="mini-avatar" aria-hidden="true">${cfg.emoji}</span>` : '';
    const bubbleClass = opts.receipt ? 'bubble receipt-wrap' : 'bubble';
    const inner = opts.raw ? content : escapeHtml(content).replace(/\n/g, '<br>');
    el.innerHTML = `${avatar}<div class="${bubbleClass}">${inner}</div>`;
    feed.appendChild(el);
    scrollFeeds();
    return el;
  }

  function scrollFeeds() {
    app.querySelectorAll('.feed').forEach(f => {
      f.scrollTop = f.scrollHeight;
    });
  }

  function aiSay(content, opts) {
    opts = opts || {};
    setMood('thinking');
    const typing = addMsg('ai', '<span class="typing"><i></i><i></i><i></i></span>', { raw: true });
    const delay = 480 + Math.round(Math.random() * 280);
    window.setTimeout(() => {
      if (typing) typing.remove();
      // AI 侧文案由本文件生成（含 <b> 等排版标签），走 raw；用户输入走 escape。
      addMsg('ai', content, Object.assign({ raw: true }, opts));
      setMood(opts.mood || 'idle');
    }, delay);
  }

  function setMood(mood) {
    app.querySelectorAll('.mascot').forEach(svg => {
      svg.classList.remove('is-thinking', 'is-happy', 'is-listening');
      if (mood !== 'idle') svg.classList.add('is-' + mood);
    });
    if (mood === 'happy') {
      window.setTimeout(() => {
        app.querySelectorAll('.mascot.is-happy').forEach(svg => svg.classList.remove('is-happy'));
      }, 1900);
    }
  }

  function setBubble(text) {
    const el = app.querySelector('[data-bubble]');
    if (el) el.innerHTML = text;
  }

  function toast(text) {
    toastEl.textContent = text;
    toastEl.classList.add('show');
    window.clearTimeout(toast._t);
    toast._t = window.setTimeout(() => toastEl.classList.remove('show'), 1800);
  }

  /* ---------- 记账 ---------- */
  function receiptHtml(cat, amount, note) {
    const meta = CATEGORIES[cat] || CATEGORIES['日用'];
    return `
      <div class="receipt">
        <div class="receipt-top">
          <span class="receipt-icon" aria-hidden="true">${meta.emoji}</span>
          <span class="receipt-meta"><b>${cat}</b><small>${escapeHtml(note || meta.note)} · ${nowTime()}</small></span>
          <span class="receipt-amount">-${money(amount)}</span>
        </div>
        <div class="receipt-foot">
          <span>今天累计 ${spentText()}</span>
          <span>预算剩 ${leftText()}</span>
        </div>
      </div>`;
  }

  function record(amount, cat, note, opts) {
    opts = opts || {};
    amount = Number(amount);
    if (!amount || amount <= 0) return;

    state.spent = Math.round((state.spent + amount) * 100) / 100;
    state.tx.unshift({
      cat,
      emoji: (CATEGORIES[cat] || CATEGORIES['日用']).emoji,
      amount,
      time: nowTime(),
      note: note || (CATEGORIES[cat] || CATEGORIES['日用']).note
    });

    updateMoney();
    renderLedger();
    burst();
    setMood('happy');
    setBubble(`记好啦！${cat} ${money(amount)}，今天累计 <b>${spentText()}</b>。`);

    if (opts.announce !== false) {
      addMsg('ai', receiptHtml(cat, amount, note), { receipt: true, raw: true });
      scrollFeeds();
    }
    if (opts.toast !== false) toast(`已记一笔 · ${cat} ${money(amount)}`);
  }

  function updateMoney() {
    // 注意：查询范围限定在 .app 内 —— body 上也挂了 data-*（初始值），
    // 若用 document.querySelectorAll 会把整个 body 的 textContent 覆盖掉（整页被清空）。
    app.querySelectorAll('[data-spent]').forEach(el => { el.textContent = spentText(); });
    app.querySelectorAll('[data-left]').forEach(el => { el.textContent = leftText(); });
    app.querySelectorAll('[data-pct]').forEach(el => { el.textContent = pct() + '%'; });
    app.querySelectorAll('[data-ring]').forEach(el => { el.style.setProperty('--pct', pct()); });
    app.querySelectorAll('.quick-tile small').forEach(el => {
      if (/还剩/.test(el.textContent)) el.textContent = '还剩 ' + leftText();
    });
  }

  function burst() {
    const host = document.querySelector('.stage') || document.querySelector('.pet-stage') ||
      document.querySelector('.tile.mascot-tile') || app;
    if (!host) return;
    const colors = ['#f59e4b', '#ff8fb1', '#7fd8e8', '#9ee37d', '#ffd479', '#b3a6e6'];
    for (let i = 0; i < 14; i++) {
      const s = document.createElement('span');
      s.className = 'confetti';
      s.style.left = (18 + Math.random() * 64) + '%';
      s.style.top = (24 + Math.random() * 34) + '%';
      s.style.background = colors[i % colors.length];
      s.style.setProperty('--dx', (Math.random() * 90 - 45) + 'px');
      s.style.animationDelay = (Math.random() * 0.14) + 's';
      host.appendChild(s);
      window.setTimeout(() => s.remove(), 1300);
    }
  }

  /* ---------- 对话 ---------- */
  function inferCat(text) {
    if (/咖啡|拿铁|美式|星巴克/.test(text)) return '咖啡';
    if (/打车|地铁|公交|高铁|加油|停车/.test(text)) return '交通';
    if (/奶茶|午饭|晚饭|早餐|吃|外卖|饭|面|火锅|烧烤/.test(text)) return '餐饮';
    if (/买|购物|衣服|超市|日用品|快递/.test(text)) return '购物';
    if (/电影|游戏|娱乐|唱歌|玩/.test(text)) return '娱乐';
    return '日用';
  }

  function extractAmount(text) {
    const m = text.match(/(\d+(?:\.\d{1,2})?)/);
    if (!m) return 0;
    const n = Number(m[1]);
    return n > 0 && n < 100000 ? n : 0;
  }

  function respond(text) {
    const amount = extractAmount(text);
    const spendIntent = /(花|买|吃|喝|打车|地铁|咖啡|奶茶|午饭|晚饭|早餐|外卖|记账|记一笔)/.test(text);
    const left = Math.max(0, state.budget - state.spent);

    if (amount && spendIntent) {
      const cat = inferCat(text);
      window.setTimeout(() => record(amount, cat, text, { toast: false }), 220);
      return;
    }

    if (/预算/.test(text)) {
      aiSay(`预算 ${compactMoney(state.budget)}，已经用了 <b>${pct()}%</b>，还剩 <b>${money(left)}</b>。<br>${pct() > 80 ? '有点紧啦，接下来要不要少喝一杯奶茶？' : '节奏很稳，继续保持～'}`);
      setBubble(`预算还剩 <b>${money(left)}</b>，我帮你盯着呢。`);
      return;
    }

    if (/多少|花了|支出|账单|今天/.test(text)) {
      aiSay(`今天一共花了 <b>${spentText()}</b>，最大的一笔是 <b>${state.tx[0] ? state.tx[0].cat + ' ' + money(state.tx[0].amount) : '暂无'}</b>。<br>要看看明细吗？`);
      setBubble(`今天花了 <b>${spentText()}</b>，想知道明细就问我。`);
      return;
    }

    if (/报表|统计|分析|分类/.test(text)) {
      aiSay(`今天 <b>${spentText()}</b> 里，${state.tx[0] ? state.tx[0].cat : '餐饮'}占了大头。把「${state.tx[0] ? state.tx[0].cat : '餐饮'}」控制住，这个月会很漂亮。`);
      openLedger();
      return;
    }

    if (/你好|在吗|嗨|hi|hello|早|晚安/i.test(text)) {
      aiSay(`我在呢～我是 ${cfg.fullName}，会记账、会看预算，也会陪你碎碎念。`);
      setMood('happy');
      return;
    }

    if (/记/.test(text)) {
      openRecord();
      aiSay('好呀，金额和分类告诉我，或者直接说「午饭 32」。');
      return;
    }

    if (/省|攒|存/.test(text)) {
      aiSay('省钱不是不花，是把钱花在真的喜欢的东西上。今天已经很棒啦。');
      return;
    }

    const fallback = [
      `收到～我会把这句话记在心里，不记进账本。`,
      `嗯嗯，我在听。今天想记一笔，还是只想聊两句？`,
      `我掐指一算：今天适合少买一件，多喝一杯水。`,
      `这句话没有金额，我就不乱记账啦（认真脸）。`,
      `要不要试试跟我说「午饭花了 32」？我会立刻记好。`
    ];
    aiSay(fallback[Math.floor(Math.random() * fallback.length)]);
  }

  function ask(text) {
    addMsg('me', text);
    respond(text);
  }

  /* ---------- 面板 ---------- */
  let lastFocus = null;

  function openSheet(name) {
    const mask = name === 'record' ? recordMask : ledgerMask;
    if (!mask) return;
    lastFocus = document.activeElement;
    if (name === 'ledger') renderLedger();
    mask.hidden = false;
    mask.setAttribute('aria-hidden', 'false');
    window.requestAnimationFrame(() => mask.classList.add('is-open'));
    window.setTimeout(() => {
      if (name === 'record') amountInput.focus();
    }, 280);
  }

  function closeSheet(name, refocus) {
    const mask = name === 'record' ? recordMask : ledgerMask;
    if (!mask || mask.hidden) return;
    mask.classList.remove('is-open');
    mask.setAttribute('aria-hidden', 'true');
    window.setTimeout(() => { mask.hidden = true; }, 280);
    if (refocus !== false) {
      window.setTimeout(() => {
        if (lastFocus && document.contains(lastFocus)) lastFocus.focus();
        else input.focus();
      }, 300);
    }
  }

  function openRecord() {
    state.cat = '餐饮';
    amountInput.value = '';
    noteInput.value = '';
    app.querySelectorAll('[data-cat]').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.cat === state.cat);
    });
    openSheet('record');
  }

  function renderLedger() {
    if (!ledgerList) return;
    ledgerList.innerHTML = state.tx.map(t => `
      <div class="tx-row">
        <span class="tx-ico" aria-hidden="true">${t.emoji}</span>
        <span class="tx-main"><b>${t.cat}</b><small>${escapeHtml(t.note)} · ${t.time}</small></span>
        <span class="tx-amount exp">-${money(t.amount)}</span>
      </div>`).join('') || '<div class="ledger-empty">还没有流水，跟 AI 说一声就能记下第一笔。</div>';
  }

  function openLedger() {
    renderLedger();
    openSheet('ledger');
  }

  function confirmRecord() {
    const amount = Number(amountInput.value);
    if (!amount || amount <= 0) {
      amountBox.classList.remove('shake');
      void amountBox.offsetWidth;
      amountBox.classList.add('shake');
      amountInput.focus();
      return;
    }
    const cat = state.cat;
    const note = noteInput.value.trim();
    record(amount, cat, note);
    addMsg('me', `记一笔：${cat} ${money(amount)}${note ? ' · ' + note : ''}`);
    closeSheet('record', false);
    setMood('happy');
    window.setTimeout(() => input.focus(), 320);
  }

  /* ---------- 事件绑定 ---------- */
  form.addEventListener('submit', e => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text) {
      input.focus();
      return;
    }
    input.value = '';
    ask(text);
  });

  document.addEventListener('click', e => {
    const actionEl = e.target.closest('[data-action]');
    if (actionEl) {
      const action = actionEl.dataset.action;
      if (action === 'record') openRecord();
      else if (action === 'today') ask('今天花了多少？');
      else if (action === 'budget') ask('预算还剩多少？');
      else if (action === 'report') ask('看看报表');
      else if (action === 'talk') ask('陪我聊聊');
      else if (action === 'chat') { input.focus(); input.scrollIntoView({ block: 'center' }); }
      else if (action === 'ledger') openLedger();
      else if (action === 'notify') toast('今天没有新的提醒，预算还稳稳的。');
      else if (action === 'settings') toast('设置页在正式版里，这里先专心记账～');
      return;
    }

    const tab = e.target.closest('[data-tab]');
    if (tab) {
      const name = tab.dataset.tab;
      if (name === 'ledger') openLedger();
      else if (name === 'ai') { input.focus(); scrollFeeds(); toast('我在呢～'); }
      else if (name === 'home') toast('这里就是 AI 主页，往下滑还能聊天。');
      else if (name === 'me') toast('个人中心留到正式版，先记账吧。');
      return;
    }

    const quick = e.target.closest('[data-quick]');
    if (quick) {
      amountInput.value = quick.dataset.quick;
      amountInput.focus();
      return;
    }

    const catBtn = e.target.closest('[data-cat]');
    if (catBtn) {
      state.cat = catBtn.dataset.cat;
      app.querySelectorAll('[data-cat]').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.cat === state.cat);
      });
      return;
    }

    const closeBtn = e.target.closest('[data-close]');
    if (closeBtn) {
      closeSheet(closeBtn.dataset.close);
      return;
    }
  });

  amountInput.addEventListener('keydown', e => {
    if (e.key === 'Enter') {
      e.preventDefault();
      confirmRecord();
    }
  });

  document.getElementById('confirm-record').addEventListener('click', confirmRecord);

  recordMask.addEventListener('click', e => {
    if (e.target === recordMask) closeSheet('record');
  });
  ledgerMask.addEventListener('click', e => {
    if (e.target === ledgerMask) closeSheet('ledger');
  });

  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    if (!recordMask.hidden) closeSheet('record');
    else if (!ledgerMask.hidden) closeSheet('ledger');
  });

  mic.addEventListener('click', () => {
    if (state.listening || !mic) return;
    state.listening = true;
    mic.classList.add('is-listening');
    mic.setAttribute('aria-pressed', 'true');
    setMood('listening');
    input.placeholder = '我在听…';
    window.setTimeout(() => {
      state.listening = false;
      mic.classList.remove('is-listening');
      mic.setAttribute('aria-pressed', 'false');
      input.placeholder = `跟 ${cfg.name} 说句话…`;
      setMood('idle');
      aiSay('听到啦～不过这是设计演示，先打字告诉我花了多少吧。');
    }, 2200);
  });

  /* ---------- 初始对话 ---------- */
  function seedChat() {
    const first = state.tx[0] || { cat: '餐饮', amount: 32, note: '午饭' };
    addMsg('ai', `早上好呀，我是 ${cfg.fullName}。今天想记点什么？`);
    addMsg('me', `${first.note}花了 ${first.amount}`);
    addMsg('ai', receiptHtml(first.cat, first.amount, first.note), { receipt: true, raw: true });
    addMsg('ai', `今天已经花 <b>${spentText()}</b> 啦，预算还剩 <b>${leftText()}</b>。<br>直接跟我说「打车 18」，我也能记。`, { raw: true });
  }

  seedChat();
  renderLedger();

  /* ---------- 气泡轮播 ---------- */
  const bubbleLines = [
    `今天已经花 <b>${spentText()}</b> 啦，要不要看看花在哪了？`,
    `预算还剩 <b>${leftText()}</b>，我帮你盯着呢。`,
    `想记账就直接说，比如「午饭 32」。`,
    `今天也要好好吃饭，别只记得记账呀。`
  ];

  window.setInterval(() => {
    if (document.hidden) return;
    const el = app.querySelector('[data-bubble]');
    if (!el) return;
    state.bubbleIndex = (state.bubbleIndex + 1) % bubbleLines.length;
    el.innerHTML = bubbleLines[state.bubbleIndex];
  }, 9000);

  /* ---------- 开场小动画 ---------- */
  window.setTimeout(() => setMood('happy'), 900);
})();