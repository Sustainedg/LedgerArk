/* ============================================================
 * 吉祥物 · 魔女（id: witch）
 * ------------------------------------------------------------
 * 一只形象的**全部真相**都在这一个文件里：2D SVG 几何、2D 画法、
 * 3D 建模。改这只只开这一个文件。
 *
 * 🚨 2D 与 3D **同源**：3D 的调色板与比例常量必须与 2D 的逐项对齐 ——
 *    2D 是 WebGL 不可用 / 加载失败 / 建模抛异常时的回退形态。两套一旦
 *    漂移，用户就会看到「WebGL 挂了之后换了只颜色不同的魔女」。
 *    老代码里 3D 从 ai-mascots.js import 这些常量，现在它们同文件，
 *    天然同源，改一处两边同时生效。
 *
 * 对外只导出 appearance。其余全部是文件内私有，不 export ——
 * 免得下一个加形象的人误以为这些是可以跨形象复用的公共函数。
 * ============================================================ */
import { f3, pt2 } from './kit2d.js';
import { makeToonKit, meshKit, lightScene, frameCamera } from './kit3d.js';

/* 主体比例。改这几个数就是「换一只魔女」，2D / 3D 同时跟着变。 */
const WITCH_GEO = {
  headY: 2.05,        // 头心高度
  headR: 1.00,        // 头半径（= 本文件的长度单位）
  shoulderY: 1.02,    // 肩线（娃娃裙没有脖子，头直接坐在肩上）
  hipY: 0.14,         // 胯 = 坐在杆上的位置
  hemY: -1.26,        // 裙摆下沿
  waistR: 0.46,       // 腰半宽
  shoulderR: 0.56,    // 肩半宽（娃娃裙不收腰，肩比腰只宽一点点）
  hemR: 1.80,         // 摆半宽
  flareP: 1.35,       // 摆的张开指数（>1 ⇒ 上直下张的 A 字）
};

/** 裙子的半宽（上身是微微外扩的筒，胯以下指数张开）。
 *  2D 的侧轮廓和 3D 的回转面采的都是这一条曲线 —— 不是「2D 画梯形、3D 转圆台」。 */
function witchDressR(y) {
  const G = WITCH_GEO;
  if (y >= G.hipY) {
    const t = (y - G.hipY) / (G.shoulderY - G.hipY);
    return G.waistR + (G.shoulderR - G.waistR) * Math.max(t, 0);
  }
  const t = Math.min((G.hipY - y) / (G.hipY - G.hemY), 1);
  return G.waistR + (G.hemR - G.waistR) * Math.pow(t, G.flareP);
}

/* 裙摆的**花瓣边**：沿身体一圈的 y 起伏。
 * petal=5 是在「正面能看见 5 个瓣」这个约束下解出来的：正面只看到 θ ∈ [-90°,90°]，
 * 而 |cos(kθ)| 在半圈里有 k 个瓣 ⇒ k=5。amp 是瓣的深度。
 * 🚨 用 |cos| 而不是 cos：cos 会得到「瓣朝上、缺口朝下」的锯齿，那是齿轮不是裙边；
 *    |cos| 在 θ=0 处是平滑的极大（圆瓣），在零点是尖点（凹进去的缝）—— 正好是花瓣边。 */
const WITCH_HEM = { petal: 5, amp: 0.19 };
function witchHemY(th) {
  return WITCH_GEO.hemY - WITCH_HEM.amp * Math.abs(Math.cos(WITCH_HEM.petal * th));
}

/* 扫帚：杆的两个端点 + 稻草束尺寸。
 * 🚨 杆是**斜的**（左后下 → 右前上 13.6°），不是水平的 —— 水平杆看起来像
 *    「搁在一根棍子上」，斜一点才有「正在往前飞」的动势。 */
const WITCH_BROOM = {
  tail: [-2.78, -0.66],   // 稻草那头（身后、下方）
  nose: [2.78, 0.62],     // 杆尖（身前、上方）
  rNose: 0.055,
  rTail: 0.082,
  bindAt: 0.085,          // 绑绳位置（0 = 杆尾，沿杆长的比例）
  bristleLen: 1.48,
  bristleR0: 0.18,        // 稻草束在绑绳处的半宽
  bristleR1: 0.62,        // 末端半宽
};
/** 杆上的参数点：t=0 是杆尾（稻草侧），t=1 是杆尖。2D 画杆、3D 摆圆柱共用。 */
function witchShaftPoint(t) {
  const B = WITCH_BROOM;
  return [B.tail[0] + (B.nose[0] - B.tail[0]) * t,
    B.tail[1] + (B.nose[1] - B.tail[1]) * t];
}
/** 给定 x 求杆的 y（手抓在杆上的位置就靠它算，别手填 —— 改杆的斜度手就飞了）。 */
function witchShaftY(x) {
  const B = WITCH_BROOM;
  return B.tail[1] + (x - B.tail[0]) / (B.nose[0] - B.tail[0]) * (B.nose[1] - B.tail[1]);
}

/* 腿（含条纹袜）：中心线 + 半径都按 y 取值。
 * 🚨 膝外撇、踝内收是「垂着腿骑」的关键：两条**竖直平行**的腿看起来像站着被
 *    人拎起来；膝往外一撇，立刻变成「跨坐在杆上、小腿自然下垂」。
 * 2D 沿这两条函数切出 11 段梯形当条纹，3D 沿同一条中心线摆 11 段圆柱 ——
 * 所以条纹的数量 / 相位 / 粗细两边一致。 */
const WITCH_LEG = {
  xHip: 0.42, xKnee: 0.62, xAnkle: 0.50,
  yHip: 0.18, yKnee: -1.18, yAnkle: -2.22,
  rHip: 0.245, rKnee: 0.205, rAnkle: 0.150,
  bands: 11,
};
function witchLegX(y) {
  const L = WITCH_LEG;
  if (y >= L.yKnee) {
    const t = (L.yHip - y) / (L.yHip - L.yKnee);
    return L.xHip + (L.xKnee - L.xHip) * Math.sin(Math.min(Math.max(t, 0), 1) * Math.PI / 2);
  }
  const t = (L.yKnee - y) / (L.yKnee - L.yAnkle);
  return L.xKnee + (L.xAnkle - L.xKnee) * Math.sin(Math.min(Math.max(t, 0), 1) * Math.PI / 2);
}
function witchLegR(y) {
  const L = WITCH_LEG;
  const t = (L.yHip - y) / (L.yHip - L.yAnkle);
  return L.rHip + (L.rAnkle - L.rHip) * Math.pow(Math.min(Math.max(t, 0), 1), 0.8);
}

/* 帽子：宽帽檐 + 一路收成尖的锥 + 尖上卷回来的小钩。
 * 锥用**一根母线**（半径随高度收、轴心随高度往右弯），2D 采样它的左右包络，
 * 3D 拿它回转再把顶点按同一个 bendX 推歪 —— 与龙猫的耳朵 / 星星娃的帽尖
 * 是同一套做法（曲线是同一份数据，不是各画一个三角形）。
 * 🚨 hatBaseY 必须**低于头心上方 0.7 个半径**：帽檐要真的切进脑袋里，
 *    否则帽子看起来是「浮在头顶上方的一只盘子」。 */
const WITCH_HAT = {
  brimY: 2.87,      // 帽檐中心（切进脑袋：该高度头半宽 0.57）
  brimRX: 2.15,
  brimRY: 0.44,
  baseY: 2.91,      // 锥底
  coneH: 1.04,
  coneR: 0.88,      // 锥底半径
  bendX: 1.00,      // 帽尖相对锥底中心往右偏多少
  bendP: 2.0,       // 弯曲的「后段加速」指数（1 = 抛物线，2 = 到顶才突然甩出去）
  taperP: 0.80,     // 收尖指数（<1 ⇒ 根部厚、接近顶端才迅速收）
  /* 帽尖的卷须：相对帽尖的四个点，用二次贝塞尔串成「上挑 → 卷回来」的钩 */
  curl: [[0.20, 0.26], [0.54, 0.45], [0.45, 0.75], [0.09, 0.70]],
};
/** 帽子母线上的一点：t=0 锥底、t=1 帽尖。返回轴心 x / y / 该高度半径。 */
function witchHatAxis(t) {
  const H = WITCH_HAT;
  return {
    x: H.bendX * Math.pow(Math.min(Math.max(t, 0), 1), H.bendP),
    y: H.baseY + H.coneH * t,
    r: H.coneR * Math.pow(Math.max(1 - t, 0), H.taperP),
  };
}

