/* ============================================================
 * AI 助手形象注册表（mascot registry）
 * ------------------------------------------------------------
 * 这里是「AI 助手长什么样」的**唯一真相源**。一个「形象」(appearance)
 * 可以是一个**会动的吉祥物**（kind='mascot'，内联 SVG + CSS 动画），
 * 也可以是一个**经典小图标**（kind='icon'，emoji 或线条 SVG）。
 *
 * 为什么要单独抽一层：
 *   ① 悬浮球 / 欢迎页 / 消息头像 / 设置页 / 面板内选择器**五处**都要画同一个形象，
 *      各写各的就会漂成「悬浮球是熊、头像是 AI、欢迎页是机器人」。
 *   ② 以后加新形象（兔子 / 机器人吉祥物 / …）只需要 registerAppearance() 一行，
 *      不用动 ai-assistant.js / style.css 以外的任何调用点。
 *   ③ 形象选择是**全局 UI 偏好**（和悬浮球位置 / 面板尺寸同一类），存 localStorage
 *      的 ai_fab_style 键（沿用旧键，旧值是 icon id，新值可以是 mascot id）。
 *
 * 对外 API：
 *   registerAppearance(a)        —— 注册一个形象（内置形象在本文件末尾自注册）
 *   getAppearances()             —— 全部已注册形象（mascot 在前，icon 在后）
 *   getAppearance(id)            —— 按 id 取
 *   getActiveAppearanceId()      —— 当前选中的 id（读 localStorage，兜底默认）
 *   getActiveAppearance()        —— 当前选中的形象对象
 *   setActiveAppearance(id)      —— 写 localStorage
 *   isMascot(id)                 —— 是否为会动吉祥物（决定 FAB 底色等）
 *   renderAppearance(id, size, ctx) —— 渲染 HTML 字符串（svg / emoji span）
 *      ctx.compact=true 时吉祥物可退化成「只画头」的小头像形态
 * ============================================================ */

/* 与 ai-assistant.js 的旧 FAB_STYLE_KEY 同键：沿用，不另起。 */
const STORAGE_KEY = 'ai_fab_style';
/* 默认形象：小熊（2026-10-24 用户要求把简单圆圈图标换成可爱会动的小熊）。 */
const DEFAULT_ID = 'bear';

const appearances = [];

/** 注册一个形象。重复 id 后注册的覆盖前者（方便测试 / 插件替换）。 */
export function registerAppearance(a) {
  const i = appearances.findIndex(x => x.id === a.id);
  if (i >= 0) appearances[i] = a; else appearances.push(a);
}

/** 全部形象，mascot 排前、icon 排后（选择器里吉祥物优先展示）。 */
export function getAppearances() {
  return appearances.slice().sort((a, b) =>
    (a.kind === 'mascot' ? 0 : 1) - (b.kind === 'mascot' ? 0 : 1));
}

export function getAppearance(id) {
  return appearances.find(a => a.id === id) || null;
}

export function getActiveAppearanceId() {
  try {
    const id = localStorage.getItem(STORAGE_KEY);
    if (id && getAppearance(id)) return id;
  } catch {}
  return DEFAULT_ID;
}

export function getActiveAppearance() {
  return getAppearance(getActiveAppearanceId()) || getAppearance(DEFAULT_ID);
}

export function setActiveAppearance(id) {
  if (!getAppearance(id)) return;
  try { localStorage.setItem(STORAGE_KEY, id); } catch {}
}

export function isMascot(id) {
  const a = getAppearance(id);
  return !!a && a.kind === 'mascot';
}

/** 渲染形象为 HTML 字符串。找不到 id 时回退默认形象。 */
export function renderAppearance(id, size, ctx) {
  const a = getAppearance(id) || getAppearance(DEFAULT_ID);
  if (!a) return '';
  return a.render(size || 24, ctx || {});
}

/* ------------------------------------------------------------
 * 内置吉祥物：小熊（圆鼓鼓的肚子 + 会呼吸 / 摇耳朵 / 轻轻晃）
 * ------------------------------------------------------------ */
/* 调色板：暖蜂蜜棕 + 奶油肚 + 粉腮红。颜色写死（形象是「贴纸」，不随主题变），
   这样深色模式下小熊仍是那只暖色小熊，而不是被主题色吃掉。 */
