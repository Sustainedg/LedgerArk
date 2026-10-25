/* ============================================================
 * 吉祥物 · 龙猫（id: totoro）
 * ------------------------------------------------------------
 * 一只形象的**全部真相**都在这一个文件里：2D SVG 几何、2D 画法、
 * 3D 建模。改这只只开这一个文件。
 *
 * 🚨 2D 与 3D **同源**：3D 的调色板与比例常量必须与 2D 的逐项对齐 ——
 *    2D 是 WebGL 不可用 / 加载失败 / 建模抛异常时的回退形态。两套一旦
 *    漂移，用户就会看到「WebGL 挂了之后换了只颜色不同的龙猫」。
 *    老代码里 3D 从 ai-mascots.js import 这些常量，现在它们同文件，
 *    天然同源，改一处两边同时生效。
 *
 * 对外只导出 appearance。其余全部是文件内私有，不 export ——
 * 免得下一个加形象的人误以为这些是可以跨形象复用的公共函数。
 * ============================================================ */
import { makeToonKit, meshKit, lightScene, frameCamera } from './kit3d.js';

const TORO_GEO = { H: 1.06, EXP: 0.42, TAPER: 0.10, ZS: 0.90 };
function toroBodyR(y) {
  const k = Math.max(1 - (y / TORO_GEO.H) * (y / TORO_GEO.H), 0);
  return Math.pow(k, TORO_GEO.EXP) * (1 - TORO_GEO.TAPER * Math.max(y, 0));
}

/* 奶油肚：贴在身体曲面上的**一块椭圆区域**（y 中心 / 半高 / 左右张开的弧度）。
 * 3D 把这块区域采样成曲面片，2D 采样同一条边界（toroBellyOutline）——
 * 所以 2D 那块米色不是「一个椭圆」，而是与 3D 完全同形的封闭曲线。 */
const TORO_BELLY = { y: -0.44, hh: 0.54, phi: 1.15 };

/** 奶油肚的边界（上缘 + 下缘两串点，单位同 toroBodyR）。2D 拼 path、3D 取样都用它。 */
function toroBellyOutline(n) {
  const top = [], bot = [];
  for (let i = 0; i <= n; i++) {
    const u = -1 + (2 * i) / n;
    const phi = u * TORO_BELLY.phi;
    const h = TORO_BELLY.hh * Math.sqrt(Math.max(1 - u * u, 0));
    for (const [arr, sgn] of [[top, 1], [bot, -1]]) {
      const yy = TORO_BELLY.y + sgn * h;
      arr.push([toroBodyR(yy) * Math.sin(phi), yy]);
    }
  }
  return { top, bot };
}

/* 头顶那片叶子：一条闭合贝塞尔（基点 + 右缘 + 左缘），2D 拼 path、3D 建 Shape
   用**同一组控制点** —— 叶子的朝向一改两边就都得改，抄两遍必然漂。 */
const TORO_LEAF = {
  base: [0.03, 0.96],
  right: [[0.34, 1.06], [0.52, 1.26], [0.44, 1.48]],
  left: [[0.16, 1.50], [-0.04, 1.24], [0.03, 0.96]],
};

const TORO = {
  fur: '#8E8C84',      // 灰绒身：暖灰，不是冷蓝灰（冷灰会显得像个石头）
  furDeep: '#76746C',  // 手脚：深一档才有「长在身上」的分界
  furMid: '#84827A',   // 手臂：比手脚浅半档 —— 手臂贴在身侧，太深会变成两块黑斑
  belly: '#F2E9D2',    // 奶油大肚
  mark: '#7C7A72',     // 肚上的「∧」毛纹
  ink: '#2F2C27',
  leaf: '#79A93E',
  leafDeep: '#5F8A2C',
  white: '#FFFFFF',
};

/** 身体侧影 → 一条闭合 path（右半采样降到底、左半镜像升回来）。
 *  采样而不是手写椭圆：见 TORO_GEO 的注释 —— 2D/3D 必须同一条曲线。 */
function toroBodyPath(CX, CY, R) {
  const N = 30, pts = [];
  for (let i = 0; i <= N; i++) {
    const yy = TORO_GEO.H - (2 * TORO_GEO.H * i) / N;
    pts.push([toroBodyR(yy), yy]);
  }
  const P = (p) => (CX + p[0] * R).toFixed(2) + ' ' + (CY - p[1] * R).toFixed(2);
  let d = 'M' + P(pts[0]);
  for (let i = 1; i < pts.length; i++) d += 'L' + P(pts[i]);
  for (let i = pts.length - 2; i >= 1; i--) d += 'L' + P([-pts[i][0], pts[i][1]]);
  return d + 'Z';
}

/** 肚上的「∧」毛纹（两列三行共六道）的**位置表**：cx / cy / 半宽 / 抬升，
 *  单位同 toroBodyR。3D 的 buildTotoroView 直接 import 这张表去生成一根弯管 —
 *  2D 用一段 SVG 贝塞尔、3D 用一个 TubeGeometry，但控制点是同一份数据。
 *  🚨 别改成「半圆」：半圆的弧度比参考图陡一倍，六道排下来像一排小彩虹。
 *  🚨 也**不要**在顶上再加一道小的：那道小弧会正好落在嘴下面，和「w」嘴叠成
 *  一个「∧ 下面挂个 w」的怪形状（看着像长了胡子）。第一版就是这么翻车的。
 *  这里半宽 0.115 / 抬升 0.17（二次贝塞尔的顶点只有控制点的一半 = 0.085），
 *  才是「压扁的 ∧」。 */