/* 头发：一团羊毛卷。每项 [x, y, r, 卷向]（卷向 ±1 只影响里面那道小弧的绕法）。
 * 🚨 卷发不是「一颗大球」—— 是一圈**相互重叠**的中等球，轮廓自然就成了扇贝形；
 *    画成一颗大圆就是个光头戴假发。重叠量约 0.35r，太小会出现「串珠」的凹口。
 * 分层：back 画在身体之前（头发在背后 / 决定整只的剪影），
 *      front 画在裙子之后（垂在肩上的那一绺，必须压住裙子）。
 * 🚨 前层不能放 bangs（刘海）：帽檐下沿压到 y=2.30，而眼睛上缘在 2.17 ——
 *    额头只剩 0.13 个单位，画上去只会被帽檐整个盖住，白费。 */
const WITCH_CURLS = {
  back: [
    [-1.30, 2.62, 0.50, 1], [1.30, 2.62, 0.50, -1],
    [-1.52, 2.06, 0.55, 1], [1.52, 2.06, 0.55, -1],
    [-1.58, 1.44, 0.57, 1], [1.58, 1.44, 0.57, -1],
    [-1.46, 0.84, 0.54, 1], [1.46, 0.84, 0.54, -1],
    [-1.30, 0.22, 0.48, 1], [1.30, 0.22, 0.48, -1],
    [-1.02, -0.34, 0.42, 1], [1.02, -0.34, 0.42, -1],
  ],
  front: [
    [-0.96, 2.22, 0.44, 1], [0.96, 2.22, 0.44, -1],
    [-1.03, 1.64, 0.42, 1], [1.03, 1.64, 0.42, -1],
  ],
};

/* 手臂：肩 → 抓在杆上的手。手的位置**由杆算**（witchShaftY），不写死。
 * 🚨 手必须甩到裙子**外面**（x≈±0.94，那个高度的裙子只有 0.47 宽）：
 *    手若缩在身侧，会被裙子/头发吃掉，「抓着扫帚」这个信息就没了 ——
 *    而它正是「她在骑」与「她站着拿扫帚」的分水岭。 */
const WITCH_ARM = { shoulderX: 0.56, shoulderY: 0.96, r: 0.135, puffR: 0.28 };
const WITCH_HANDS = [-0.94, 0.94];

/* 围裙：贴在裙子正面的**一块曲面区域**（θ 范围 + 顶边高度 + 向下伸多深）。
 * 🚨 与龙猫的奶油肚同一个道理：围裙必须跟着裙面走，不能贴一个平面片 ——
 *    平面片在裙子的左右两侧会翘出来，且下缘会切进裙子（裙面是斜的）。
 * 🚨 下缘**不能**用「θ 比例走半圆」（`y = yTop - depth·sqrt(1-u²)`）：投影是
 *    x = 裙半径(y)·sinθ，θ 从 ±thMax 收回到 0 时 x 也收回到 0 ⇒ 围裙变成一只
 *    上宽下尖的「钥匙孔」（第一版实物）。正确做法是让**两侧也往下伸**：
 *    yBot(θ) = 最低点 + depth·(1-sideDrop)·(|θ|/thMax)²，于是三条边分别是
 *    「顶边横线 / 两侧竖边 / 中间下垂的圆底」，投影出来才是围裙那种圆盾形。 */
const WITCH_APRON = { thMax: 1.05, yTop: 0.22, depth: 1.30, sideRise: 0.20 };
/** 围裙下缘在角 θ 处的高度。2D 拼 path、3D 取样都用它。
 *  sideRise 是「两侧比中间高多少」的比例（不是「两侧往下走多少」）：
 *  侧边必须**跟着中间一起探到底**，围裙才够宽 —— 侧边一抬高，
 *  x = 裙半径(y)·sinθ 里的裙半径就变小，投影立刻收成一只尖底口袋。 */
function witchApronBot(th) {
  const A = WITCH_APRON;
  const k = Math.min(Math.abs(th) / A.thMax, 1);
  return A.yTop - A.depth + A.depth * A.sideRise * k * k;
}

const WITCH = {
  hat: '#2C2634',      // 帽 / 裙：暖黑（纯黑在小尺寸上是一块死色，布纹层次全丢）
  hatDeep: '#211C28',  // 帽檐下缘 / 裙摆缝
  hatLit: '#3A3244',   // 受光的那一道亮边（2D 没有光照，靠它拉出体积）
  hair: '#F1E6D2',
  hairDeep: '#DCCAB0',
  skin: '#F8E6DC',
  skinShade: '#EFD3C6',
  blush: '#F2A9A4',
  ink: '#33222A',
  iris: '#7C9C7C',
  irisDeep: '#5B7A60',
  white: '#FFFFFF',
  apron: '#EFE6D4',
  apronDeep: '#DCCFB6',
  stocking: '#F0E7D6',
  stripe: '#2E2836',
  shoe: '#241F2A',
  wood: '#8A6547',
  woodDeep: '#6C4D35',
  straw: '#B08B5C',
  strawDeep: '#8E6C43',
  strawLit: '#C6A47A',
};


/** 画一个羊毛卷：实心球 + 里面一道偏心的圆弧（卷进去的那一绺）。 */
function witchCurl(cx, cy, r, spin) {
  const rr = r * 0.58;
  const a0 = -0.45, a1 = 1.85;
  const P = (a) => {
    const x = spin > 0 ? cx + rr * Math.cos(a) : cx - rr * Math.cos(a);
    return pt2(x, cy + rr * Math.sin(a));
  };
  return '<circle cx="' + f3(cx) + '" cy="' + f3(cy) + '" r="' + f3(r)
    + '" fill="' + WITCH.hair + '"/>'
    + '<path d="M' + P(a0) + 'A' + f3(rr) + ' ' + f3(rr) + ' 0 0 ' + (spin > 0 ? 1 : 0)
    + ' ' + P(a1) + '" stroke="' + WITCH.hairDeep + '" stroke-width="' + f3(r * 0.13)
    + '" fill="none" stroke-linecap="round" opacity="0.85"/>';
}

function witchHairLayer(list) {
  /* 先铺一层整体底色：只画各自的圆会在重叠的凹口处露出缝里的背景色，
     一圈小月牙比「串珠」还显眼。底色 = 同一批圆，半径放大一点点 + 一个
     统一的外扩，把缝糊死。 */
  let g = '';
  for (const [x, y, r, sp] of list) {
    g += '<circle cx="' + f3(x) + '" cy="' + f3(y) + '" r="' + f3(r * 1.06)
      + '" fill="' + WITCH.hair + '"/>';
  }
  for (const [x, y, r, sp] of list) g += witchCurl(x, y, r, sp);
  return g;
}

/** 裙子的正面轮廓：左肩 → 左下摆（沿 witchDressR）→ 花瓣摆边 → 右下摆 → 右肩。 */
function witchDressPath() {
  const G = WITCH_GEO, NS = 16, NB = 30;
  let d = 'M' + pt2(-witchDressR(G.shoulderY), G.shoulderY);
  for (let i = 1; i <= NS; i++) {
    const y = G.shoulderY + (G.hemY - G.shoulderY) * (i / NS);
    d += 'L' + pt2(-witchDressR(y), y);
  }
  const rHem = witchDressR(G.hemY);
  for (let i = 1; i <= NB; i++) {
    const th = -Math.PI / 2 + (Math.PI * i) / NB;
    d += 'L' + pt2(rHem * Math.sin(th), witchHemY(th));
  }
  for (let i = NS - 1; i >= 0; i--) {
    const y = G.shoulderY + (G.hemY - G.shoulderY) * (i / NS);
    d += 'L' + pt2(witchDressR(y), y);
  }
  return d + 'Z';
}