const BEAR = {
  fur: '#B8895A', furDark: '#A6784A', belly: '#F0DECA',
  innerEar: '#E8C8A4', dark: '#4A3526', blush: '#F2A9A0',
};

export function bearFull(size) {
  /* 整只坐姿小熊：大圆肚在下、头在上。.bear-body 整体轻晃，.bear-belly 呼吸，
     .bear-ear-l/r 摇耳朵。动画在 style.css 里按 class 绑。 */
  return '<svg class="bear-mascot bear-mascot--full" viewBox="0 0 48 48"'
    + ' width="' + size + '" height="' + size + '" aria-hidden="true">'
    + '<g class="bear-body">'
    + '<g class="bear-belly">'
    + '<circle cx="24" cy="34" r="13" fill="' + BEAR.fur + '"/>'
    + '<circle cx="24" cy="35" r="9" fill="' + BEAR.belly + '"/>'
    + '<circle cx="17" cy="34" r="2.6" fill="' + BEAR.furDark + '"/>'
    + '<circle cx="31" cy="34" r="2.6" fill="' + BEAR.furDark + '"/>'
    + '</g>'
    + '<circle class="bear-ear bear-ear-l" cx="13" cy="12" r="5" fill="' + BEAR.fur + '"/>'
    + '<circle class="bear-ear bear-ear-r" cx="35" cy="12" r="5" fill="' + BEAR.fur + '"/>'
    + '<circle cx="13" cy="12" r="2.3" fill="' + BEAR.innerEar + '"/>'
    + '<circle cx="35" cy="12" r="2.3" fill="' + BEAR.innerEar + '"/>'
    + '<circle cx="24" cy="19" r="10.5" fill="' + BEAR.fur + '"/>'
    + '<ellipse cx="24" cy="22" rx="4" ry="3.2" fill="' + BEAR.belly + '"/>'
    + '<circle cx="20" cy="18" r="1.7" fill="' + BEAR.dark + '"/>'
    + '<circle cx="28" cy="18" r="1.7" fill="' + BEAR.dark + '"/>'
    + '<circle cx="20.5" cy="17.4" r="0.6" fill="#fff"/>'
    + '<circle cx="28.5" cy="17.4" r="0.6" fill="#fff"/>'
    + '<ellipse cx="24" cy="21.2" rx="1.5" ry="1.1" fill="' + BEAR.dark + '"/>'
    + '<path d="M22 23.2 Q24 24.4 26 23.2" stroke="' + BEAR.dark + '" stroke-width="0.8" fill="none" stroke-linecap="round"/>'
    + '<circle cx="16.5" cy="21" r="1.6" fill="' + BEAR.blush + '" opacity="0.65"/>'
    + '<circle cx="31.5" cy="21" r="1.6" fill="' + BEAR.blush + '" opacity="0.65"/>'
    + '</g></svg>';
}

export function bearFace(size) {
  /* 紧凑形态：只画头（耳朵 + 脸），给 26px 消息头像用 —— 整只熊在那么小的地方
     会糊成一团，只留头反而一眼能认出是熊。 */
  return '<svg class="bear-mascot bear-mascot--face" viewBox="0 0 48 48"'
    + ' width="' + size + '" height="' + size + '" aria-hidden="true">'
    + '<g class="bear-body">'
    + '<circle class="bear-ear bear-ear-l" cx="14" cy="14" r="6" fill="' + BEAR.fur + '"/>'
    + '<circle class="bear-ear bear-ear-r" cx="34" cy="14" r="6" fill="' + BEAR.fur + '"/>'
    + '<circle cx="14" cy="14" r="2.8" fill="' + BEAR.innerEar + '"/>'
    + '<circle cx="34" cy="14" r="2.8" fill="' + BEAR.innerEar + '"/>'
    + '<circle cx="24" cy="24" r="13" fill="' + BEAR.fur + '"/>'
    + '<ellipse cx="24" cy="27" rx="5" ry="4" fill="' + BEAR.belly + '"/>'
    + '<circle cx="19" cy="22.5" r="2" fill="' + BEAR.dark + '"/>'
    + '<circle cx="29" cy="22.5" r="2" fill="' + BEAR.dark + '"/>'
    + '<circle cx="19.6" cy="21.8" r="0.7" fill="#fff"/>'
    + '<circle cx="29.6" cy="21.8" r="0.7" fill="#fff"/>'
    + '<ellipse cx="24" cy="26" rx="1.8" ry="1.3" fill="' + BEAR.dark + '"/>'
    + '<path d="M21.5 28 Q24 29.6 26.5 28" stroke="' + BEAR.dark + '" stroke-width="0.9" fill="none" stroke-linecap="round"/>'
    + '<circle cx="15.5" cy="25" r="1.8" fill="' + BEAR.blush + '" opacity="0.65"/>'
    + '<circle cx="32.5" cy="25" r="1.8" fill="' + BEAR.blush + '" opacity="0.65"/>'
    + '</g></svg>';
}