const TORO_MARKS = [
  [-0.24, -0.14, 0.115, 0.17], [0.24, -0.14, 0.115, 0.17],
  [-0.24, -0.42, 0.115, 0.17], [0.24, -0.42, 0.115, 0.17],
  [-0.24, -0.68, 0.115, 0.17], [0.24, -0.68, 0.115, 0.17],
];
function toroMarkPaths(x, y, R, rows) {
  return (rows || TORO_MARKS).map(([cx, cy, cr, rise]) => {
    return '<path d="M' + x(cx - cr) + ' ' + y(cy) + 'Q' + x(cx) + ' ' + y(cy + rise) + ' '
      + x(cx + cr) + ' ' + y(cy) + '" stroke="' + TORO.mark + '" stroke-width="'
      + (0.042 * R).toFixed(2) + '" fill="none" stroke-linecap="round"/>';
  }).join('');
}

/** 头顶叶子（2D）。控制点来自 TORO_LEAF，与 3D 的 Shape 同源。 */
function toroLeafPath(x, y, R) {
  const L = TORO_LEAF;
  const P = (p) => x(p[0]) + ' ' + y(p[1]);
  return '<path class="toro-leaf" d="M' + P(L.base)
    + 'C' + P(L.right[0]) + ' ' + P(L.right[1]) + ' ' + P(L.right[2])
    + 'C' + P(L.left[0]) + ' ' + P(L.left[1]) + ' ' + P(L.left[2]) + 'Z"'
    + ' fill="' + TORO.leaf + '"/>'
    /* 叶柄：一小段深绿，插进头顶 —— 没有它叶子像「贴」在脑袋上 */
    + '<path d="M' + P(L.base) + 'L' + x(L.base[0] - 0.04) + ' ' + y(L.base[1] - 0.10)
    + '" stroke="' + TORO.leafDeep + '" stroke-width="' + (0.045 * R).toFixed(2)
    + '" stroke-linecap="round"/>';
}

/** 龙猫的五官（2D）：眼白 → 大瞳孔 → 双高光、小鼻头、「w」嘴、三根胡须。
 *  整只版与头像版共用这一份 —— 两张脸必须是同一张。
 *  眼睛在参考图里是「大白圆 + 黑圆瞳」，几乎没有眼形修饰，所以这里不给它
 *  加眼线 / 睫毛（那是星星娃的路子），加了就不像龙猫了。 */
function toroFaceParts(x, y, R) {
  const g = [];
  /* 胡须：三根，从**鼻头两侧**伸出（不是眼睛的高度）。这一条在 26px 头像上
     最要紧 —— 画到眼睛高度就成了「一道横穿脸的横杠」。 */
  for (const s of [-1, 1]) {
    for (const [y0, y1] of [[0.37, 0.435], [0.29, 0.29], [0.21, 0.145]]) {
      g.push('<path d="M' + x(s * 0.68) + ' ' + y(y0) + 'L' + x(s * 1.16) + ' ' + y(y1)
        + '" stroke="' + TORO.ink + '" stroke-width="0.5" fill="none"'
        + ' stroke-linecap="round" opacity="0.72"/>');
    }
  }
  /* 眼：眼白略大于瞳孔，双高光（一大一小）—— 与熊 / 星 / 娃同一套判据 */
  for (const s of [-1, 1]) {
    g.push('<ellipse cx="' + x(s * 0.34) + '" cy="' + y(0.46) + '" rx="' + (0.195 * R).toFixed(2)
      + '" ry="' + (0.207 * R).toFixed(2) + '" fill="' + TORO.white + '"/>');
    g.push('<ellipse cx="' + x(s * 0.34) + '" cy="' + y(0.452) + '" rx="' + (0.115 * R).toFixed(2)
      + '" ry="' + (0.122 * R).toFixed(2) + '" fill="' + TORO.ink + '"/>');
    g.push('<circle cx="' + x(s * 0.34 - 0.048) + '" cy="' + y(0.496) + '" r="'
      + (0.050 * R).toFixed(2) + '" fill="' + TORO.white + '"/>');
    g.push('<circle cx="' + x(s * 0.34 + 0.042) + '" cy="' + y(0.408) + '" r="'
      + (0.026 * R).toFixed(2) + '" fill="' + TORO.white + '"/>');
  }
  /* 鼻头：一个尖朝下的小圆角三角，比眼睛小得多 —— 龙猫的鼻子和眼睛差不多大
     就成了熊。🚨 鼻子做大了会和下面的嘴连成一个「×」（第一版实物就是），
     所以半宽只给 0.05、纵向 0.24~0.345，与嘴（0.13）之间留出 0.11 的空隙。 */
  g.push('<path d="M' + x(-0.05) + ' ' + y(0.315) + 'Q' + x(0) + ' ' + y(0.24) + ' '
    + x(0.05) + ' ' + y(0.315) + 'Q' + x(0) + ' ' + y(0.345) + ' '
    + x(-0.05) + ' ' + y(0.315) + 'Z" fill="' + TORO.ink + '"/>');
  /* 嘴：一条连续的「w」（两个下凹 + 中间一个尖），一笔画成 —— 画成「两根并排的
     ∪」会因为内端的圆头重叠挤出一个黑疙瘩，26px 下像个「x」。
     🚨 **宽而浅**才像嘴：半宽 0.16、凹深只 0.035。深凹 + 窄宽会让两个 V 立起来，
     读成一个「x」（第一版实物就是这样）。三个节点同高（0.135）。
     3D 那边用两根半圈 Torus 拼同一形状（端点也全落在 0.145）。 */
  g.push('<path d="M' + x(-0.155) + ' ' + y(0.135)
    + 'Q' + x(-0.078) + ' ' + y(0.065) + ' ' + x(0) + ' ' + y(0.135)
    + 'Q' + x(0.078) + ' ' + y(0.065) + ' ' + x(0.155) + ' ' + y(0.135)
    + '" stroke="' + TORO.ink + '" stroke-width="' + (0.024 * R).toFixed(2)
    + '" fill="none" stroke-linecap="round" stroke-linejoin="round"/>');
  return g.join('');
}