/** 围裙：θ 从 -thMax 扫到 +thMax 的下缘（witchApronBot），再沿顶边回来。
 *  x = 裙半径(y)·sinθ ⇒ 下缘自然比上缘宽（裙子是 A 字），不用另外描宽。 */
function witchApronPath(N) {
  const A = WITCH_APRON;
  const Lp = [], Rp = [];
  for (let i = 0; i <= N; i++) {
    const th = -A.thMax + (2 * A.thMax * i) / N;
    Lp.push(th);
  }
  let d = 'M' + pt2(witchDressR(A.yTop) * Math.sin(Lp[0]), A.yTop);
  /* 左竖边 → 下缘 → 右竖边，全部沿同一条下缘函数采样 */
  for (let i = 0; i <= N; i++) {
    const th = Lp[i], yb = witchApronBot(th);
    d += 'L' + pt2(witchDressR(yb) * Math.sin(th), yb);
  }
  d += 'L' + pt2(witchDressR(A.yTop) * Math.sin(Lp[N]), A.yTop);
  return d + 'Z';
}

/** 一条腿：11 段梯形拼成条纹袜（相邻梯形共用边，不会漏缝），再加鞋。 */
function witchLeg(s) {
  const L = WITCH_LEG, out = [];
  const dy = (L.yHip - L.yAnkle) / L.bands;
  for (let i = 0; i < L.bands; i++) {
    const ya = L.yHip - dy * i, yb = ya - dy;
    const xa = s * witchLegX(ya), xb = s * witchLegX(yb);
    const ra = witchLegR(ya), rb = witchLegR(yb);
    out.push('<path d="M' + pt2(xa - ra, ya) + 'L' + pt2(xa + ra, ya)
      + 'L' + pt2(xb + rb, yb) + 'L' + pt2(xb - rb, yb) + 'Z" fill="'
      + (i % 2 ? WITCH.stripe : WITCH.stocking) + '"/>');
  }
  /* 鞋：一颗压扁的椭圆 + 一圈鞋口。脚是垂着的，所以鞋头朝下外侧一点点。 */
  const ax = s * L.xAnkle, ay = L.yAnkle;
  out.push('<ellipse cx="' + f3(ax + s * 0.03) + '" cy="' + f3(ay - 0.05)
    + '" rx="0.235" ry="0.155" transform="rotate(' + (s * 10) + ' '
    + f3(ax + s * 0.03) + ' ' + f3(ay - 0.05) + ')" fill="' + WITCH.shoe + '"/>');
  /* 鞋面（玛丽珍的那根带）：一条浅色横线，26px 下看不见，96px 上才有「这是鞋」
     的信息量 —— 与龙猫的胡须同一个定位。 */
  out.push('<path d="M' + pt2(ax - 0.17, ay + 0.045) + 'Q' + pt2(ax, ay + 0.10) + ' '
    + pt2(ax + 0.17, ay + 0.045) + '" stroke="' + WITCH.skinShade
    + '" stroke-width="0.045" fill="none" opacity="0.75"/>');
  return out.join('');
}

/** 一条手臂：泡泡袖（黑）+ 前臂（肤色粗线）+ 抓杆的手（肤色圆）。
 *  手画在杆之后 ⇒ 看起来是「握住」而不是「托在下面」。 */
function witchArm(s) {
  const A = WITCH_ARM;
  const hx = s > 0 ? WITCH_HANDS[1] : WITCH_HANDS[0];
  const hy = witchShaftY(hx);
  const sx = s * A.shoulderX, sy = A.shoulderY;
  return '<circle cx="' + f3(sx) + '" cy="' + f3(sy - 0.06) + '" r="' + f3(A.puffR)
    + '" fill="' + WITCH.hat + '"/>'
    + '<path d="M' + pt2(sx, sy - 0.04) + 'L' + pt2(hx, hy)
    + '" stroke="' + WITCH.skin + '" stroke-width="' + f3(A.r * 2)
    + '" stroke-linecap="round" fill="none"/>'
    + '<circle cx="' + f3(hx) + '" cy="' + f3(hy) + '" r="' + f3(A.r * 1.18)
    + '" fill="' + WITCH.skin + '"/>';
}

/** 帽子的锥（母线左右包络）+ 帽尖的卷须。 */
function witchHatCone() {
  const H = WITCH_HAT, N = 18;
  const Lp = [], Rp = [];
  for (let i = 0; i <= N; i++) {
    const a = witchHatAxis(i / N);
    Lp.push([a.x - a.r, a.y]); Rp.push([a.x + a.r, a.y]);
  }
  let d = 'M' + pt2(Lp[0][0], Lp[0][1]);
  for (let i = 1; i <= N; i++) d += 'L' + pt2(Lp[i][0], Lp[i][1]);
  for (let i = N - 1; i >= 0; i--) d += 'L' + pt2(Rp[i][0], Rp[i][1]);
  d += 'Z';
  /* 卷须：从帽尖出发，四段二次贝塞尔串起来的钩。 */
  const tip = witchHatAxis(1);
  const C = H.curl;
  const P = (i) => [tip.x + C[i][0], tip.y + C[i][1]];
  let q = 'M' + pt2(tip.x, tip.y);
  for (let i = 0; i < C.length - 1; i++) {
    const a = P(i), b = P(i + 1);
    q += 'Q' + pt2(a[0], a[1]) + ' ' + pt2((a[0] + b[0]) / 2 + (i % 2 ? 0.05 : -0.05),
      (a[1] + b[1]) / 2);
  }
  q += 'L' + pt2(P(C.length - 1)[0], P(C.length - 1)[1]);
  return '<path d="' + d + '" fill="' + WITCH.hat + '"/>'
    + '<path d="' + q + '" stroke="' + WITCH.hat + '" stroke-width="0.085"'
    + ' fill="none" stroke-linecap="round" stroke-linejoin="round"/>';
}

/** 帽檐：一只很扁的椭圆 + 下缘一道深色（帽檐的厚度）。
 *  没有这道深色，帽檐在浅色背景上是一条「贴纸边」，一眼假。 */
function witchHatBrim() {
  const H = WITCH_HAT;
  return '<ellipse cx="0" cy="' + f3(H.brimY) + '" rx="' + f3(H.brimRX) + '" ry="'
    + f3(H.brimRY) + '" fill="' + WITCH.hat + '"/>'
    + '<path d="M' + pt2(-H.brimRX * 0.985, H.brimY) + 'A' + f3(H.brimRX * 0.985) + ' '
    + f3(H.brimRY) + ' 0 0 0 ' + pt2(H.brimRX * 0.985, H.brimY) + '" stroke="'
    + WITCH.hatDeep + '" stroke-width="0.075" fill="none"/>'
    /* 锥底压在帽檐上的那一圈亮边：让「帽子」读成一个整体，而不是锥子插在盘子上 */
    + '<ellipse cx="0" cy="' + f3(H.baseY + 0.02) + '" rx="0.80" ry="0.13" fill="'
    + WITCH.hatLit + '"/>';
}