registerAppearance({
  id: 'bear', label: '小熊', kind: 'mascot',
  description: '圆鼓鼓肚子的小熊，会轻轻呼吸、摇耳朵',
  render(size, ctx) {
    /* 紧凑形态（消息头像）：用 2D SVG 只画头 —— 26px 整只 3D 看不清，且每条消息
       一个 WebGL 上下文会撑爆浏览器的上下文数上限。主展示位（悬浮球 / 欢迎页 / 设置）
       才用 3D 画布。 */
    if (ctx && ctx.compact) return bearFace(size);
    /* 3D 画布占位：ai-mascot3d.js 的 initBear3D() 会把它换成会动的 3D 小熊。
       Three.js 懒加载 + WebGL 不可用时回退到 2D SVG（bearFull）。 */
    return '<canvas class="bear3d-canvas" width="' + size + '" height="' + size + '" aria-hidden="true"></canvas>';
  },
});

/* ------------------------------------------------------------
 * 经典小图标（emoji / 线条 SVG）—— 沿用旧 ICON_STYLES，作为 icon 形象注册。
 * 选中这些时 FAB 仍走 accent 渐变底 + 白色图标的老样式。
 * ------------------------------------------------------------ */
function emojiSpan(emoji, size) {
  return '<span style="font-size:' + size + 'px;line-height:1">' + emoji + '</span>';
}
function lineSvg(paths, size) {
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"'
    + ' width="' + size + '" height="' + size + '">' + paths + '</svg>';
}

const ICONS = [
  { id: 'robot', label: '机器人', description: '经典机器人线条图标', type: 'svg',
    svg: '<path d="M12 2C8.13 2 5 5.13 5 9c0 1.74.66 3.31 1.73 4.5C5.66 14.69 5 16.26 5 18c0 2.21 1.79 4 4 4h6c2.21 0 4-1.79 4-4 0-1.74-.66-3.31-1.73-4.5C18.34 12.31 19 10.74 19 9c0-3.87-3.13-7-7-7z"/><circle cx="9" cy="10" r="1.2" fill="currentColor"/><circle cx="15" cy="10" r="1.2" fill="currentColor"/>' },
  { id: 'cat', label: '小猫', description: '🐱', type: 'emoji', emoji: '🐱' },
  { id: 'panda', label: '熊猫', description: '🐼', type: 'emoji', emoji: '🐼' },
  { id: 'fox', label: '小狐', description: '🦊', type: 'emoji', emoji: '🦊' },
  { id: 'rabbit', label: '兔子', description: '🐰', type: 'emoji', emoji: '🐰' },
  { id: 'penguin', label: '企鹅', description: '🐧', type: 'emoji', emoji: '🐧' },
  { id: 'owl', label: '猫头鹰', description: '🦉', type: 'emoji', emoji: '🦉' },
  { id: 'star', label: '星星', description: '⭐', type: 'emoji', emoji: '⭐' },
  { id: 'sparkles', label: '闪亮', description: '✨', type: 'emoji', emoji: '✨' },
  { id: 'crystal', label: '水晶', description: '水晶线条图标', type: 'svg',
    svg: '<path d="M12 2L7 9l5 13 5-13z" fill="currentColor" opacity="0.3"/><path d="M12 2L7 9h10z" fill="currentColor" opacity="0.6"/><path d="M12 2L7 9l5 13 5-13z" fill="none" stroke="currentColor" stroke-width="1.5"/>' },
];
for (const ic of ICONS) {
  registerAppearance({
    id: ic.id, label: ic.label, kind: 'icon', description: ic.description,
    render(size) {
      return ic.type === 'emoji' ? emojiSpan(ic.emoji, size) : lineSvg(ic.svg, size);
    },
  });
}