/* 耳朵的**一根母线**：基半径 / 高度 / 外倾角。2D 直接把它投影成剪影（下方采样），
   3D 把它绕 Y 回转成曲面（本文件 3D 部分的 toroEarGeometry）—— 一对耳朵在两套
   图里是同一条曲线扫出来的，不是「各画一个三角形」。
   半径随高度按 (1-t^2.2)^0.55 收 —— 指数小于 1 时根部很胖、到顶才迅速收到尖，
   这才是龙猫那种圆钝的三角耳；线性收会得到一顶纸帽子。 */
const TORO_EAR = { bx: 0.30, by: 0.76, R: 0.32, H: 0.70, tilt: 0.24 };

/** 耳朵（2D）：把 TORO_EAR 那根母线的**左右包络**采样成一条闭合路径。
 *  包络而不是「画个三角」：三角形的边是直的，一看就是猫；母线的包络自带
 *  「根部胖、往上一路收」的鼓度，和 3D 的回转面完全同形。
 *  基点 y=0.76 是**埋进身子**的（该高度身体半径 0.68 > 耳朵基半径 0.32），
 *  露出来的部分才是「从头上长出来的」，否则会在肩线处露出一道生硬的直角。 */
function toroEarPath(s, x, y) {
  const E = TORO_EAR, N = 10;
  const L = [], Rt = [];
  for (let i = 0; i <= N; i++) {
    const t = i / N;
    const r = E.R * Math.pow(Math.max(1 - Math.pow(t, 2.2), 0), 0.55);
    const cyy = E.by + t * E.H * Math.cos(E.tilt);
    const cx = E.bx + t * E.H * Math.sin(E.tilt);
    L.push([cx - r, cyy]); Rt.push([cx + r, cyy]);
  }
  const P = (pt) => x(s * pt[0]) + ' ' + y(pt[1]);
  let d = 'M' + P(L[0]);
  for (let i = 1; i <= N; i++) d += 'L' + P(L[i]);
  for (let i = N - 1; i >= 0; i--) d += 'L' + P(Rt[i]);
  return '<path d="' + d + 'Z" fill="' + TORO.fur + '"/>';
}

function totoroFull(size) {
  /* 整只龙猫（viewBox 48）。构图：身体 R=13、中心 (24,25) —— 顶部留 5 给耳朵
     和叶子，底部留 6 给脚。.toro-body 整体呼吸 / 轻晃，.toro-leaf 摇，
     .toro-ear-l/r 各抖各的 —— 动画在 style.css 里按 class 绑。 */
  const R = 13.0, CX = 24, CY = 25.0;
  const x = (k) => (CX + k * R).toFixed(2);
  const y = (k) => (CY - k * R).toFixed(2);
  const bel = toroBellyOutline(26);
  const bellyD = 'M' + bel.top.map(p => (CX + p[0] * R).toFixed(2) + ' '
    + (CY - p[1] * R).toFixed(2)).join('L')
    + 'L' + bel.bot.slice().reverse().map(p => (CX + p[0] * R).toFixed(2) + ' '
      + (CY - p[1] * R).toFixed(2)).join('L') + 'Z';
  return '<svg class="toro-mascot toro-mascot--full" viewBox="0 0 48 48"'
    + ' width="' + size + '" height="' + size + '" aria-hidden="true">'
    + '<g class="toro-body">'
    /* 脚：先画（压在身子底下），只从肚子前下沿探出一点点 */
    + '<ellipse cx="' + x(-0.34) + '" cy="' + y(-0.99) + '" rx="' + (0.30 * R).toFixed(2)
    + '" ry="' + (0.15 * R).toFixed(2) + '" fill="' + TORO.furDeep + '"/>'
    + '<ellipse cx="' + x(0.34) + '" cy="' + y(-0.99) + '" rx="' + (0.30 * R).toFixed(2)
    + '" ry="' + (0.15 * R).toFixed(2) + '" fill="' + TORO.furDeep + '"/>'
    /* 耳朵：必须在身体**之前**画，让身体盖住耳根 */
    + '<g class="toro-ear toro-ear-l">' + toroEarPath(-1, x, y) + '</g>'
    + '<g class="toro-ear toro-ear-r">' + toroEarPath(1, x, y) + '</g>'
    /* 身体（一整块超椭圆，见 toroBodyPath） */
    + '<path d="' + toroBodyPath(CX, CY, R) + '" fill="' + TORO.fur + '"/>'
    /* 奶油肚 + 肚上的毛纹 */
    + '<path class="toro-belly" d="' + bellyD + '" fill="' + TORO.belly + '"/>'
    + toroMarkPaths(x, y, R)
    /* 手臂：两颗小椭圆贴在身体两侧，深一档灰 —— 同色会完全糊进身体轮廓。
       尺寸压到 rx 0.125 —— 参考图的胳膊只是「两个小短桩」，做大了就成了翅膀。 */
    + '<ellipse cx="' + x(-0.94) + '" cy="' + y(-0.10) + '" rx="' + (0.125 * R).toFixed(2)
    + '" ry="' + (0.215 * R).toFixed(2) + '" fill="' + TORO.furMid + '"'
    + ' transform="rotate(14 ' + x(-0.94) + ' ' + y(-0.10) + ')"/>'
    + '<ellipse cx="' + x(0.94) + '" cy="' + y(-0.10) + '" rx="' + (0.125 * R).toFixed(2)
    + '" ry="' + (0.215 * R).toFixed(2) + '" fill="' + TORO.furMid + '"'
    + ' transform="rotate(-14 ' + x(0.94) + ' ' + y(-0.10) + ')"/>'
    + toroFaceParts(x, y, R)
    + toroLeafPath(x, y, R)
    + '</g></svg>';
}