/** 扫帚：杆 + 绑绳 + 稻草束（扇形轮廓 + 一束发散的发丝）。 */
function witchBroomSvg() {
  const B = WITCH_BROOM;
  const t = [B.tail, B.nose];
  const dx = t[1][0] - t[0][0], dyy = t[1][1] - t[0][1];
  const len = Math.hypot(dx, dyy);
  const ux = dx / len, uy = dyy / len;
  const px = -uy, py = ux;      // 垂直方向
  const out = [];
  /* 杆：两端各一个半圆的胶囊（用 stroke-linecap="round" 就够，不用画路径轮廓） */
  out.push('<path d="M' + pt2(t[0][0], t[0][1]) + 'L' + pt2(t[1][0], t[1][1])
    + '" stroke="' + WITCH.wood + '" stroke-width="' + f3(B.rTail * 2)
    + '" stroke-linecap="round" fill="none"/>');
  /* 稻草束：从杆尾沿**同一方向**（往后）继续伸出去，末端收成一个圆头 */
  const b0 = [t[0][0] + ux * 0.02, t[0][1] + uy * 0.02];
  const b1 = [b0[0] - ux * B.bristleLen, b0[1] - uy * B.bristleLen];
  const P = (p, k) => pt2(p[0] + px * k, p[1] + py * k);
  out.push('<path d="M' + P(b0, B.bristleR0) + 'L' + P(b1, B.bristleR1)
    + 'Q' + pt2(b1[0] - ux * B.bristleR1 * 0.9, b1[1] - uy * B.bristleR1 * 0.9) + ' '
    + P(b1, -B.bristleR1) + 'L' + P(b0, -B.bristleR0) + 'Z" fill="' + WITCH.straw + '"/>');
  /* 发丝：9 根从绑绳散到末端，落在扇形里，长短略不同（等长就成了扫帚形状的刷子） */
  for (let i = 0; i < 9; i++) {
    const k = (i / 8 - 0.5) * 2;
    const kk = k * (0.86 + 0.14 * ((i * 7) % 5) / 4);
    const st = [b0[0] + px * B.bristleR0 * kk, b0[1] + py * B.bristleR0 * kk];
    const en = [b1[0] + px * B.bristleR1 * kk * 1.02, b1[1] + py * B.bristleR1 * kk * 1.02];
    out.push('<path d="M' + pt2(st[0], st[1]) + 'L' + pt2(en[0], en[1]) + '" stroke="'
      + (i % 3 === 0 ? WITCH.strawLit : WITCH.strawDeep) + '" stroke-width="0.042"'
      + ' stroke-linecap="round" opacity="0.55"/>');
  }
  /* 绑绳：三道缠绳，位置在杆尾往里一点 */
  for (let i = 0; i < 3; i++) {
    const p = [b0[0] + ux * (0.03 + i * 0.085), b0[1] + uy * (0.03 + i * 0.085)];
    out.push('<path d="M' + P(p, B.bristleR0 * 0.95) + 'L' + P(p, -B.bristleR0 * 0.95)
      + '" stroke="' + WITCH.woodDeep + '" stroke-width="0.048"/>');
  }
  return out.join('');
}

/** 五官（2D）：这与 3D 是同一张脸。半睁的上眼皮 + 绿色大眼 + 嘟嘴 + 腮红。
 *  🚨 上眼皮那道粗弧是「魔女」的表情来源：去掉就变成一只呆萌娃娃，
 *    所以它比瞳孔还重要（参考图就是一双「不太高兴」的绿眼睛）。 */
function witchFaceParts(cx, cy, R) {
  const x = (k) => cx + k * R, y = (k) => cy + k * R;
  const g = [];
  /* 腮红：先铺，压在眼睛下面 */
  for (const s of [-1, 1]) {
    g.push('<ellipse cx="' + f3(x(s * 0.64)) + '" cy="' + f3(y(-0.26)) + '" rx="'
      + f3(0.215 * R) + '" ry="' + f3(0.125 * R) + '" fill="' + WITCH.blush
      + '" opacity="0.55"/>');
  }
  for (const s of [-1, 1]) {
    const ex = x(s * 0.40), ey = y(-0.04);
    g.push('<ellipse cx="' + f3(ex) + '" cy="' + f3(ey) + '" rx="' + f3(0.285 * R)
      + '" ry="' + f3(0.305 * R) + '" fill="' + WITCH.white + '"/>');
    /* 虹膜：先一圈深绿当边，再一层浅绿 → 小尺寸下才有「绿眼睛」的色块，
       单一绿色在 26px 上会和眼白糊成一团浅灰。 */
    g.push('<circle cx="' + f3(ex) + '" cy="' + f3(ey - 0.01 * R) + '" r="' + f3(0.205 * R)
      + '" fill="' + WITCH.irisDeep + '"/>');
    g.push('<circle cx="' + f3(ex) + '" cy="' + f3(ey - 0.01 * R) + '" r="' + f3(0.175 * R)
      + '" fill="' + WITCH.iris + '"/>');
    g.push('<circle cx="' + f3(ex) + '" cy="' + f3(ey - 0.015 * R) + '" r="' + f3(0.098 * R)
      + '" fill="' + WITCH.ink + '"/>');
    g.push('<circle cx="' + f3(ex - 0.062 * R) + '" cy="' + f3(ey + 0.075 * R) + '" r="'
      + f3(0.055 * R) + '" fill="' + WITCH.white + '"/>');
    g.push('<circle cx="' + f3(ex + 0.062 * R) + '" cy="' + f3(ey - 0.05 * R) + '" r="'
      + f3(0.028 * R) + '" fill="' + WITCH.white + '"/>');
    /* 上眼皮：一条从上眼缘盖下来的粗弧（「半睁」就是这个弧压出来的），
       外侧再多一根上挑的睫毛。 */
    g.push('<path d="M' + pt2(x(s * 0.135), y(0.03)) + 'Q' + pt2(ex, y(0.30)) + ' '
      + pt2(x(s * 0.685), y(0.055)) + '" stroke="' + WITCH.ink + '" stroke-width="'
      + f3(0.072 * R) + '" fill="none" stroke-linecap="round"/>');
    g.push('<path d="M' + pt2(x(s * 0.66), y(0.085)) + 'L' + pt2(x(s * 0.80), y(0.175))
      + '" stroke="' + WITCH.ink + '" stroke-width="' + f3(0.045 * R)
      + '" fill="none" stroke-linecap="round"/>');
    /* 眉：细、淡、离眼睛远，眉头略挑（不高兴的不在眉，在眼皮） */
    g.push('<path d="M' + pt2(x(s * 0.20), y(0.44)) + 'Q' + pt2(x(s * 0.44), y(0.50)) + ' '
      + pt2(x(s * 0.64), y(0.47)) + '" stroke="' + WITCH.hairDeep + '" stroke-width="'
      + f3(0.038 * R) + '" fill="none" stroke-linecap="round"/>');
  }
  /* 嘴：一个很小的「撇嘴」—— 两端低、中间高（y 向上，所以中间 y 更大）。
     🚨 别画成 ω 微笑：参考图是嘟着的，笑口一出来就是另一只吉祥物了。 */
  g.push('<path d="M' + pt2(x(-0.105), y(-0.545)) + 'Q' + pt2(0, y(-0.475)) + ' '
    + pt2(x(0.105), y(-0.545)) + '" stroke="' + WITCH.ink + '" stroke-width="'
    + f3(0.045 * R) + '" fill="none" stroke-linecap="round"/>');
  return g.join('');
}

/** 魔女的头（不含帽与发）：肤色圆 + 一点点下巴阴影。 */
function witchHeadSvg() {
  const G = WITCH_GEO, y = (k) => G.headY + k * G.headR;
  return '<circle cx="0" cy="' + f3(G.headY) + '" r="' + f3(G.headR) + '" fill="'
    + WITCH.skin + '"/>'
    + '<path d="M' + pt2(-0.60, y(-0.60)) + 'Q' + pt2(0, y(-0.96)) + ' '
    + pt2(0.60, y(-0.60)) + '" stroke="' + WITCH.skinShade + '" stroke-width="0.05"'
    + ' fill="none" opacity="0.5"/>';
}

/** 整只魔女。构图：横铺，扫帚从左后下的稻草到右前上的杆尖，
 *  她从中间跨坐在杆上、双腿垂在杆的两侧。 */
function witchFull(size) {
  /* 一次性把「单位空间」映射进 48×48：先居中缩放，y 翻转。
     scale(S, -S) 负责翻转 ⇒ path 里所有数字都是「y 向上」的常规数学坐标。 */
  const S = 6.15, CU = [-0.76, 1.12];
  const tf = 'translate(24 24) scale(' + S + ' ' + (-S) + ') translate('
    + f3(-CU[0]) + ' ' + f3(-CU[1]) + ')';
  /* 🚨 动画必须挂在**里层** <g> 上：外层 <g> 带着 transform 属性，而 CSS 的
     transform 会覆盖表现属性 —— 挂在外层上会把这层 translate+scale 整个吃掉，
     整只魔女会缩成 1:1 堆在角落里。 */
  return '<svg class="witch-mascot witch-mascot--full" viewBox="0 0 48 48"'
    + ' width="' + size + '" height="' + size + '" aria-hidden="true">'
    + '<g transform="' + tf + '">'
    + '<g class="witch-ride">'
    /* ① 后层头发：决定整只的剪影，也是唯一「在身后」的东西 */
    + '<g class="witch-hair witch-hair--back">' + witchHairLayer(WITCH_CURLS.back) + '</g>'
    /* ② 扫帚：**在头发之后、裙子之前**。
       🚨 顺序是本形象的关键，不是随手排的：她坐在杆上 ⇒ 杆的中段必须被裙子盖住
       （画在裙子之后就成了「抱着一根棍子」）；而她的头发是垂在**身后**的 ⇒ 杆在
       两侧要从头发**前面**过（画在头发之前，杆就被头发吃掉，两只手抓着空气）。
       画反的两种错法第一版都踩过。 */
    + '<g class="witch-broom">' + witchBroomSvg() + '</g>'
    /* ③ 腿：在扫帚之前（垂在杆外侧）、裙子之前画（上半截被裙摆压住）——
       画在裙子之后就是「条纹袜盖在黑裙子上」，一眼假。 */
    + '<g class="witch-legs">' + witchLeg(-1) + witchLeg(1) + '</g>'
    /* ④ 裙子 + 围裙 */
    + '<g class="witch-skirt">'
    + '<path d="' + witchDressPath() + '" fill="' + WITCH.hat + '"/>'
    + '<path d="' + witchApronPath(22) + '" fill="' + WITCH.apron + '"/>'
    + '<path d="' + witchApronPath(22) + '" fill="none" stroke="' + WITCH.apronDeep
    + '" stroke-width="0.03" opacity="0.6"/>'
    + '</g>'
    /* ⑤ 前层头发：垂在肩上的那一绺，压住裙子 */
    + '<g class="witch-hair witch-hair--front">' + witchHairLayer(WITCH_CURLS.front) + '</g>'
    /* ⑥ 手臂 + 抓杆的手（手画在杆之后 ⇒ 看起来是握住） */
    + '<g class="witch-arm witch-arm-l">' + witchArm(-1) + '</g>'
    + '<g class="witch-arm witch-arm-r">' + witchArm(1) + '</g>'
    /* ⑦ 头 + 脸 */
    + '<g class="witch-head">' + witchHeadSvg()
    + witchFaceParts(0, WITCH_GEO.headY, WITCH_GEO.headR) + '</g>'
    /* ⑧ 帽子最后：帽檐要压住额头（和 3D 里帽檐切进脑袋是同一件事） */
    + '<g class="witch-hat">' + witchHatCone() + witchHatBrim() + '</g>'
    + '</g></g></svg>';
}

/** 紧凑形态（26px 消息头像）：只留「帽子 + 一团卷发 + 一张脸 + 杆横过下缘」。
 *  🚨 26px 下整只魔女只剩一团黑白灰，唯一能认出来的三样是：
 *    尖帽（带卷须）、蓬松的奶油色卷发、一双绿眼睛。
 *    外加**杆横过画面下缘**这一笔 —— 它是「这个形象骑扫帚」最省笔画的提示。 */
function witchFace(size) {
  const S = 10.8, G = WITCH_GEO;
  const tf = 'translate(24 32) scale(' + S + ' ' + (-S) + ') translate(0 ' + f3(-G.headY) + ')';
  return '<svg class="witch-mascot witch-mascot--face" viewBox="0 0 48 48"'
    + ' width="' + size + '" height="' + size + '" aria-hidden="true">'
    + '<g transform="' + tf + '">'
    + '<g class="witch-ride">'
    + '<g class="witch-hair witch-hair--back">' + witchHairLayer(WITCH_CURLS.back) + '</g>'
    + '<g class="witch-broom">' + witchBroomSvg() + '</g>'
    + '<g class="witch-hair witch-hair--front">' + witchHairLayer(WITCH_CURLS.front) + '</g>'
    + '<g class="witch-head">' + witchHeadSvg()
    + witchFaceParts(0, G.headY, G.headR) + '</g>'
    + '<g class="witch-hat">' + witchHatCone() + witchHatBrim() + '</g>'
    + '</g></g></svg>';
}

/* ============================================================
 * ⑥ 煤炭精灵 soot（黑毛球 + 大白眼 + 草帽）
 * ------------------------------------------------------------
 * 参考图是一只毛毡挂件：**毛茸茸的黑球**、两只各占半张脸的大白眼、
 * 一顶编织草帽（帽檐比球还宽一点），外加四根细长的深灰四肢（每根末端三个指头）。
 * （2026-10-25：帽尖那圈白色挂环按用户要求撤掉 —— 它看起来像「帽子上多了颗
 *    扣子」，撤掉后才是「一只戴草帽的黑毛球」。摆动枢轴随之挪到帽尖。）
 *
 * 与龙猫同一套做法：几何常量全部 export，3D 直接 import，改形状只改这一处。
 * 🚨 这个形象的辨识度**几乎全在「两只大白眼的间距 + 草帽的宽度」**上：
 *    眼白缩小 / 分开 ⇒ 变成一盘煤球；草帽收窄 ⇒ 变成一坨黑毛。
 * 🚨 黑球千万别画成纯 #000：纯黑在深色主题的悬浮球上会和背景糊成一片，
 *    给到 #1E1E22 才能在灰底上看出「一团毛」的边。
 * ============================================================ */

/* ============================================================
 * 模型 ⑤：魔女（骑着扫帚飞）
 * ============================================================ */
/* 配色与上面 2D 的 WITCH 表逐色对齐（2D 是回退形态，漂了就成了两个人）。 */
const WC = {
  hat: 0x2C2634,
  hatDeep: 0x211C28,
  hair: 0xF1E6D2,
  hairDeep: 0xDCCAB0,
  skin: 0xF8E6DC,
  blush: 0xF2A9A4,
  ink: 0x33222A,
  iris: 0x7C9C7C,
  irisDeep: 0x5B7A60,
  white: 0xFFFFFF,
  apron: 0xEFE6D4,
  stocking: 0xF0E7D6,
  stripe: 0x2E2836,
  shoe: 0x241F2A,
  wood: 0x8A6547,
  woodDeep: 0x6C4D35,
  straw: 0xB08B5C,
  strawDeep: 0x8E6C43,
  strawLit: 0xC6A47A,
};

/** r(y) 的差商（裙面法线要用）。写在文件级而不是内联：3 处会用到，
 *  内联三次就是三份可能漂开的实现。 */
function witchDR(y) {
  const h = 0.01;
  return (witchDressR(y + h) - witchDressR(y - h)) / (2 * h);
}

/** 裙身曲面（含花瓣摆边）：θ 从 +z 起算绕 Y 一周，下沿取 witchHemY(θ)。
 *  🚨 这是本模型唯一「必须自己写 BufferGeometry」的地方：LatheGeometry 的
 *  下沿是**一圈等高**的，做不出花瓣边。做法是让母线长度随 θ 变（y 从肩线
 *  插值到 hemY(θ)），半径仍取 witchDressR(y) —— 所以侧影与 2D 的
 *  witchDressPath 逐点同源。 */
function witchDressGeometry(T, seg) {
  const G = WITCH_GEO, N = seg || 64, M = 20;
  const pos = [], idx = [];
  for (let i = 0; i <= N; i++) {
    const th = (i / N) * Math.PI * 2;
    const hem = witchHemY(th);
    for (let j = 0; j <= M; j++) {
      const y = G.shoulderY + (hem - G.shoulderY) * (j / M);
      const r = witchDressR(y);
      pos.push(r * Math.sin(th), y, r * Math.cos(th));
    }
  }
  for (let i = 0; i < N; i++) {
    for (let j = 0; j < M; j++) {
      const a = i * (M + 1) + j, b = a + M + 1;
      /* 绕序 (a, a+1, b)：θ 增方向 × 向下方向 = 朝外（另一序会里外翻，
         在 toon 材质下表现为整条裙子发黑） */
      idx.push(a, a + 1, b, b, a + 1, b + 1);
    }
  }
  const g = new T.BufferGeometry();
  g.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
  g.setIndex(idx);
  g.computeVertexNormals();
  return g;
}