function totoroFace(size) {
  /* 紧凑形态（26px 消息头像）：只留「脑袋 + 大眼 + 耳朵 + 一截奶油肚」。
     整只在 26px 下眼睛会缩成两个 2px 的白点，识别度全丢；而龙猫在 26px 能认
     出来的就三样：尖耳朵、大白眼、米色大肚。
     🚨 这里的「脑袋」直接用**圆**而不是 toroBodyPath：视图里只截上半身，
     用整块侧影会拖出一条到画外的收尾。圆的半径取 14.6，比整只版的 13 大一档，
     与小熊 / 星星娃的 compact 同一套「小尺寸顶满画面」的做法。 */
  const CX = 24, CY = 27.0, R = 14.6;
  const x = (k) => (CX + k * R).toFixed(2);
  const y = (k) => (CY - k * R).toFixed(2);
  return '<svg class="toro-mascot toro-mascot--face" viewBox="0 0 48 48"'
    + ' width="' + size + '" height="' + size + '" aria-hidden="true">'
    + '<g class="toro-body">'
    + '<g class="toro-ear toro-ear-l">' + toroEarPath(-1, x, y) + '</g>'
    + '<g class="toro-ear toro-ear-r">' + toroEarPath(1, x, y) + '</g>'
    + '<circle cx="' + CX + '" cy="' + CY + '" r="' + R + '" fill="' + TORO.fur + '"/>'
    /* 奶油肚只留**底部一截**（一个压扁的椭圆，四边都在圆内）：它是「这不是
       一只灰仓鼠」的关键提示，但不能画成大半块，否则脑袋就成了身体 */
    + '<ellipse cx="' + CX + '" cy="' + y(-0.62) + '" rx="' + (0.60 * R).toFixed(2)
    + '" ry="' + (0.36 * R).toFixed(2) + '" fill="' + TORO.belly + '"/>'
    /* 只画**落在这一截奶油肚里**的两排毛纹（最上一排会跑到灰色脸上） */
    + toroMarkPaths(x, y, R, TORO_MARKS.slice(2))
    + toroFaceParts(x, y, R)
    + '</g></svg>';
}

/* ============================================================
 * ⑤ 魔女 witch —— **骑着扫帚飞**
 * ------------------------------------------------------------
 * 参考图是一只羊毛毡魔女娃娃（大黑尖帽 + 蓬松奶油色卷发 + 黑裙 + 奶油围裙 +
 * 条纹长袜 + 小高跟）。造型 / 配色 / 服饰细节都照参考图，**姿势改掉**：
 * 参考图是「站直、把扫帚当拐杖拄在右手边、另一只手扶着杆」；
 * 本形象要的是「**跨坐在杆上飞**」—— 双腿垂在杆两侧、两只手抓杆、
 * 头发被风吹向身后、裙摆铺在杆上。
 * 🚨 姿势一改，整套构图都得跟着改（横向铺开、扫帚穿过身下、袜子露出来、
 *    脸只占很小一块）：这是本形象与参考图唯一的、也是决定性的差异。
 *
 * 🚨 坐标系：**单位 = 头半径**，原点在「她坐的那个点」（扫帚杆中点），y 向上。
 * 2D **不做逐个坐标换算** —— 整只包在一个 <g transform="translate() scale()">
 * 里，path 里写的就是与 3D **完全相同的那批数字**。
 * 这是对前四个吉祥物的改进：熊 / 星 / 娃的 2D 是 x(k)=CX+k·R 一边一份公式，
 * 改一个比例要在两处各改一遍，漂了也看不出来（龙猫起改用「共享常量」，
 * 魔女把**坐标系本身**也统一了）。
 * ============================================================ */

/* ============================================================
 * 模型 ④：龙猫（灰绒大肚 + 尖耳朵 + 头顶一片叶子）
 * ============================================================ */
/* 调色板与上面 2D 的 TORO 表逐色对齐 —— 2D 是回退形态，两套配色漂移就会
   出现「WebGL 失败后换了只颜色不同的龙猫」。 */
const TC = {
  fur: 0x8E8C84,
  furDeep: 0x76746C,
  furMid: 0x84827A,
  belly: 0xF2E9D2,
  mark: 0x7C7A72,
  ink: 0x2F2C27,
  leaf: 0x79A93E,
  leafDeep: 0x5F8A2C,
  white: 0xFFFFFF,
};

/** 身体：把 toroBodyR 采样成一条母线，绕 Y 回转。
 *  🚨 整只是**一个**曲面，不是「头球 + 身球」。龙猫的头和身子本来就是一块，
 *  两球拼出来的接缝在纯灰表面上没有任何东西掩护（小熊靠毛色深浅和口鼻挡着），
 *  88 段分割下会看到一条明显的箍。回转面的侧影与 2D 的 toroBodyPath 同源。 */
function toroBodyGeometry(T) {
  const N = 44, pts = [];
  for (let i = 0; i <= N; i++) {
    const yy = -TORO_GEO.H + (2 * TORO_GEO.H * i) / N;
    pts.push(new T.Vector2(Math.max(toroBodyR(yy), 0.002), yy));
  }
  return new T.LatheGeometry(pts, 64);
}

/** 奶油肚：在**身体同一张曲面**上取一块椭圆区域，半径外扩 0.9%。
 *  🚨 不能用「一个扁球贴上去」：扁球的边缘一定会从身体表面穿出来，露出一圈
 *  硬边（贴纸感）；把球整个吞进去又什么都看不见。直接在曲面上采样，边界天生
 *  与身体同曲率，只需要 0.9% 的偏移量躲开 z-fighting。
 *  参数化：u（左右，决定张开的角度 phi 与纵向半高）、v（上下）。u=±1 时高度
 *  收到 0 ⇒ 边界自动闭合，不需要另外处理接缝。 */
function toroBellyGeometry(T) {
  const NU = 40, NV = 22, OFF = 1.009;
  const pos = [], idx = [];
  for (let i = 0; i <= NU; i++) {
    const u = (i / NU) * 2 - 1;
    const phi = u * TORO_BELLY.phi;
    const h = TORO_BELLY.hh * Math.sqrt(Math.max(1 - u * u, 0));
    for (let j = 0; j <= NV; j++) {
      const v = (j / NV) * 2 - 1;
      const yy = TORO_BELLY.y + h * v;
      const r = toroBodyR(yy) * OFF;
      pos.push(r * Math.sin(phi), yy, r * Math.cos(phi) * TORO_GEO.ZS);
    }
  }
  /* 绕序必须让法线朝外：phi 增大 = 局部 +x，y 增大 = 局部 +y，
     (b-a)×(c-a) = x̂×ŷ = +ẑ ⇒ 正面朝 +z（也就是朝镜头）。 */
  for (let i = 0; i < NU; i++) {
    for (let j = 0; j < NV; j++) {
      const a = i * (NV + 1) + j, b = a + NV + 1;
      idx.push(a, b, a + 1, b, b + 1, a + 1);
    }
  }
  const g = new T.BufferGeometry();
  g.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
  g.setIndex(idx);
  g.computeVertexNormals();
  return g;
}

/** 身体曲面（回转面）在 (x, y) 处的外法线。
 *  F = x² + (z/ZS)² - r(y)² = 0 ⇒ ∇F = (x, -r·r′, z/ZS²)，r′ 用差商。
 *  🚨 别用「从球心往外指」近似：龙猫下半身的曲率变化很大（底面几乎平），
 *  近似法线会让贴在肚子上的毛纹一端翘起来、另一端陷进去。 */
function toroNormal(T, x, yy) {
  const r = toroBodyR(yy), h = 0.01;
  const dr = (toroBodyR(yy + h) - toroBodyR(yy - h)) / (2 * h);
  const z = TORO_GEO.ZS * Math.sqrt(Math.max(r * r - x * x, 0));
  return new T.Vector3(x, -r * dr, z / (TORO_GEO.ZS * TORO_GEO.ZS)).normalize();
}

/** 耳朵：一条「胖三角 + 小尖头」的母线回转。
 *  🚨 不用 ConeGeometry：圆锥的尖是数学意义上的尖，64px 下会像一顶尖帽子。
 *  (1-t^2.2)^0.55 在根部很胖、到顶才迅速收到 0，才是龙猫那种圆钝的三角耳。 */
function toroEarGeometry(T) {
  const E = TORO_EAR, pts = [];
  for (let i = 0; i <= 16; i++) {
    const t = i / 16;
    pts.push(new T.Vector2(
      Math.max(E.R * Math.pow(Math.max(1 - Math.pow(t, 2.2), 0), 0.55), 0.0015), t * E.H));
  }
  return new T.LatheGeometry(pts, 22);
}