/** 围裙：裙面上的一块**曲面区域**（θ ∈ ±thMax，下缘取 witchApronBot），
 *  沿法线外扩 0.012。与龙猫的奶油肚同一套路 —— 贴平面片会在裙子的左右
 *  两侧翘出来。下缘的形状函数与 2D 的 witchApronPath 是同一个
 *  （两侧也往下伸 ⇒ 投影是圆盾形，不是上宽下尖的钥匙孔）。 */
function witchApronGeometry(T) {
  const A = WITCH_APRON, NU = 28, NV = 12, OFF = 0.012;
  const pos = [], idx = [];
  for (let i = 0; i <= NU; i++) {
    const th = -A.thMax + (2 * A.thMax * i) / NU;
    const yBot = witchApronBot(th);
    for (let j = 0; j <= NV; j++) {
      const y = A.yTop + (yBot - A.yTop) * (j / NV);
      const r = witchDressR(y) + OFF;
      pos.push(r * Math.sin(th), y, r * Math.cos(th));
    }
  }
  for (let i = 0; i < NU; i++) {
    for (let j = 0; j < NV; j++) {
      const a = i * (NV + 1) + j, b = a + NV + 1;
      idx.push(a, a + 1, b, b, a + 1, b + 1);
    }
  }
  const g = new T.BufferGeometry();
  g.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
  g.setIndex(idx);
  g.computeVertexNormals();
  return g;
}

/** 帽锥：母线按 witchHatAxis 回转、顶点按同一个 bendX 往 +x 推歪。
 *  与 2D 的 witchHatCone（母线的左右包络）是同一条曲线 —— 帽尖往哪边甩、
 *  甩多少，两边只有一个答案。 */
function witchHatGeometry(T) {
  const N = 36, M = 26;
  const pos = [], idx = [];
  for (let i = 0; i <= N; i++) {
    const a = witchHatAxis(i / N);
    for (let j = 0; j <= M; j++) {
      const th = (j / M) * Math.PI * 2;
      pos.push(a.x + a.r * Math.sin(th), a.y, a.r * Math.cos(th));
    }
  }
  for (let i = 0; i < N; i++) {
    for (let j = 0; j < M; j++) {
      const a = i * (M + 1) + j, b = a + M + 1;
      idx.push(a, a + 1, b, b, a + 1, b + 1);
    }
  }
  const g = new T.BufferGeometry();
  g.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
  g.setIndex(idx);
  g.computeVertexNormals();
  return g;
}

/** 头发卷在 z 上的位置：外圈往两侧贴（|x| 大 ⇒ z 接近 0），中间往脑后走。
 *  没有这一步，所有球都在 z=0 的平面上 ⇒ 正面看是一团，侧面看是一块板。 */
function witchCurlZ(x, back) {
  const k = Math.min(Math.abs(x) / 2.2, 1);
  return back ? -0.34 * Math.sqrt(Math.max(1 - k * k, 0)) - 0.06 : 0.30;
}

function buildWitchView(T) {
  const { toon } = makeToonKit(T);
  const { ball, ellip } = meshKit(T);
  const B = WITCH_BROOM, G = WITCH_GEO, L = WITCH_LEG;

  const group = new T.Group();
  /* rideGroup 的原点在扫帚杆中点 = 2D 的原点。整只的「飞」动做在这一层，
     杆 / 身体 / 帽子一起晃 —— 她是在飞，不是站在地上呼吸。 */
  const ride = new T.Group();
  group.add(ride);

  /* ---------------- 扫帚 ---------------- */
  const p0 = new T.Vector3(B.tail[0], B.tail[1], 0);
  const p1 = new T.Vector3(B.nose[0], B.nose[1], 0);
  const dir = p1.clone().sub(p0);
  const shaftLen = dir.length();
  const shaft = new T.Mesh(
    new T.CylinderGeometry(B.rNose, B.rTail, shaftLen, 12), toon(WC.wood));
  shaft.position.copy(p0).addScaledVector(dir, 0.5);
  shaft.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), dir.clone().normalize());
  ride.add(shaft);

  /* 稻草束：母线 = 从绑绳处张开到末端 + 一个四分之一圆收成圆头。
     🚨 别用 CylinderGeometry 直接收 —— 圆柱的端面是**平的**，扫帚头会变成
     一把切齐的刷子；圆头是靠母线自己转弯收出来的。 */
  const back = dir.clone().normalize().negate();
  const b0 = p0.clone().addScaledVector(back, 0.02);
  const bLen = B.bristleLen, bR1 = B.bristleR1;
  const prof = [];
  for (let i = 0; i <= 12; i++) {
    const t = i / 12;
    prof.push(new T.Vector2(
      B.bristleR0 + (bR1 - B.bristleR0) * Math.pow(t, 0.55), t * bLen * 0.84));
  }
  for (let i = 1; i <= 5; i++) {
    const a = (i / 5) * Math.PI / 2;
    prof.push(new T.Vector2(bR1 * Math.cos(a), bLen * 0.84 + bLen * 0.16 * Math.sin(a)));
  }
  const bristle = new T.Mesh(new T.LatheGeometry(prof, 20), toon(WC.straw));
  bristle.position.copy(b0);
  /* Lathe 沿 +y 生成；母线的 +y 要指向「杆尾往外」的方向 */
  bristle.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), back.clone());
  /* 压扁一点点（z 方向 0.86）：圆管的扫帚头像一根玉米棒，扁一点才像一束草 */
  bristle.scale.z = 0.86;
  ride.add(bristle);

  /* 发丝：12 根细柱，从绑绳处散到末端的外圈，落在稻草束里 */
  const perpA = new T.Vector3(0, 0, 1);
  for (let k = 0; k < 12; k++) {
    const a = (k / 12) * Math.PI * 2;
    const r0 = B.bristleR0 * 0.9, r1 = bR1 * 0.86;
    const s0 = b0.clone()
      .addScaledVector(perpA, Math.cos(a) * r0)
      .addScaledVector(new T.Vector3(0, 1, 0), Math.sin(a) * r0);
    const s1 = b0.clone().addScaledVector(back, bLen * 0.96)
      .addScaledVector(perpA, Math.cos(a) * r1)
      .addScaledVector(new T.Vector3(0, 1, 0), Math.sin(a) * r1);
    const dv = s1.clone().sub(s0);
    const m = new T.Mesh(
      new T.CylinderGeometry(0.028, 0.022, dv.length(), 5),
      toon(k % 3 === 0 ? WC.strawLit : WC.strawDeep));
    m.position.copy(s0).addScaledVector(dv, 0.5);
    m.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), dv.clone().normalize());
    ride.add(m);
  }
  /* 绑绳：三道缠绳 */
  for (let i = 0; i < 3; i++) {
    const ring = new T.Mesh(
      new T.TorusGeometry(B.bristleR0 * 1.02, 0.026, 6, 16), toon(WC.woodDeep));
    ring.position.copy(b0).addScaledVector(back, -0.04 - i * 0.085);
    ring.quaternion.setFromUnitVectors(new T.Vector3(0, 0, 1), back.clone());
    ring.scale.y = 0.86;
    ride.add(ring);
  }

  /* ---------------- 裙子 + 围裙 ---------------- */
  const dress = new T.Mesh(witchDressGeometry(T), toon(WC.hat));
  dress.material.side = T.DoubleSide;   // 花瓣摆边从下往上看得到内壁
  ride.add(dress);
  ride.add(new T.Mesh(witchApronGeometry(T), toon(WC.apron)));

  /* ---------------- 腿（条纹袜）+ 鞋 ---------------- */
  /* 两条腿都放在 z=+0.22（**身前**）：真实的跨骑是一腿一侧，但那样正面看
     两条腿完全重叠、只剩一条。参考二维插画的做法，两腿并排垂在杆的前侧。 */
  const LEG_Z = 0.22;
  const legGroups = [];
  for (const s of [-1, 1]) {
    const lg = new T.Group();
    lg.position.set(0, 0, LEG_Z);
    const dy = (L.yHip - L.yAnkle) / L.bands;
    for (let i = 0; i < L.bands; i++) {
      const ya = L.yHip - dy * i, yb = ya - dy;
      const A = new T.Vector3(s * witchLegX(ya), ya, 0);
      const Bv = new T.Vector3(s * witchLegX(yb), yb, 0);
      const dv = Bv.clone().sub(A);
      const m = new T.Mesh(
        new T.CylinderGeometry(witchLegR(yb), witchLegR(ya), dv.length(), 12),
        toon(i % 2 ? WC.stripe : WC.stocking));
      m.position.copy(A).addScaledVector(dv, 0.5);
      m.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), dv.clone().normalize());
      lg.add(m);
    }
    /* 鞋：一颗压扁的椭球 + 一小截跟 */
    lg.add(ellip(0.20, toon(WC.shoe), s * (L.xAnkle + 0.03), L.yAnkle - 0.06, 0.02,
      1.18, 0.78, 1.0));
    lg.add(ellip(0.075, toon(WC.shoe), s * (L.xAnkle + 0.09), L.yAnkle - 0.16, 0.02,
      0.8, 1.0, 0.9));
    ride.add(lg);
    legGroups.push(lg);
  }

  /* ---------------- 手臂 + 抓杆的手 ---------------- */
  const A_ = WITCH_ARM;
  const armPivots = [];
  for (const s of [-1, 1]) {
    const hx = s > 0 ? WITCH_HANDS[1] : WITCH_HANDS[0];
    const hy = witchShaftY(hx);
    const sh = new T.Vector3(s * A_.shoulderX, A_.shoulderY, 0.16);
    const hd = new T.Vector3(hx, hy, 0.12);
    const g = new T.Group();
    g.position.copy(sh);
    const dv = hd.clone().sub(sh);
    const m = new T.Mesh(
      new T.CylinderGeometry(A_.r * 0.86, A_.r, dv.length(), 10), toon(WC.skin));
    m.position.copy(dv).multiplyScalar(0.5);
    m.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), dv.clone().normalize());
    g.add(m);
    /* 泡泡袖：一颗压扁的黑球，位置略高于肩（袖子是「罩」在肩上的） */
    g.add(ellip(A_.puffR, toon(WC.hat), s * -0.02, 0.02, 0.02, 1.0, 0.92, 1.0));
    ride.add(g);
    /* 手：单独挂在杆上（不随手臂 group 动），保证它永远咬在杆上 */
    const hand = ball(A_.r * 1.2, toon(WC.skin), hx, hy, 0.12);
    ride.add(hand);
    armPivots.push(g);
  }

  /* ---------------- 头 + 脸 ---------------- */
  /* 脸在**球面**上 ⇒ 用「半埋的透镜」贴法（与龙猫同一套判据）：眼白中心埋进
     头里，只露一层鼓包，再多层叠出虹膜 / 瞳孔 / 高光。薄片贴法会得到两片
     悬空的圆形贴纸。 */
  const headG = new T.Group();
  headG.position.set(0, G.headY, 0);
  ride.add(headG);
  headG.add(ball(G.headR, toon(WC.skin), 0, 0, 0));
  /* 脖子：一截很短的圆柱。头球最底只剩一个点，裙子顶面在下面 —— 没有它，
     侧面看头是「悬」在裙子上的。整根被头发盖住，看不到。 */
  const neck = new T.Mesh(new T.CylinderGeometry(0.24, 0.26, 0.34, 12), toon(WC.skin));
  neck.position.set(0, -0.98, 0);
  headG.add(neck);

  /** 贴到头部球面上，返回一个在该点、+z 朝外的 group。
   *  yaw 压小横向转折（两边各按自己的法线转 ⇒ 眼神发散）。 */
  const anchorFace = (ax, ay, yaw) => {
    const g = new T.Group();
    const R = G.headR;
    const z = Math.sqrt(Math.max(R * R - ax * ax - ay * ay, 0));
    g.position.set(ax, ay, z);
    const n = new T.Vector3(ax, ay, z).normalize();
    g.lookAt(ax + n.x * yaw, ay + n.y, z + n.z);
    return g;
  };

  const makeEye = (s) => {
    const g = anchorFace(s * 0.40, -0.04, 0.40);
    g.add(ellip(0.30, toon(WC.white), 0, 0, -0.075, 1.0, 1.06, 0.52));
    /* 虹膜：深绿一圈 + 浅绿一层。单色在 64px 上会糊成灰白 —— 绿眼睛是这个
       形象的第二识别点（第一是尖帽）。 */
    const rim = new T.Mesh(new T.CylinderGeometry(0.205, 0.205, 0.03, 24), toon(WC.irisDeep));
    rim.rotation.x = Math.PI / 2; rim.position.set(0, -0.012, 0.055); g.add(rim);
    const iris = new T.Mesh(new T.CylinderGeometry(0.172, 0.172, 0.03, 24), toon(WC.iris));
    iris.rotation.x = Math.PI / 2; iris.position.set(0, -0.012, 0.070); g.add(iris);
    const pupil = new T.Mesh(new T.CylinderGeometry(0.098, 0.098, 0.03, 20), toon(WC.ink));
    pupil.rotation.x = Math.PI / 2; pupil.position.set(0, -0.018, 0.082); g.add(pupil);
    g.add(ball(0.052, toon(WC.white), -0.058, 0.072, 0.098));
    g.add(ball(0.026, toon(WC.white), 0.058, -0.048, 0.098));
    /* 上眼皮：一条贴着眼球上缘的粗管。**半睁的表情全靠它** ——
       去掉就是一只呆萌娃娃，加上才是参考图里那个「不太高兴」的魔女。 */
    const lid = new T.CatmullRomCurve3([
      new T.Vector3(-0.275, 0.085, 0.095),
      new T.Vector3(-0.13, 0.215, 0.135),
      new T.Vector3(0, 0.245, 0.145),
      new T.Vector3(0.13, 0.215, 0.135),
      new T.Vector3(0.275, 0.085, 0.095),
    ]);
    g.add(new T.Mesh(new T.TubeGeometry(lid, 16, 0.036, 6, false), toon(WC.ink)));
    g.userData.pupil = pupil;
    g.userData.iris = [rim, iris];
    return g;
  };
  const eyeL = makeEye(-1), eyeR = makeEye(1);
  headG.add(eyeL); headG.add(eyeR);

  /* 腮红：压扁的椭球，半埋在脸上 */
  for (const s of [-1, 1]) {
    const g = anchorFace(s * 0.60, -0.27, 0.5);
    g.add(ellip(0.17, toon(WC.blush), 0, 0, -0.10, 1.24, 0.74, 0.45));
    headG.add(g);
  }

  /* 嘴：一条「两端低、中间高」的短弧（撇嘴）。用同一条二次贝塞尔扫管，
     节点 / 控制点与 2D 的 witchFaceParts 逐个对齐。 */
  const mouthG = anchorFace(0, -0.545, 1);
  const mouthCurve = new T.QuadraticBezierCurve3(
    new T.Vector3(-0.105, 0, 0), new T.Vector3(0, 0.07, 0), new T.Vector3(0.105, 0, 0));
  const mouth = new T.Mesh(new T.TubeGeometry(mouthCurve, 14, 0.019, 6, false), toon(WC.ink));
  mouth.position.z = 0.02;
  mouthG.add(mouth);
  headG.add(mouthG);

  /* ---------------- 头发 ---------------- */
  /* 每个卷是一颗球（20×14 段足够：球面在 toon 8 档灰下的明暗关系才是「羊毛」
     的关键，不是细分）。位置表直接来自 WITCH_CURLS —— 2D/3D 是同一批坐标。 */
  const hairGroups = [];
  const hairSphere = (x, y, r, z) => {
    const m = new T.Mesh(new T.SphereGeometry(r, 20, 14), toon(WC.hair));
    m.position.set(x, y, z);
    /* 每颗微微压扁并错开朝向：正球串起来像葡萄，压扁 0.93 才像一团团毛线 */
    m.scale.set(1.0, 0.94, 0.96);
    m.rotation.y = x * 0.7;
    return m;
  };
  const hairBack = new T.Group();
  /* 底层「发团」：一颗压扁的大椭球，把球与球之间的缝填死。
     🚨 这是 2D 那招（先铺一圈放大 1.06 的底圆）的 3D 版：没有它，16 颗球
     各自受光 ⇒ 读成「一串葡萄」而不是「一团羊毛」（第一版实物）。
     椭球始终在球的**内侧**（±1.78 < 球外缘 2.15），所以轮廓上的凸起仍由球提供。 */
  const hairVol = ball(1.0, toon(WC.hair), 0, 1.06, -0.52);
  hairVol.scale.set(1.80, 1.88, 0.42);
  hairBack.add(hairVol);
  const curlJit = (i) => 0.92 + 0.05 * ((i * 7) % 4);   // 0.92 / 0.97 / 1.02 / 1.07
  WITCH_CURLS.back.forEach(([x, y, r], i) => {
    const z = witchCurlZ(x, true) + 0.05 * (((i * 5) % 3) - 1);
    hairBack.add(hairSphere(x, y, r * curlJit(i), z));
  });
  /* 脑后的「底发」：半球盖住后脑勺，不然转头时露出一块头皮 */
  const cap = new T.Mesh(
    new T.SphereGeometry(G.headR * 1.07, 28, 18, 0, Math.PI * 2, 0, Math.PI * 0.62),
    toon(WC.hair));
  cap.position.set(0, G.headY - 0.02, -0.06);
  cap.rotation.x = -0.10;
  hairBack.add(cap);
  ride.add(hairBack);

  const hairFront = new T.Group();
  WITCH_CURLS.front.forEach(([x, y, r], i) => {
    hairFront.add(hairSphere(x, y, r * curlJit(i + 2), witchCurlZ(x, false)));
  });
  ride.add(hairFront);

  /* ---------------- 帽子 ---------------- */
  const hatG = new T.Group();
  const hatTilt = new T.Group();
  hatTilt.position.y = WITCH_HAT.brimY;
  /* 🚨 帽檐必须**前倾** ≈0.17 rad（约 10°）。水平机位看一只平放的圆盘，看到的
     是一条线 —— 第一版实物里帽檐成了一道黑箍，像顶了个光圈。
     2D 把帽檐画成 ry/rx = 0.44/2.15 = 0.205 的椭圆，等价于「从上方 11.8° 看」；
     3D 用同一个俯仰角把那个视角找回来，两套图才是同一顶帽子。 */
  hatTilt.rotation.x = 0.22;
  hatG.add(hatTilt);
  /* 帽檐：一只很扁的圆柱，z 压到 brimRY/brimRX（与 2D 椭圆同一条长短轴比） */
  const brim = new T.Mesh(
    new T.CylinderGeometry(WITCH_HAT.brimRX, WITCH_HAT.brimRX * 1.02, 0.09, 48),
    toon(WC.hat));
  brim.scale.z = WITCH_HAT.brimRY / WITCH_HAT.brimRX;
  hatTilt.add(brim);
  /* 帽檐下缘的暗色：2D 靠一道深色弧，3D 靠这一个薄环 —— 没有它帽檐在
     浅底上就是一片「贴纸黑」。 */
  const brimEdge = new T.Mesh(
    new T.TorusGeometry(WITCH_HAT.brimRX * 0.99, 0.035, 6, 40), toon(WC.hatDeep));
  brimEdge.rotation.x = Math.PI / 2;
  brimEdge.position.y = -0.05;
  brimEdge.scale.z = 0.92;
  hatTilt.add(brimEdge);
  const coneGeo = witchHatGeometry(T);
  coneGeo.translate(0, -WITCH_HAT.brimY, 0);   // 母线的 y 是绝对高度 → 换到 hatTilt 局部
  const cone = new T.Mesh(coneGeo, toon(WC.hat));
  cone.material.side = T.DoubleSide;
  hatTilt.add(cone);
  /* 帽尖的卷须：沿 2D 那四个点（相对帽尖）扫一根管 */
  const H = WITCH_HAT, tip = witchHatAxis(1);
  const curlPts = [new T.Vector3(tip.x, tip.y - H.brimY, 0)];
  for (const [cx, cy] of H.curl) {
    curlPts.push(new T.Vector3(tip.x + cx, tip.y + cy - H.brimY, 0));
  }
  const curlCurve = new T.CatmullRomCurve3(curlPts);
  hatTilt.add(new T.Mesh(new T.TubeGeometry(curlCurve, 26, 0.052, 7, false), toon(WC.hat)));
  ride.add(hatG);

  /* ---------------- 场景 ---------------- */
  const scene = new T.Scene();
  scene.add(group);
  lightScene(T, scene);
  const { camera } = frameCamera(T, group);
  /* 不给落地阴影：她是在**飞**。给了影子反而像站在地上举着扫帚。 */

  let blinkAt = 1.1, blinkStart = -1;
  const hairBaseY = [hairBack.position.y, hairFront.position.y];

  return {
    scene, camera, group,
    update(t, dt, curX, curY) {
      /* 飞行：上下浮 + 轻微俯仰 + 绕 Y 的缓慢转身。幅度都比小熊大 ——
         熊是坐着的，魔女是在飞的，同一套呼吸幅度就「飞不动」了。 */
      const bob = Math.sin(t * 1.15);
      ride.position.y = 0.10 * bob + 0.02 * Math.sin(t * 2.3);
      ride.rotation.z = 0.045 * Math.sin(t * 1.15 + 0.5);
      ride.rotation.x = 0.03 * Math.sin(t * 0.9);
      group.rotation.y = 0.16 * Math.sin(t * 0.42);

      /* 头发：整体上下错相位飘（前后两层反相才像「被风带着」而不是整体升降） */
      hairBack.position.y = hairBaseY[0] + 0.035 * Math.sin(t * 1.7);
      hairFront.position.y = hairBaseY[1] + 0.030 * Math.sin(t * 1.7 + Math.PI);
      hairBack.rotation.z = 0.020 * Math.sin(t * 1.1);
      hairFront.rotation.z = 0.024 * Math.sin(t * 1.3 + 1.0);

      /* 腿：垂着的时候前后轻晃（绕髋），幅度小 —— 甩大了像在蹬自行车 */
      legGroups[0].rotation.x = 0.055 * Math.sin(t * 1.25);
      legGroups[1].rotation.x = 0.055 * Math.sin(t * 1.25 + 0.7);

      /* 帽子：跟着飞行节奏轻轻前后点 */
      hatG.rotation.z = 0.014 * Math.sin(t * 1.15 + 0.3);

      /* 手臂：抓杆的手不动，肩微微起伏（否则整条胳膊像焊在杆上） */
      armPivots[0].rotation.x = 0.03 * Math.sin(t * 1.25 + 0.4);
      armPivots[1].rotation.x = 0.03 * Math.sin(t * 1.25 + 1.2);

      /* 瞳孔追指针（幅度比龙猫还小：脸小，动多了像在扫视） */
      const px = curX * 0.026, py = -curY * 0.022;
      for (const e of [eyeL, eyeR]) {
        const p = e.userData.pupil;
        if (p) { p.position.x = px; p.position.y = -0.018 + py; }
        const ir = e.userData.iris || [];
        for (const m of ir) { m.position.x = px * 0.9; m.position.y = -0.012 + py * 0.9; }
      }

      /* 眨眼：整组压扁（三层一起压才像闭眼） */
      let k = 1;
      if (blinkStart < 0 && t > blinkAt) blinkStart = t;
      if (blinkStart >= 0) {
        const p = (t - blinkStart) / 0.15;
        if (p >= 1) { blinkStart = -1; blinkAt = t + 1.6 + Math.random() * 3.2; }
        else k = 1 - 0.92 * Math.sin(p * Math.PI);
      }
      eyeL.scale.y = k; eyeR.scale.y = k;
    },
  };
}


/* ------------------------------------------------------------
 * 对外契约。core/ai-mascots.js 读这个对象注册，core/ai-mascot3d.js
 * 读它建 3D 视图与 2D 兜底图 —— 「动四处」被这里消灭成动一处。
 * ------------------------------------------------------------ */
export const appearance = {
  id: 'witch', label: '魔女', kind: 'mascot',
  description: '跨着扫帚飞的魔女，帽子会晃、头发会飘',
  full: witchFull,
  face: witchFace,
  /* T 是 Three.js 命名空间，由渲染器注入（本文件不 import three，
     否则首屏就会把 Three.js 拖下来）。 */
  build: buildWitchView,
};