function buildTotoroView(T) {
  const { toon } = makeToonKit(T);
  const { ball, ellip } = meshKit(T);
  const ZS = TORO_GEO.ZS;

  const group = new T.Group();
  /* bodyGroup 的原点放在身体中心：呼吸缩放绕这里，整只才不会往脚下沉。
     脸 / 耳朵 / 毛纹全部用「身体坐标」挂进来，与 2D 的换算基准完全一致。 */
  const bodyGroup = new T.Group();
  group.add(bodyGroup);

  /* ---------------- 身子 + 奶油肚 ---------------- */
  /* z 压到 0.90：正球侧看太「充气」，压扁一点才像一只坐着的毛团。
     🚨 这个 0.9 必须和 toroBellyGeometry 里的 TORO_GEO.ZS 是同一个数 ——
     奶油肚是按曲面采样的，两者差一点肚皮就会陷进去或浮起来。 */
  const body = new T.Mesh(toroBodyGeometry(T), toon(TC.fur));
  body.scale.set(1, 1, ZS);
  bodyGroup.add(body);
  bodyGroup.add(new T.Mesh(toroBellyGeometry(T), toon(TC.belly)));

  /** 把零件贴到身体表面：返回一个位于该点、+z 朝外的 group。
   *  yaw 参数压小横向的转折 —— 两只眼睛各按自己的法线转向会让眼神发散
   *  （看起来在发呆），压到 0.45 才会一起看向正前方。 */
  const anchorAt = (ax, ay, yaw) => {
    const g = new T.Group();
    const r = toroBodyR(ay);
    const z = ZS * Math.sqrt(Math.max(r * r - ax * ax, 0));
    g.position.set(ax, ay, z);
    const n = toroNormal(T, ax, ay);
    g.lookAt(ax + n.x * yaw, ay + n.y, z + n.z);
    return g;
  };

  /* ---------------- 肚上的「∧」毛纹 ---------------- */
  /* 一根**沿二次贝塞尔走的细管**（TubeGeometry），不是半圈 Torus ——
     半圆的弧度是参考图的两倍，七道排下来像一排小彩虹；而且半圈 Torus 想压扁
     只能 scale.y，管子会被压成椭圆截面、弧顶的线比两端细。管沿曲线走就没有
     这个问题，控制点也与 2D 的 Q 命令是同一份数据。
     中心压在曲面外 0.018（比奶油肚的 0.009 高），大半根管子露在外面，
     看起来像画上去的粗线而不是贴片。 */
  for (const [cx, cy, cr, rise] of TORO_MARKS) {
    const curve = new T.QuadraticBezierCurve3(
      new T.Vector3(-cr, 0, 0), new T.Vector3(0, rise, 0), new T.Vector3(cr, 0, 0));
    const m = new T.Mesh(new T.TubeGeometry(curve, 14, 0.026, 6, false), toon(TC.mark));
    const n = toroNormal(T, cx, cy);
    const r = toroBodyR(cy);
    const z = ZS * Math.sqrt(Math.max(r * r - cx * cx, 0));
    m.position.set(cx + n.x * 0.018, cy + n.y * 0.018, z + n.z * 0.018);
    m.lookAt(m.position.x + n.x, m.position.y + n.y, m.position.z + n.z);
    bodyGroup.add(m);
  }

  /* ---------------- 耳朵（枢轴在耳根，抖耳朵才不会变成自转）---------------- */
  const earGeo = toroEarGeometry(T);
  const ears = [-1, 1].map((s) => {
    const g = new T.Group();
    /* 耳根往下埋 0.30 个半径（y 0.76 处的身体半径 0.68 > 耳朵底半径 0.30）：
       露出来的部分才是「从头上长出来的」，否则会在肩线处露出一道直角。 */
    g.position.set(s * TORO_EAR.bx, TORO_EAR.by, 0.02);
    g.rotation.z = -s * TORO_EAR.tilt;   // 往外张（龙猫的耳朵是分开的，不是平行竖着）
    g.add(new T.Mesh(earGeo, toon(TC.fur)));
    bodyGroup.add(g);
    return g;
  });

  /* ---------------- 脚：只从肚子前下沿探出一点点 ---------------- */
  for (const s of [-1, 1]) {
    bodyGroup.add(ellip(0.30, toon(TC.furDeep), s * 0.34, -0.99, 0.16, 1.0, 0.52, 1.0));
  }

  /* ---------------- 手臂：两颗小短桩，绕肩转 ---------------- */
  const armPivots = [-1, 1].map((s) => {
    const g = new T.Group();
    g.position.set(s * 0.86, -0.02, 0.16);
    /* 深一档灰是必须的：同色手臂压在同色身体上是一条看不见的线，
       整只龙猫就会变成「两个手浮在肚子旁边」。尺寸压到 0.85 ——
       参考图的胳膊只是两个小短桩，做大了就成了翅膀。 */
    g.add(ellip(0.15, toon(TC.furMid), s * 0.10, -0.24, 0.04, 0.85, 1.42, 0.85));
    bodyGroup.add(g);
    return g;
  });

  /* ---------------- 脸：眼 / 鼻 / 嘴 ---------------- */
  /* 脸是**球面**（不像小星星那块平脸），所以用「半埋的透镜」贴法：
     眼白中心埋进身体里半个身位，只露一层鼓包，瞳孔再压在它上面。
     照抄小星星的薄片贴法会得到两片悬空的圆形贴纸。 */
  const makeEye = (s) => {
    const g = anchorAt(s * 0.34, 0.46, 0.45);
    g.add(ellip(0.195, toon(TC.white), 0, 0, -0.055, 1.0, 1.06, 0.52));
    const pupil = ellip(0.115, toon(TC.ink), 0, -0.008, 0.030, 1.0, 1.06, 0.40);
    g.add(pupil);
    /* 双高光（一大一小、都不镜像）：单一高光像玻璃珠，两个才有湿润感 */
    g.add(ball(0.042, toon(TC.white), -0.048, 0.046, 0.055));
    g.add(ball(0.024, toon(TC.white), 0.042, -0.040, 0.050));
    g.userData.pupil = pupil;
    return g;
  };
  const eyeL = makeEye(-1), eyeR = makeEye(1);
  bodyGroup.add(eyeL); bodyGroup.add(eyeR);

  /* 鼻头：小圆角三角。龙猫的鼻子比眼睛小得多，比例反过来就成了熊。
     🚨 鼻做大了会和下面的嘴在屏幕上连成一个「×」（第一版实物就是），
     半宽 0.05、纵向 0.23~0.35，与嘴（0.135）之间留出 0.09 的空隙。 */
  const nose = anchorAt(0, 0.29, 1);
  nose.add(ellip(0.05, toon(TC.ink), 0, 0, 0.005, 1.15, 1.20, 0.55));
  bodyGroup.add(nose);

  /* 嘴：一条「w」—— 两个 QuadraticBezier 拼成 CurvePath 再沿线扫一根细管。
     🚨 别用「两根半圈 Torus」：半圆是半圆形，凹深 = 半径（0.08），比 2D 那条
     宽而浅的 w 深一倍，3D 上就变成两滴挂着的黑水珠。用同一条曲线扫管，两套图
     的节点 / 控制点逐个对齐（2D 见 toroFaceParts）。
     节点在 y=0.135、控制点在下面 0.07 ⇒ 凹底 0.10，与 2D 的 Q 命令完全一致。 */
  const mouthG = anchorAt(0, 0.135, 1);
  const mPath = new T.CurvePath();
  mPath.add(new T.QuadraticBezierCurve3(
    new T.Vector3(-0.155, 0, 0), new T.Vector3(-0.078, -0.07, 0), new T.Vector3(0, 0, 0)));
  mPath.add(new T.QuadraticBezierCurve3(
    new T.Vector3(0, 0, 0), new T.Vector3(0.078, -0.07, 0), new T.Vector3(0.155, 0, 0)));
  const mouth = new T.Mesh(new T.TubeGeometry(mPath, 24, 0.014, 6, false), toon(TC.ink));
  mouth.position.z = 0.015;
  mouthG.add(mouth);
  bodyGroup.add(mouthG);

  /* ---------------- 胡须：三根/侧，细圆柱 ---------------- */
  /* 贴着脸颊往外伸，位置与 2D 逐点一致（x 0.68R → 1.16R，y 0.21R~0.37R 起、向外张开到 0.145R~0.435R）。
     🚨 高度必须在**鼻头两侧**（y≈0.29），不能放到眼睛那一排 —— 那样在 26px
     头像上会读成「一道横穿脸的横杠」。64px 下几乎看不见，但 96px 的欢迎页上
     这几根线是「这是龙猫不是熊」的关键细节之一。 */
  for (const s of [-1, 1]) {
    for (const [by0, by1] of [[0.37, 0.435], [0.29, 0.29], [0.21, 0.145]]) {
      const len = 0.50;
      const w = new T.Mesh(new T.CylinderGeometry(0.009, 0.006, len, 5), toon(TC.ink));
      /* 圆柱默认沿 +y ⇒ 绕 z 转到 +x（右）/ -x（左），再按两端的 y 差张开 */
      const th = Math.atan2(by1 - by0, 1) * (s > 0 ? 1 : -1)
        + (s > 0 ? -Math.PI / 2 : Math.PI / 2);
      const dx = -Math.sin(th), dyy = Math.cos(th);
      const bx = s * 0.68;
      const r = toroBodyR(by0);
      const bz = ZS * Math.sqrt(Math.max(r * r - bx * bx, 0)) * 0.92;
      w.position.set(bx + dx * len * 0.5, by0 + dyy * len * 0.5, bz);
      w.rotation.z = th;
      bodyGroup.add(w);
    }
  }

  /* ---------------- 头顶的叶子 ---------------- */
  /* 形状直接由 TORO_LEAF 的三条贝塞尔生成（与 2D 的 toroLeafPath 同一组控制点）。
     几何先平移到「基点 = 原点」，再把整个 group 摆到头顶并按 x 轴放倒 ——
     叶子是「趴在脑袋上」的，不是插在上面竖着的旗子。 */
  const L = TORO_LEAF;
  const leafShape = new T.Shape();
  leafShape.moveTo(L.base[0], L.base[1]);
  leafShape.bezierCurveTo(L.right[0][0], L.right[0][1], L.right[1][0], L.right[1][1],
    L.right[2][0], L.right[2][1]);
  leafShape.bezierCurveTo(L.left[0][0], L.left[0][1], L.left[1][0], L.left[1][1],
    L.left[2][0], L.left[2][1]);
  const leafGeo = new T.ExtrudeGeometry(leafShape, {
    depth: 0.03, bevelEnabled: true, bevelThickness: 0.012, bevelSize: 0.012,
    bevelSegments: 2, curveSegments: 12,
  });
  leafGeo.translate(-L.base[0], -L.base[1], -0.015);
  const leafGroup = new T.Group();
  /* 摆位三件事：① 俯仰 0.5 rad —— 再躺平（≥0.9）从正面只剩一片绿叶的侧棱，
     叶形全丢；再竖起来就成了「插在头上的一面小旗」。
     ② z 必须给到 0.30（比耳根的 0.02 明显靠前）—— 耳朵半径 0.32，叶心留在
     0.1 处会被耳朵整片挡住，正面只看得到叶尖从耳后冒出来。
     ③ y 落在 0.94（头冠前缘），叶子才是「从头顶长出来、搭在额前」的。 */
  leafGroup.position.set(0.0, 0.94, 0.30);
  leafGroup.rotation.set(0.50, 0.20, -0.32);
  leafGroup.add(new T.Mesh(leafGeo, toon(TC.leaf)));
  /* 叶柄：一小截深绿插进头顶，没有它叶子像「贴」在脑袋上 */
  const stem = new T.Mesh(new T.CylinderGeometry(0.022, 0.026, 0.16, 8), toon(TC.leafDeep));
  stem.position.set(-0.02, -0.05, 0);
  leafGroup.add(stem);
  bodyGroup.add(leafGroup);

  const scene = new T.Scene();
  scene.add(group);
  lightScene(T, scene);
  const { camera, box, size } = frameCamera(T, group);
  try {
    scene.add(makeShadowPatch(T, box.min.y + 0.02, size.x * 0.46, '58,54,46'));
  } catch { /* 无 2d context */ }

  let blinkAt = 1.3, blinkStart = -1;
  const LEAF_RX = leafGroup.rotation.x, LEAF_RZ = leafGroup.rotation.z;
  const EAR_RZ = [ears[0].rotation.z, ears[1].rotation.z];

  return {
    scene, camera, group,
    update(t, dt, curX, curY) {
      /* 呼吸：比熊慢、幅度同量级（1.6%）。再大就成了「心跳」，一团毛不该起伏成那样 */
      const breath = Math.sin(t * 1.5);
      bodyGroup.scale.set(1 + 0.016 * breath, 1 + 0.024 * breath, 1 + 0.016 * breath);

      /* 打滚儿：每 9s 原地弹一下（龙猫的招牌动作）。两端用 sin 包络收力，
         否则会「啪」地弹起来；同时整体稍稍压扁再弹开，才像有重量的毛团。 */
      const cyc = t % 9.0;
      let hop = 0;
      if (cyc < 1.05) hop = Math.sin((cyc / 1.05) * Math.PI);

      group.position.y = 0.045 * Math.sin(t * 1.5) + hop * 0.16;
      group.rotation.y = 0.30 * Math.sin(t * 0.5);
      group.rotation.z = 0.03 * Math.sin(t * 1.0);
      /* 落地/起跳时的挤压：只压 y（1 - 0.05·hop），起来时自然拉长 */
      if (hop > 0) bodyGroup.scale.y *= 1 - 0.045 * Math.sin(hop * Math.PI * 2) * 0.6;

      /* 耳朵：常态极缓地呼吸式张开，每 5.2s 快速抖一下（0.55s 内 8 个来回）。
         枢轴在耳根，所以抖的是「耳朵」而不是「整颗头」。 */
      const ec = t % 5.2;
      let tw = 0;
      if (ec < 0.55) tw = Math.sin(ec * 52) * Math.sin((ec / 0.55) * Math.PI);
      ears[0].rotation.z = EAR_RZ[0] + 0.05 * Math.sin(t * 1.7) + tw * 0.16;
      ears[1].rotation.z = EAR_RZ[1] - 0.05 * Math.sin(t * 1.7 + 0.6) - tw * 0.16;

      /* 手臂：慢慢前后划水。幅度 0.10 —— 龙猫的手很短，甩大了像在跑步 */
      armPivots[0].rotation.x = 0.10 * Math.sin(t * 1.35);
      armPivots[1].rotation.x = 0.10 * Math.sin(t * 1.35 + 1.1);

      /* 叶子：两道不同频率叠加，才像一片被风带着的叶子而不是钟摆 */
      leafGroup.rotation.z = LEAF_RZ + 0.10 * Math.sin(t * 1.9) + 0.035 * Math.sin(t * 3.1);
      leafGroup.rotation.x = LEAF_RX + 0.06 * Math.sin(t * 1.45 + 0.8);

      /* 瞳孔追指针（幅度最小的一只：脸大、眼睛大，动多了会像在扫视） */
      const px = curX * 0.030, py = -curY * 0.026;
      for (const e of [eyeL, eyeR]) {
        const p = e.userData.pupil;
        if (p) { p.position.x = px; p.position.y = -0.008 + py; }
      }

      /* 眨眼：整组一起压扁（三层一起压才像闭眼，分开压会露出眼白后头的身体） */
      let k = 1;
      if (blinkStart < 0 && t > blinkAt) blinkStart = t;
      if (blinkStart >= 0) {
        const p = (t - blinkStart) / 0.16;
        if (p >= 1) { blinkStart = -1; blinkAt = t + 1.7 + Math.random() * 3.0; }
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
  id: 'totoro', label: '龙猫', kind: 'mascot',
  description: '灰绒大肚子，会抖耳朵、打个滚儿',
  full: totoroFull,
  face: totoroFace,
  /* T 是 Three.js 命名空间，由渲染器注入（本文件不 import three，
     否则首屏就会把 Three.js 拖下来）。 */
  build: buildTotoroView,
};
