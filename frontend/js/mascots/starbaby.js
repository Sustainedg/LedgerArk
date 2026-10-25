/* ============================================================
 * 吉祥物 · 星星娃（id: starbaby）
 * ------------------------------------------------------------
 * 一只形象的**全部真相**都在这一个文件里：2D SVG 几何、2D 画法、
 * 3D 建模。改这只只开这一个文件。
 *
 * 🚨 2D 与 3D **同源**：3D 的调色板与比例常量必须与 2D 的逐项对齐 ——
 *    2D 是 WebGL 不可用 / 加载失败 / 建模抛异常时的回退形态。两套一旦
 *    漂移，用户就会看到「WebGL 挂了之后换了只颜色不同的星星娃」。
 *    老代码里 3D 从 ai-mascots.js import 这些常量，现在它们同文件，
 *    天然同源，改一处两边同时生效。
 *
 * 对外只导出 appearance。其余全部是文件内私有，不 export ——
 * 免得下一个加形象的人误以为这些是可以跨形象复用的公共函数。
 * ============================================================ */
import { starPathD } from './kit2d.js';
import { makeToonKit, meshKit, lightScene, frameCamera, starShapeOf, starChip } from './kit3d.js';

/* ------------------------------------------------------------
 * 内置吉祥物 ③：星星娃（穿星星连帽衣的胖娃娃，会歪头 / 举手 / 抛爱心）
 * ------------------------------------------------------------ */
/* 与 3D 版共用同一套比例：HOOD_* 常量是「以头（帽球）半径 = 1」为单位的相对坐标，
   2D 换算方式同小熊（2D = 头心 + 3D 相对坐标 × 头半径）。两边必须同构，
   否则「WebGL 失败回退」或「消息头像 vs 悬浮球」会露出两张不同的脸。 */
const HOOD = {
  suit: '#FFC63F',      // 连帽衣：正黄（不是奶油黄 —— 和星星的 #FFD97A 要能区分开）
  /* 🚨 这里**故意没有**「sleeve（手臂深一档）」和「suitDeep（脚再深一档）」两个
     色号：2026-10-25 用户指出「手脚和身体应该是一体的，现在的形象是拼接的」——
     换色本身就是拼接的告示牌。现在手臂是一体袖、脚是同色的连体脚，两条色号
     整段删除（留着没人用的色号，下一个人会以为手脚还是拼的）。 */
  skin: '#F6B9B2',      // 脸：软粉（原型是硅胶挂件那种粉，不是蜜桃橙）
  ink: '#3A1C14',       // 瞳孔：暖深棕（原型实拍 #37140E）
  eyeWhite: '#FFFFFF',  // 眼白：**必须是纯白**。换成微暖灰白（#F3F0EC）时和粉脸明度差太小，
                        // 白圈直接消失，眼睛读起来只剩一颗小黑豆
  brow: '#8A5347',      // 眉：比瞳孔浅一档的棕，细到「只是道影子」
  nose: '#DE7C64',      // 鼻：一点点暖红（原型上就只有个小点）
  mouth: '#B26A5A',     // 嘴：暗玫瑰
  blush: '#E8785F',     // 腮红：比小熊更红更实（原型的腮红是两块很明显的圆）
  cream: '#FFF3D6',     // 星屑 / 高光
  basket: '#D79E5A',    // 篮子
  basketDeep: '#B87A3C',
  heart: '#F45C5C',
};

/* ------------------------------------------------------------
 * 脸的**轮廓**（不是五官）：一条上下不对称的蛋形剖面。
 *
 * 为什么不能用一个椭圆：椭圆的最宽点在**正中**，画出来是「一个球上贴了张脸」。
 * 实拍的原型是「额头饱满、眼睛下方腮帮子鼓出来、下巴快速收圆」—— 最宽点明显
 * 低于几何中心（量得 t ≈ −0.30，t = +1 是脸顶、−1 是脸底）。
 * 这一笔同时给了脸「立体感」：正面看两侧轮廓在腮帮处外扩，光打上去就有一道
 * 转折，而不是一个均匀的球面。
 *
 * profile 是 [t, 该高度的半宽]，半宽以**最宽处 = 1** 归一化，t 从底到顶递增。
 * 🚨 本文件 3D 部分**直接用 hoodFaceR** 生成 LatheGeometry 的母线 ——
 *   两边采同一条曲线，2D 的剪影和 3D 的侧影必然是同一张脸。改造型只改这里。
 * 🚨 ry（半高 / 最宽半宽）= 1.06 是实拍量出来的：脸高 314 / 脸宽 294。
 *   旧版是 0.976（横向略宽的圆），所以鼻子和嘴只能挤在一起。 */
const HOOD_FACE_SHAPE = {
  ry: 1.06,
  profile: [
    [-1.000, 0.000], [-0.975, 0.360], [-0.930, 0.600], [-0.860, 0.790],
    [-0.740, 0.910], [-0.560, 0.975], [-0.320, 1.000], /* ← 腮帮最宽，全脸的锚点 */
    [-0.080, 0.985], [0.140, 0.950], [0.360, 0.895], [0.580, 0.808],
    [0.775, 0.665], [0.915, 0.450], [1.000, 0.000],
  ],
};

/** 剖面插值：t ∈ [−1, 1]（+1 = 脸顶，−1 = 脸底）→ 该高度的半宽（最宽 = 1）。
 *  分段三次 Hermite，切线用 **PCHIP（Fritsch–Carlson）加权调和平均**。
 *  🚨 别改成「相邻两点的割线」（中心差分）：腮帮那个点是**局部极大值**，两侧
 *  割线异号，中心差分给出的切线是负的，曲线会先缩再涨 —— 脸上鼓出一个「腰」，
 *  侧面看是一道折角。PCHIP 在极值点把切线钉成 0，曲线从那里平滑转下来。 */
function hoodFaceR(t) {
  const P = HOOD_FACE_SHAPE.profile;
  if (t >= P[P.length - 1][0]) return P[P.length - 1][1];
  if (t <= P[0][0]) return P[0][1];
  let i = 0;
  while (i < P.length - 2 && t > P[i + 1][0]) i++;
  const h = P[i + 1][0] - P[i][0], u = (t - P[i][0]) / h;
  const slope = (a, b) => (b[1] - a[1]) / (b[0] - a[0]);
  const tan = (k) => {
    if (k === 0) return slope(P[0], P[1]);
    if (k === P.length - 1) return slope(P[k - 1], P[k]);
    const d0 = slope(P[k - 1], P[k]), d1 = slope(P[k], P[k + 1]);
    if (d0 * d1 <= 0) return 0;                        /* 极值点：切线钉成水平 */
    const h0 = P[k][0] - P[k - 1][0], h1 = P[k + 1][0] - P[k][0];
    const w0 = 2 * h1 + h0, w1 = h1 + 2 * h0;
    return (w0 + w1) / (w0 / d0 + w1 / d1);
  };
  const u2 = u * u, u3 = u2 * u;
  return (2 * u3 - 3 * u2 + 1) * P[i][1] + (u3 - 2 * u2 + u) * h * tan(i)
    + (-2 * u3 + 3 * u2) * P[i + 1][1] + (u3 - u2) * h * tan(i + 1);
}

/* 五官比例 —— **以脸的最宽半宽 R = 1 为单位**（不是以帽半径），**y 向上为正**
 *  （与 STAR_FACE 同一套约定）。2D 用「脸心 + k×R」换算，3D 直接 import 这份
 *  常量去乘脸半径，两边同源；改造型只改这里。
 *
 *  所有数字都是照原型（毛毡挂件实拍）量出来的，不是凭手感：
 *   · 眼白宽 = 0.50R（占脸宽 25%），瞳孔只占眼白的 59% —— 白圈明显宽于瞳孔。
 *     反过来（大瞳孔小眼白）就成了「小豆眼」，这只娃的眼睛是「大眼白 + 中等瞳孔」；
 *   · 眼心几乎落在脸的**正中学**（dy −0.015），上下各留一半；
 *   · 眉在 56% 高度 —— 大片额头正是这张脸的表情来源，别把眉压到眼睛上方；
 *   · 鼻 / 嘴都小到 0.1R 量级：原型上就是「眼睛下面两颗小红点」，画大一点立刻变另一只娃；
 *   · 🚨 **鼻子到嘴的距离 0.42R**（鼻 −0.285、嘴 −0.700）。旧版只有 0.16R，
 *     两张脸挤在一起，所以整张脸读起来「短」—— 用户的原话是「脸太短」。
 *     这个距离不是随手拉开的：实拍量得鼻心到嘴 0.46R，配 1.06 的脸长才站得住。 */
const HOOD_FACE = {
  eyeX: 0.395, eyeY: -0.015, eyeRx: 0.250, eyeRy: 0.315,
  irisRx: 0.148, irisRy: 0.215, irisDy: -0.014,
  /* 瞳里的白星：原型两只眼的星都在**同一侧**（光从右上打下来），不是镜像。
     镜像版两只星会一起对着鼻子，物理感就没了。 */
  starR: 0.074, starDx: 0.058, starDy: 0.066,
  /* 眉：原型上它压在**眼睛外半侧**的上方（不是眼心正上方），而且离眼睛很近 ——
     画成「眼心正上方 + 高高飘起」就成了惊讶脸。 */
  browY: 0.600, browX: 0.440, browHalf: 0.135, browTilt: 0.045, browRise: 0.100,
  noseY: -0.285, noseHalf: 0.052, noseH: 0.050,
  mouthY: -0.700, mouthHalf: 0.058, mouthRise: 0.030,
  /* 腮红：原型上是**两块很大的软红圆**，比嘴略高一点、外缘快贴到脸边。
     🚨 外缘必须留在脸轮廓内：cx + rx = 0.545 + 0.315 = 0.86，而脸在 t = −0.57
     处还有 0.972 —— 再往外挪，半透明的腮红就会糊到黄色帽檐上，看着像脏了一块。 */
  blushX: 0.545, blushY: -0.605, blushRx: 0.315, blushRy: 0.205,
};

/** 脸轮廓的 path（蛋形 + 腮帮外鼓）。cx / cy 是脸心，R 是**最宽半宽**。
 *  用密集折线（120 段）而不是几段贝塞尔：剖面本身是查表插值，直接采样最省事；
 *  120 段在 640px 的演示图上每段弧长 < 1px，看不出是折线。
 *  🚨 和 3D 的 Lathe 母线是同一个 hoodFaceR —— 两边脸型必然一致。 */
function hoodFacePath(cx, cy, R) {
  const ry = HOOD_FACE_SHAPE.ry * R, N = 60;
  const x = (k) => (cx + k * R).toFixed(2);
  const y = (k) => (cy - k * ry).toFixed(2);
  const d = ['M' + x(-hoodFaceR(-1)) + ' ' + y(-1)];
  /* 左半：沿 t 从脸底爬到脸顶；右半：再爬回来。两端 r = 0，所以起止点都在中线上。 */
  for (let i = 1; i <= N; i++) {
    const t = -1 + (2 * i) / N;
    d.push('L' + x(-hoodFaceR(t)) + ' ' + y(t));
  }
  for (let i = N - 1; i >= 1; i--) {
    const t = -1 + (2 * i) / N;
    d.push('L' + x(hoodFaceR(t)) + ' ' + y(t));
  }
  d.push('Z');
  return '<path d="' + d.join('') + '" fill="' + HOOD.skin + '"/>';
}

/** 星星娃的五官（2D）。px / py 把「以脸半宽 R 为单位」的相对坐标换成绝对坐标 ——
 *  整只版和头像版共用这一份，两张脸必然是同一张。
 *  🚨 HOOD_FACE 里 y **向上为正**（与 SVG 的屏幕坐标相反），所以「眼睛下面」写负数。 */
function hoodFaceParts(px, py, R) {
  const F = HOOD_FACE;
  const e = [];
  /* 眉：一道很细的弯弧，外端低、内端高。没有眉，大眼睛就变成「瞪」；
     眉一粗，又成了皱眉 —— 原型上它只是一道影子。 */
  for (const s of [-1, 1]) {
    e.push('<path d="M' + px(s * (F.browX + F.browHalf)) + ' ' + py(F.browY - F.browTilt)
      + ' Q' + px(s * F.browX) + ' ' + py(F.browY + F.browRise) + ' '
      + px(s * (F.browX - F.browHalf)) + ' ' + py(F.browY + F.browTilt)
      + '" stroke="' + HOOD.brow + '" stroke-width="' + (0.026 * R).toFixed(2)
      + '" fill="none" stroke-linecap="round"/>');
  }
  /* 腮红：大而实、压得很低（原型上它和嘴在同一高度，不是贴在眼睛下面）。 */
  for (const s of [-1, 1]) {
    e.push('<ellipse cx="' + px(s * F.blushX) + '" cy="' + py(F.blushY)
      + '" rx="' + (F.blushRx * R).toFixed(2) + '" ry="' + (F.blushRy * R).toFixed(2)
      + '" fill="' + HOOD.blush + '" opacity="0.5"/>');
  }
  /* 眼：眼白 → 瞳孔 → 瞳里的白星（三层，缺一层就不是这张脸）。
     🚨 眼白必须接近纯白：换成 #F3F0EC 这种「微暖灰白」时，它和粉脸的明度差太小，
     白圈直接消失、眼睛读起来只剩一颗小黑豆（第一版实测）。 */
  for (const s of [-1, 1]) {
    const ex = s * F.eyeX, ey = F.eyeY + F.irisDy;
    e.push('<ellipse cx="' + px(s * F.eyeX) + '" cy="' + py(F.eyeY)
      + '" rx="' + (F.eyeRx * R).toFixed(2) + '" ry="' + (F.eyeRy * R).toFixed(2)
      + '" fill="' + HOOD.eyeWhite + '"/>');
    e.push('<ellipse cx="' + px(ex) + '" cy="' + py(ey)
      + '" rx="' + (F.irisRx * R).toFixed(2) + '" ry="' + (F.irisRy * R).toFixed(2)
      + '" fill="' + HOOD.ink + '"/>');
    const sr = F.starR * R;
    e.push('<path d="' + starPathD(+px(ex + F.starDx), +py(ey + F.starDy), sr,
      sr * 0.44, sr * 0.16, sr * 0.22, 5) + '" fill="#fff"/>');
  }
  /* 鼻：一个朝上的小三角（尖在上、底圆），只有 0.1R 宽。
     🚨 别画成椭圆或圆点 —— 那在两只大眼中间会读成「第三只眼」。 */
  const nw = F.noseHalf, nh = F.noseH;
  e.push('<path d="M' + px(-nw) + ' ' + py(F.noseY - nh * 0.30)
    + ' Q' + px(-nw * 0.62) + ' ' + py(F.noseY + nh * 0.80) + ' ' + px(0) + ' ' + py(F.noseY + nh)
    + ' Q' + px(nw * 0.62) + ' ' + py(F.noseY + nh * 0.80) + ' ' + px(nw) + ' ' + py(F.noseY - nh * 0.30)
    + ' Q' + px(0) + ' ' + py(F.noseY - nh * 0.85) + ' ' + px(-nw) + ' ' + py(F.noseY - nh * 0.30)
    + ' Z" fill="' + HOOD.nose + '" opacity="0.9"/>');
  /* 嘴：一道极短的上弯弧（笑），宽度只有鼻子的两倍出头。原型上它就是「眼睛下方
     第二个小红点」，不是一道笑口 —— 画宽了整只娃气质就散了。
     🚨 线宽 0.028R（≈ 220px 预览里的 1.1px）是**下限**：嘴挪到 −0.70R 之后落在
     脸最浅的那一带，再把线收细到 0.022R 就只剩 0.86px，抗锯齿直接把它吃掉，
     整张脸看着像「没有嘴」。宽度可以极小，笔画不能极细。 */
  e.push('<path d="M' + px(-F.mouthHalf) + ' ' + py(F.mouthY)
    + ' Q' + px(0) + ' ' + py(F.mouthY - F.mouthRise * 2) + ' '
    + px(F.mouthHalf) + ' ' + py(F.mouthY)
    + '" stroke="' + HOOD.mouth + '" stroke-width="' + (0.028 * R).toFixed(2)
    + '" fill="none" stroke-linecap="round"/>');
  return e.join('');
}

/** 2D 的四角星屑 / 帽尖星（与 3D 共用 starOutline 的算法，只是半径不同）。 */
function sparkD(cx, cy, R) {
  return starPathD(cx, cy, R, R * 0.30, R * 0.26, R * 0.16, 4);
}

/** 连帽的头：**一个**水滴形闭合路径（下半是圆的脸框，上半一路收到帽尖），
 *  参数是「头心 + 头半径」。整只版和头像版共用它，头大小差一倍也只是换 R，
 *  两边必然同构。帽尖 = 头心 + (-0.75R, -1.88R)，与下面 3D 的
 *  TIP_X / TIP_Y 同源（那边头半径 = 1）。
 *
 *  🚨 一定是**一个**形状，不能「头圆 + 帽锥」两件叠。两个形状求并集，边界在
 *  两处交叉点各拐一下：轻则剪影上出现两个小凹角，重则帽边从圆里穿进穿出、
 *  中间凹出一个缺口（第一版实物就是「球上扣了个锥」）。合成一条曲线就没有
 *  交界，帽尖想多尖都行 —— 侧轮廓从左右极点**垂直**发出，正好与下半圆的
 *  切线一致，上下两段在极点处无缝。
 *  下半圆用两段三次贝塞尔近似（控制点 0.5523R 是标准圆近似值）。 */
function hoodHatPath(cx, cy, R) {
  const x = (k) => (cx + k * R).toFixed(2);
  const y = (k) => (cy + k * R).toFixed(2);
  return '<path d="M' + x(-1) + ' ' + y(0)
    /* 左轮廓：垂直起步 → 收到帽尖 */
    + ' C' + x(-1.02) + ' ' + y(-0.60) + ' ' + x(-0.92) + ' ' + y(-1.34)
    + ' ' + x(-0.78) + ' ' + y(-1.90)
    /* 右轮廓：一条从帽尖绕过头顶扫到右极点的长曲线。**必须还是一次贝塞尔**：
       拆成两段会在接缝处出现一个「肩」——曲率突变比折角还显眼（第二版实物
       的帽子右上方就鼓起一块像鱼鳍）。 */
    + ' C' + x(-0.05) + ' ' + y(-1.55) + ' ' + x(1.02) + ' ' + y(-0.92)
    + ' ' + x(1) + ' ' + y(0)
    /* 下半圆：脸框。必须用**两段**四分之一圆（控制点 0.5523R）。
       🚨 一段贝塞尔近似半圆要 4/3 R，写成 0.5523 会把下巴压成一条平底，
       脸从帽子里漏出来（第二版实物：腮红跑到黄色轮廓外面）。 */
    + ' C' + x(1) + ' ' + y(0.5523) + ' ' + x(0.5523) + ' ' + y(1)
    + ' ' + x(0) + ' ' + y(1)
    + ' C' + x(-0.5523) + ' ' + y(1) + ' ' + x(-1) + ' ' + y(0.5523)
    + ' ' + x(-1) + ' ' + y(0) + ' Z" fill="' + HOOD.suit + '"/>'
    /* 帽尖星：星心压在帽尖上，底下一个角埋进帽身，才像「穿」在尖上的。 */
    + '<path d="' + sparkPathAt(cx - 0.90 * R, cy - 2.08 * R, 0.26 * R)
    + '" fill="' + HOOD.suit + '"/>';
}

/** 五角星（尖角朝上）在绝对坐标处的 path —— 帽尖那颗星用。 */
function sparkPathAt(cx, cy, R) {
  return starPathD(cx, cy, R, R * 0.46, R * 0.16, R * 0.22, 5);
}

/** 一体袖：从「肩」到「手」的一条**锥形填充路径**，末端由两段二次贝塞尔收成圆
 *  手套（控制点 = 圆心 + r×(法向 ± 轴)，外顶点 = 圆心 + r×轴）。
 *  旧版是「一根 stroke 当胳膊 + 一个 circle 当手掌」—— 棍子接球，剪影上就是一个
 *  球接头，和 3D 那个「胶囊 + 球」是同一种拼接。现在整条袖子是一块料。
 *  肩那一头**不封口**（直线闭合）—— 它埋在身体里，封了反而多一道边。 */
function hoodArmPath(x0, y0, r0, x1, y1, r1) {
  const dx = x1 - x0, dy = y1 - y0;
  const L = Math.hypot(dx, dy) || 1;
  const ux = dx / L, uy = dy / L;          // 臂轴（指向手）
  const nx = -uy, ny = ux;                 // 左法向
  const f = (v) => v.toFixed(2);
  const ax = x0 + nx * r0, ay = y0 + ny * r0;
  const bx = x1 + nx * r1, by = y1 + ny * r1;
  const cx2 = x1 - nx * r1, cy2 = y1 - ny * r1;
  const dx2 = x0 - nx * r0, dy2 = y0 - ny * r0;
  const c1x = x1 + r1 * (nx + ux), c1y = y1 + r1 * (ny + uy);
  const ox = x1 + r1 * ux, oy = y1 + r1 * uy;
  const c2x = x1 + r1 * (ux - nx), c2y = y1 + r1 * (uy - ny);
  return 'M' + f(ax) + ' ' + f(ay)
    + 'L' + f(bx) + ' ' + f(by)
    + 'Q' + f(c1x) + ' ' + f(c1y) + ' ' + f(ox) + ' ' + f(oy)
    + 'Q' + f(c2x) + ' ' + f(c2y) + ' ' + f(cx2) + ' ' + f(cy2)
    + 'L' + f(dx2) + ' ' + f(dy2) + 'Z';
}

function hoodFull(size) {
  /* 整只星星娃（viewBox 48）。构图按 3D 的包围盒排：帽尖星在左上、篮子在左腰、
     举手 + 爱心在右上 —— 三处「不平衡」正是这个形象可爱的地方，别为了对称抹掉。
     最外层那个 transform 是「装框」用的：长帽把画面拔高了近 20%，不缩一下
     帽尖星会顶出 viewBox（外层 svg 是 overflow:visible，但父容器会裁）。
     🚨 x 方向是**加宽**不是缩：娃是竖长条，纵向已 95% 铺满、横向只剩 64%，
     与其它吉祥物并排显瘦小。sx = 0.925×1.12 绕帽中轴（cx=24）拉伸 —— 与 3D 的
     group.scale.x = 1.12 同一比例同一轴，两边必须同步（见下面 3D 部分）。 */
  return '<svg class="hood-mascot hood-mascot--full" viewBox="0 0 48 48"'
    + ' width="' + size + '" height="' + size + '" aria-hidden="true">'
    + '<g transform="translate(-1.6 5.7) scale(1.036 0.925)">'
    + '<g class="hood-body">'
    /* 脚：**画在身体之前、与身体同色**，上半截被肚子盖掉，只从底下露出一截。
       🚨 旧版是「深一档黄的两个扁椭圆压在身体上」—— 那两道色边就是「拼接」
       最刺眼的地方。连体衣的脚和身体是一块料，分界只靠外轮廓与中间那道沟。 */
    + '<ellipse cx="19.7" cy="41.4" rx="3.3" ry="3.1" fill="' + HOOD.suit + '"/>'
    + '<ellipse cx="28.3" cy="41.4" rx="3.3" ry="3.1" fill="' + HOOD.suit + '"/>'
    /* 身体：一个胖梨形（下宽上窄），与头大力相交 ⇒ 没有脖子 */
    + '<ellipse cx="24" cy="33.6" rx="9.4" ry="9.0" fill="' + HOOD.suit + '"/>'
    /* 衣摆星屑 */
    + '<path d="' + sparkD(20.0, 39.4, 1.15) + '" fill="' + HOOD.cream + '" opacity="0.95"/>'
    + '<path d="' + sparkD(24.0, 40.6, 1.5) + '" fill="' + HOOD.cream + '"/>'
    + '<path d="' + sparkD(28.2, 39.2, 0.95) + '" fill="' + HOOD.cream + '" opacity="0.9"/>'
    /* 左臂：垂下来挎篮子。一体袖（同色锥形 + 收圆的手套），手心正好落在提手顶点。 */
    + '<path d="' + hoodArmPath(16.6, 29.4, 1.95, 11.5, 28.4, 1.80)
    + '" fill="' + HOOD.suit + '"/>'
    /* 篮子：筐体 + 筐口 + 两道编织线 + 提手（提手顶点正好落在手心 = 「拎着」） */
    + '<path d="M8.1 31.0 L14.7 31.0 L13.8 37.9 Q13.7 38.8 12.8 38.8 L10.0 38.8'
    + ' Q9.1 38.8 9.0 37.9 Z" fill="' + HOOD.basket + '"/>'
    + '<ellipse cx="11.4" cy="31.0" rx="3.3" ry="1.05" fill="' + HOOD.basketDeep + '"/>'
    + '<path d="M8.5 33.8 Q11.4 34.5 14.3 33.8" stroke="' + HOOD.basketDeep
    + '" stroke-width="0.42" fill="none" opacity="0.7"/>'
    + '<path d="M8.8 36.2 Q11.4 36.9 14.0 36.2" stroke="' + HOOD.basketDeep
    + '" stroke-width="0.42" fill="none" opacity="0.7"/>'
    + '<path d="M8.6 31.2 C8.6 27.4 14.2 27.4 14.2 31.2" stroke="' + HOOD.basketDeep
    + '" stroke-width="0.95" fill="none" stroke-linecap="round"/>'
    /* 右手：举起比「V」，抛出的爱心飘在右上。同样是**一体袖**（同色锥形 + 手套）。 */
    + '<path d="' + hoodArmPath(31.2, 29.0, 1.90, 34.5, 23.3, 2.05)
    + '" fill="' + HOOD.suit + '"/>'
    /* V 手势：两个钝瓣从手套顶端分开（同色、根部埋进手套里）—— 只画一根就成了
       「点赞」。🚨 起点必须在手套内（距手心 < r），否则又是「插了两根棍」。 */
    + '<path d="M34.0 22.5 L33.2 19.4" stroke="' + HOOD.suit + '" stroke-width="1.7" stroke-linecap="round"/>'
    + '<path d="M35.2 22.5 L37.0 20.2" stroke="' + HOOD.suit + '" stroke-width="1.7" stroke-linecap="round"/>'
    + '<path class="hood-heart" d="M38.7 18.9 c-0.85-1.15-2.45-0.65-2.45 0.5 0 1.15 1.2 2.0 2.45 2.85'
    + ' 1.25-0.85 2.45-1.7 2.45-2.85 0-1.15-1.6-1.65-2.45-0.5 Z" fill="' + HOOD.heart + '"/>'
    /* 连帽本体（= 头 + 帽，一条路径；盖住身体上沿） */
    + hoodHatPath(24, 18.8, 10.2)
    /* 脸：比帽子小一圈，四周留出帽檐；脸心比帽心低 0.4。
       🚨 脸心从 19.6 提到 19.2：脸按 1.06 的比例拉长后，底边会顶到帽沿上
       （19.6 + 9.01 = 28.61 vs 帽底 29.0，只剩 0.4 的下帽檐 = 220px 下 1.8px）。
       实测原型是「下巴几乎压在帽口上、额头被帽子吃掉一大截」，所以上移脸心
       比放大帽子安全 —— 帽子一放大，帽尖会顶出 viewBox。 */
    + hoodFacePath(24, 19.2, 8.5)
    /* 五官：与 26px 头像版共用 hoodFaceParts，两张脸必然同一张 */
    + hoodFaceParts((k) => (24 + k * 8.5).toFixed(2), (k) => (19.2 - k * 8.5).toFixed(2), 8.5)
    + '</g></g></svg>';
}

function hoodFace(size) {
  /* 紧凑形态（26px 消息头像）：只画「长帽 + 脸 + 帽尖星」，去掉手 / 篮 / 爱心。
     帽半径放到 15.6 顶满画面 —— 帽子那条从脸边收到尖的**锥形剪影** + 左上那颗
     小星，是这个形象在 26px 下唯一还认得出的两个特征。五官按同一比例放大，
     细线不消失。外层 transform 同样只是把长帽装进 viewBox；x 与 hoodFull 同步
     加宽 1.12 倍（绕帽中轴，见下面 3D 部分 group.scale.x 的注释）。 */
  return '<svg class="hood-mascot hood-mascot--face" viewBox="0 0 48 48"'
    + ' width="' + size + '" height="' + size + '" aria-hidden="true">'
    + '<g transform="translate(2.15 10.5) scale(0.9923 0.886)">'
    + '<g class="hood-body">'
    /* 帽檐必须留够：脸一旦顶满帽子，小尺寸下就只剩「一个黄色圆球上有张脸」，
       帽子和脸的层次全丢（26px 的原话就是「看不出戴了帽子」）。
       半径比 15.6 : 11.9 ≈ 76%，四周留 3.6 的黄圈。 */
    + hoodHatPath(24, 25.4, 15.6)
    + hoodFacePath(24, 27.0, 11.9)
    + hoodFaceParts((k) => (24 + k * 11.9).toFixed(2), (k) => (27.0 - k * 11.9).toFixed(2), 11.9)
    + '</g></g></svg>';
}

/* ------------------------------------------------------------
 * 内置吉祥物 ④：龙猫（灰绒大肚 + 尖耳朵 + 头顶一片叶子）
 * ------------------------------------------------------------ */
/* 身体是一条**超椭圆回转面**的侧影：toroBodyR(y) = 高度 y 处的半宽。
 * 🚨 本文件 3D 部分**直接用这两个常量**生成 LatheGeometry，2D 的肚子轮廓
 *   也直接采样同一条曲线（toroBodyPath）—— 两套图的剪影是**同一条数学曲线**，
 *   不是「各自画一个胖椭圆」（那样 2D / 3D 的胖瘦必然不一样）。
 * EXP < 0.5 让侧壁比正球更鼓（0.5 = 正球，0.42 = 肚子更圆）；
 * TAPER 让上半身收窄 —— 龙猫是「上窄下宽」的，纯球体会在肩上鼓出来像个葫芦。
 * 为什么不用「头球 + 身球」：龙猫的头和身子是**一整块**，两个球拼出来的接缝
 * 在灰色上比小熊（有毛色深浅掩护）更明显，一叠就是一个葫芦腰。 */
/* ============================================================
 * 模型 ③：星星娃（穿星星连帽衣的胖娃娃）
 * ============================================================ */
/* 调色板：正黄连帽衣 + 蜜桃脸 + 实心腮红 + 藤编篮子。与上面 2D 的 HOOD 表
   逐色对齐（2D 是回退形态，两套配色漂移就会出现「WebGL 失败后换了个娃」）。 */
const HC = {
  suit: 0xFFC63F,
  /* 与上面 2D 同步：sleeve / suitDeep 两个「深一档」色号已删除 —— 手脚与
     身体同色才是一体（见 buildHoodView 里的一体袖 / 连体脚）。 */
  skin: 0xF6B9B2,     // 与 2D 的 HOOD.skin 同色（软粉，不是蜜桃橙）
  ink: 0x3A1C14,
  eyeWhite: 0xFFFFFF, // 眼白：**纯白**。微暖灰白和粉脸明度差太小，白圈会整个消失
  brow: 0x8A5347,
  nose: 0xDE7C64,
  mouth: 0xB26A5A,
  blush: 0xE8785F,
  cream: 0xFFF3D6,
  basket: 0xD79E5A,
  basketDeep: 0xB87A3C,
  heart: 0xF45C5C,
  white: 0xFFFFFF,
};

/* 脸的位置 / 半径。这几个数是「帽檐厚度」的唯一控制点：
   脸从帽球正面顶出来越多，帽檐看起来越薄；反过来脸就缩进帽子里。
   🚨 FACE_R 是**最宽处的半宽**（不是平均半宽）：脸是一条上下不对称的蛋形母线
   （见本文件上面的 HOOD_FACE_SHAPE），最宽点落在腮帮、也就是眼睛下方。
   半高 = FACE_R × 1.06。0.74 / z 0.50 是试出来的——正脸开口半径约 0.70
   （帽半径的 70%），四周留一圈 0.3 的黄边，既像帽子又不遮脸。 */
const FACE_R = 0.74, FACE_Y = -0.02, FACE_ZC = 0.50;

/* 帽尖（在头坐标系里，已含弯折后的位移）。
   1.88 = 头顶（1.0）再往上 0.88 —— 参考图实测「帽尖高出头顶约 0.53 个半径」，
   用户又明确要求「帽子还要长一些」，这里给到 0.88（几乎是实测值的 1.7 倍），
   帽子的「长」才一眼看得出来。改这个数要同步 2D 的 hoodHatPath（同一个比例）。 */
const TIP_Y = 1.88, TIP_X = -0.75;

/* ---------------- 帽身：一条从脸两侧一路收成尖的长连帽 ----------------
   🚨 这是**一整块曲面**，不是「球 + 锥」两件拼起来。拼两件必然在交界处留一圈
   折痕 —— toon 材质只有 8 档灰度，折痕会被明暗差放大成一道明显的箍，
   看起来就像「头上扣了个帽子」而不是「穿着连帽衣」。实物的连帽本来就是
   从脸边连续收到帽尖的一个曲面。
   做法：以 y 为参数取一条**轮廓母线** —— 下半段直接就是头球的圆
   （sqrt(1-y²)，所以和脸那一圈完全连续），中段是贝塞尔（起点切线 = 圆的切线，
   否则会有一道折痕），末端收成尖。再把母线绕 Y 回转（LatheGeometry）成面，
   最后按 y 把顶点整体往左推 —— 帽尖就歪到左上角，这是参考图最有辨识度的一笔。
   🚨 别退回「叠一串小球」的做法：球间距再密，交线也会在锥面上留下一圈圈波纹。 */
function hoodGeometry(T) {
  const YC = 0.45;
  const R0 = Math.sqrt(1 - YC * YC);          // 0.893，正好落在头球上
  /* 贝塞尔控制点：P1-P0 = (0.55, -0.276) ⇒ 斜率 -0.502，与圆在该点的切线
     （dr/dy = -y/r = -0.504）重合。差这一点点就是「一道箍」和「一个曲面」
     的区别，别随手改 P1。P2→P3 很陡 ⇒ 帽尖是尖的，不是圆头。 */
  const P0 = [YC, R0], P1 = [1.00, 0.617], P2 = [1.64, 0.30], P3 = [TIP_Y, 0.015];

  const pts = [];
  for (let y = -0.95; y < YC; y += 0.05) pts.push(new T.Vector2(Math.sqrt(1 - y * y), y));
  for (let i = 0; i <= 26; i++) {
    const t = i / 26, u = 1 - t;
    const a = u * u * u, b = 3 * u * u * t, c = 3 * u * t * t, d = t * t * t;
    pts.push(new T.Vector2(Math.max(a * P0[1] + b * P1[1] + c * P2[1] + d * P3[1], 0.004),
      a * P0[0] + b * P1[0] + c * P2[0] + d * P3[0]));
  }

  const geo = new T.LatheGeometry(pts, 44);
  /* 弯折：y 超过 YB 的部分按二次曲线往 -x 推。YB 取 0.72 —— 必须高于脸的开口
     （开口顶在 y≈0.63），否则连帽会把眉毛那一带整体推歪，脸和帽檐就对不上了。
     d 归一化到 0~1，帽尖正好落在 TIP_X。 */
  const YB = 0.72;
  const pos = geo.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    const y = pos.getY(i);
    if (y <= YB) continue;
    const d = (y - YB) / (TIP_Y - YB);
    pos.setX(i, pos.getX(i) + TIP_X * d * d);
    pos.setZ(i, pos.getZ(i) - 0.05 * d);
  }
  pos.needsUpdate = true;
  geo.computeVertexNormals();
  return geo;
}

/** 一体袖的母线回转体：从肩（y<0 的那一段是埋进躯干的根）平滑收到手腕，
 *  末端一段 90° 圆弧直接收成圆手套 —— **没有一个球接头**。
 *  与 2D 的 hoodArmPath 是同一组参数（rRoot / rWrist / 长度），两边同一条袖子。 */
function sleeveGeometry(T, L, rRoot, rWrist) {
  const ROOT_Y = -0.14;                 // 根部：埋进躯干里的那一段
  const pts = [new T.Vector2(rRoot, ROOT_Y)];
  const wristY = L - rWrist;
  for (let i = 1; i <= 6; i++) {
    const u = i / 6;
    /* smoothstep 收细：线性收会在肩那一头留一个可见的锥尖 */
    const k = u * u * (3 - 2 * u);
    pts.push(new T.Vector2(rRoot + (rWrist - rRoot) * k, ROOT_Y + (wristY - ROOT_Y) * u));
  }
  for (let i = 1; i <= 12; i++) {       // 末端半球帽（收口那一点 x=0 是极点）
    const th = (Math.PI / 2) * (i / 12);
    pts.push(new T.Vector2(rWrist * Math.cos(th), wristY + rWrist * Math.sin(th)));
  }
  return new T.LatheGeometry(pts, 24);
}

function buildHoodView(T) {
  const { toon, soft } = makeToonKit(T);
  const { ball, ellip } = meshKit(T);

  const group = new T.Group();
  /* 横向加宽（2026-10-25）：娃是「帽尖 + 细长身」的竖长条，frameCamera 按
     max(宽, 高) 取景时被高度钉死 ⇒ 纵向已铺满、横向只剩 ~82%，与小熊 / 龙猫
     并排就显得瘦小。整组绕中轴（x=0）做非均匀拉伸 x×1.12：宽 3.3 → 3.7 仍小于
     高 4.6，取景不变 ⇒ 纵向不变、横向 +12%，视觉块面直接变大。所有「手要伸出
     轮廓外」「肩点埋进躯干」等判据都是相对轮廓的，整组拉伸不破坏任何一条；
     脸的蛋形母线也随之中轴对称加宽（高宽比 0.92 → 0.82，更贴参考实拍的圆脸）。
     🚨 2D（本文件上面的 hoodFull / hoodFace）用同一比例做 x 拉伸 —— 两边
     必须同步，否则切 WebGL 会「忽然变瘦」。 */
  group.scale.x = 1.12;

  /* ---------------- 身体：胖梨形，与头大力相交 ⇒ 没有脖子 ---------------- */
  /* bodyGroup 原点放腹部中心：呼吸缩放绕肚子，否则一吸气整只娃会往脚下沉。 */
  const bodyGroup = new T.Group();
  bodyGroup.position.set(0, -0.66, 0);
  group.add(bodyGroup);
  bodyGroup.add(ellip(0.82, toon(HC.suit), 0, 0, 0, 1.0, 0.95, 0.90));

  /* 脚：连体衣的脚 —— **与躯干同色、大半埋进躯干**，只从肚子底下露出一截。
     🚨 旧版是「深一档黄的两个扁球压在身体下方」：那道色边 + 那条硬交线就是
     「拼接」最刺眼的地方（用户原话：手脚和身体是一体的）。连体衣的脚本来就
     是同一块料 —— 分界交给轮廓与 toon 的明暗转折去读，不靠换色。
     🚨 埋深是判据：中心 y 必须落在躯干轮廓**以内**（躯干在 y=-0.62 处半宽
     0.435 > 0.33），只让脚的下半截探出躯干底（脚底 -0.96 vs 躯干底 -0.78）。 */
  for (const s of [-1, 1]) {
    bodyGroup.add(ellip(0.30, toon(HC.suit), s * 0.33, -0.62, 0.04, 0.90, 1.13, 1.00));
  }

  /* 衣摆星屑：三颗薄片，贴在身体前下方。中心 z 取在球面上 —— 埋进去看不见，
     凸太多会像贴纸飞起来。 */
  const sparks = [];
  for (const [sx, sy, sz, sr] of [[0.26, -0.54, 0.52, 0.085], [-0.20, -0.62, 0.49, 0.062],
    [0.03, -0.68, 0.47, 0.11]]) {
    const ch = starChip(T, toon(HC.cream), sr, 0.028);
    ch.position.set(sx, sy, sz);
    bodyGroup.add(ch);
    sparks.push(ch);
  }

  /* ---------------- 两条袖子：一体回转体 ---------------- */
  /* 🚨 旧版一只手是三件套：拉长椭球当上臂 + 一个球当手掌 + 两根胶囊当手指，
     而且用的是比躯干深一档的 sleeve 色 —— 色差与球接头都在喊「我是拼上去的」。
     连体衣的袖子和身体是**同一块料**：现在颜色同躯干，几何是「一条母线从肩
     一路收到手腕、末端自己收成圆手套」，中间没有任何接头。
     手指保留（比 V 是这个形象的招牌），但改成手套末端分出的两个钝瓣：同色、
     根部埋进手套里，读起来是「手套分了两瓣」而不是「插了两根棍」。
     🚨 肩点必须落在躯干表面**以内**（袖根埋进躯干，才算「长出来」）：
     躯干半轴 (0.82, 0.779, 0.738)，右肩方向单位向量上的表面距离 0.805，
     肩点取 0.78 ⇒ 埋进去 0.025。贴在皮上（>0.805）就会露出袖根的圆截面。 */
  const ARM = { rRoot: 0.185, rWrist: 0.145, fingerR: 0.055, fingerLen: 2.4 };
  const makeArm = (sx, sy, sz, handX, handY) => {
    /* 两层结构：外层 group 只供**动画**转（update() 会每帧覆写它的 rotation.z），
       内层 pivot 承载袖子的**朝向** —— 混在一层上，方向会被动画第一帧冲掉，
       整条袖子垂回竖直（第二版实物就是两只手无力下垂）。 */
    const g = new T.Group();
    g.position.set(sx, sy, sz);
    const pivot = new T.Group();
    g.add(pivot);
    const dx = handX - sx, dy = handY - sy;
    const L = Math.hypot(dx, dy);
    /* 袖子沿局部 +y 建模，pivot 把它转到 (dx, dy) 方向：+y 旋转 θ 后 = (−sinθ, cosθ) */
    pivot.rotation.z = Math.atan2(-dx, dy);
    pivot.add(new T.Mesh(sleeveGeometry(T, L, ARM.rRoot, ARM.rWrist), toon(HC.suit)));
    return { group: g, pivot, tip: [dx, dy], L };
  };
  /* 右手：举起比 V。🚨 手必须**伸出躯干和帽子的轮廓之外**（帽半宽 1.02、
     躯干半宽 0.82）：手心 (1.30, 0.86) 距中线 1.54，整条袖子的外段都在
     轮廓外 —— 旧参数 (1.12, 0.92) 太竖，整条袖子躲在躯干+帽子后面，
     实物只剩两个手指瓣悬在半空（第一版实物就是这样）。 */
  const armRp = makeArm(0.70, 0.28, 0.24, 1.30, 0.86);
  const armR = armRp.group;   // 动画仍引用外层 group（挥手绕肩转）
  /* V 手势：两个钝瓣从**手套顶端**（pivot 局部 (0, L)）向外分开 ±25°，根部埋进
     手套 0.03。🚨 坐标必须按 pivot 局部系算（袖子沿 +y）—— 拿世界方向当局部
     坐标用，手指会飞到手掌外面去（第三版实物：V 悬在爱心底下）。 */
  for (const ang of [0.44, -0.44]) {
    const dir = [-Math.sin(ang), Math.cos(ang)];
    const f = ellip(ARM.fingerR, toon(HC.suit),
      dir[0] * 0.10, armRp.L + dir[1] * 0.10 - 0.02, 0.02, 1.0, ARM.fingerLen, 1.0);
    f.rotation.z = ang;
    armRp.pivot.add(f);
  }
  bodyGroup.add(armRp.group);

  /* 左手：垂下去挎篮子。手心落在**篮子提手的顶点**上 —— 抓着提手而不是悬在
     它上方，才有「挎着」的意思。同理手要伸到轮廓外（x −1.26 < −帽宽 1.02）。 */
  const armLm = makeArm(-0.74, 0.26, 0.22, -1.26, -0.44);
  bodyGroup.add(armLm.group);
  const armL = armLm.group;

  /* ---------------- 头 + 帽 ---------------- */
  const headGroup = new T.Group();
  headGroup.position.set(0, 0.58, 0);
  group.add(headGroup);
  /* 帽身 = 整个头：一块长锥形回转面（见 hoodGeometry）。刻意略扁 z 0.99、
     略宽 x 1.02 —— 太圆会像气球。
     ⚠️ 它同时承担「头顶」和「帽尖」两个职责，所以不能像熊那样再叠一个头球：
     两个回转面套在一起，交界处一定出现一圈折痕。 */
  const hood = new T.Mesh(hoodGeometry(T), toon(HC.suit));
  hood.scale.set(1.02, 1, 0.99);
  headGroup.add(hood);

  /* 脸：一条**上下不对称的旋转体母线**（蛋形：额头略收、眼睛下方腮帮鼓出来、
     下巴快速收圆），z 方向压扁到 0.80 变成一块「盘状」的软脸。
     🚨 不能退回「球体 + scale」：球体的最宽点在正中，正面看就是一个均匀的球面，
     光打上去没有转折 —— 实拍的脸在腮帮处有一道明确的明暗转折，「立体感」全靠它。
     🚨 也不能叠两个球（上半脸 + 腮帮）：「球 + 球」的交线在 toon 的 8 档灰度下
     会被放大成一道箍（帽身已经踩过这个坑）。
     母线采样 2D 用的同一条 hoodFaceR —— 两边必然同形。 */
  const FR = FACE_R, FRY = FACE_R * HOOD_FACE_SHAPE.ry, FRZ = FACE_R * 0.80;
  const facePts = [];
  for (let i = 0; i <= 64; i++) {
    const t = -1 + (2 * i) / 64;
    facePts.push(new T.Vector2(Math.max(hoodFaceR(t) * FR, 0.0006), t * FRY));
  }
  const face = new T.Mesh(new T.LatheGeometry(facePts, 52), toon(HC.skin));
  face.scale.z = 0.80;
  face.position.set(0, FACE_Y, FACE_ZC);
  headGroup.add(face);
  /* 🚨 这里**故意没有**「帽口深黄环」（旧版有，半径 0.70 的 Torus）。
     脸的轮廓在 2026-10-25 从椭球换成蛋形母线之后，最宽点落到腮帮（比赤道还宽），
     0.70 的环就会被脸从里侧撑破 —— 环外漏出一条没被包住的脸边，正面看是
     「脸上鼓出一块三角形的肉」；把环放大到 0.80 也不行，环的内缘正好压在
     脸的最宽处，交界变成一条多边形硬边。
     去掉之后脸与帽身的交线直接露出来，Lathe（52 段）与帽身（44 段）的这条
     交线本身足够平滑，也正好是参考图里那种「毛绒帽口贴着腮帮」的样子。 */

  /* ---- 五官：比例全部来自本文件上面的 HOOD_FACE（与 2D 同源）----
     🚨 脸是**球面**，所以每个贴脸件都必须「沿该处的法线摆」而不是拍一条常数 z。
     这是这个模型最容易做错的一处：平片贴在球面上时，片心外凸、片缘悬空 ——
     腮红那种宽 0.63R 的东西，外缘会飘在脸前 0.1，半透明下就是一片浮起来的红影。
     `onFace(dx, dy, inset)` 统一给出「脸面上那一点 + 朝外的单位法线」。 */
  const F = HOOD_FACE;
  const RYT = HOOD_FACE_SHAPE.ry;
  const Z_AXIS = new T.Vector3(0, 0, 1);
  /* 脸在 dy（以最宽半宽 FR 为单位）处的水平半宽，**归一化**（最宽处 = 1）。
     🚨 全套几何都必须在归一化空间里算：dx / dy / rx 都是「除以 FR」之后的值，
     z 用 FRZ 换回世界。混着用一个（rx 取世界值、dx 取归一化）会让 sqrt 里的
     两项差 0.74 倍 —— 算出来的 z 偏大 35%，眼睛和腮红整组浮在脸前面 0.1，
     看起来像「两只眼睛贴在面罩上」，而不是长在脸上。 */
  const rxN = (dy) => hoodFaceR(dy / RYT);
  /* d(rxN)/d(dy) —— 腮帮的外扩率。法线的 y 分量完全由它决定。 */
  const dRxAt = (dy) => {
    const h = 3e-3;
    return (hoodFaceR((dy + h) / RYT) - hoodFaceR((dy - h) / RYT)) / (2 * h);
  };
  /* 脸面上那一点的 z（世界）。每个高度上都是一个椭圆截面
     （x 半轴 = rxN·FR、z 半轴 = rxN·FRZ），所以这个式子是**精确**的。 */
  const faceZ = (dx, dy) => {
    const rx = rxN(dy);
    return FACE_ZC + FRZ * Math.sqrt(Math.max(0, rx * rx - dx * dx));
  };
  /* 法线 = ∇G，G = (x/rxN)² + (z/(0.80·rxN))² − 1，且 rxN 随 y 变（全归一化坐标）。
     🚨 少了 ∂G/∂y 这一项（= 把脸当成椭球）时，腮帮以上的贴件会朝下偏、
     腮帮以下的朝上偏 —— 腮红外缘会明显翘离脸面。 */
  const faceNormal = (dx, dy) => {
    const rx = rxN(dy);
    const zz = Math.sqrt(Math.max(0, rx * rx - dx * dx));
    const dr = dRxAt(dy);
    const nx = dx / (rx * rx);
    const nz = zz / (0.64 * rx * rx);
    const ny = -dr * (dx * dx + (zz * zz) / 0.64) / (rx * rx * rx);
    return new T.Vector3(nx, ny, nz).normalize();
  };
  /* 把网格摆到脸面上、沿法线往里埋 inset，并让它自己的 +z 对齐法线。 */
  const onFace = (m, dx, dy, inset) => {
    const n = faceNormal(dx, dy);
    m.position.set(dx * FR, FACE_Y + dy * FR, faceZ(dx, dy)).addScaledVector(n, -inset);
    m.quaternion.setFromUnitVectors(Z_AXIS, n);
    return m;
  };

  const makeEye = (sx) => {
    const g = new T.Group();
    /* 整组摆到眼球中心的脸面上并随法线倾斜 —— 之后组内的局部 z 就是「离开脸面
       的距离」，正负号直白：-0.038 = 埋进去 0.038。 */
    onFace(g, sx * F.eyeX, F.eyeY, 0);
    /* 眼白：一枚压进脸里的透镜（rz 0.070，只外凸 0.032）。
       🚨 凸出量必须小：原型是「印在硅胶脸面上的大眼睛」，不是两块白瓷片。
       第一版 rz 0.075 又抬到 −0.024 时，正面看白圈立成了护目镜的边。 */
    g.add(ellip(1, toon(HC.eyeWhite), 0, 0, -0.038,
      F.eyeRx * FR, F.eyeRy * FR, 0.070));
    /* 瞳孔 + 白星放进同一个子组：追指针时两者一起动。
       分开动会让星星在瞳孔上滑动 —— 那是「高光」，不是贴纸。 */
    const pg = new T.Group();
    pg.position.set(0, F.irisDy * FR, 0);
    pg.add(ellip(1, toon(HC.ink), 0, 0, 0.004,
      F.irisRx * FR, F.irisRy * FR, 0.042));
    const sr = F.starR * FR;
    const star = new T.Mesh(new T.ExtrudeGeometry(
      starShapeOf(T, sr, sr * 0.44, sr * 0.16, sr * 0.22, 5),
      { depth: 0.010, bevelEnabled: false, curveSegments: 6 },
    ), toon(HC.white));
    /* 贴到「瞳孔椭球在那个偏移处的前表面」上：ndx / ndy 是白星在瞳孔内的归一化
       坐标，kz 是椭球面在该处的 z 系数。拍常数 z 的话要么埋掉要么悬空。 */
    const kz = Math.sqrt(Math.max(0, 1
      - Math.pow(F.starDx / F.irisRx, 2) - Math.pow(F.starDy / F.irisRy, 2)));
    star.position.set(F.starDx * FR, F.starDy * FR, 0.004 + 0.042 * kz - 0.006);
    pg.add(star);
    g.add(pg);
    g.userData.pupil = pg;
    return g;
  };
  const eyeL = makeEye(-1), eyeR = makeEye(1);
  headGroup.add(eyeL); headGroup.add(eyeR);

  /* 眉：一道很细的环弧，外端低、内端高（原型上它只是道影子，粗了就成了皱眉）。
     Torus 取 90° 弧、绕 z 转到「弧顶朝上」= +45°，再按左右加一点倾斜。 */
  const browTilt = Math.atan2(F.browTilt, F.browHalf);
  for (const s of [-1, 1]) {
    const brow = new T.Mesh(new T.TorusGeometry(F.browHalf * FR, 0.010, 6, 14, Math.PI * 0.5),
      toon(HC.brow));
    onFace(brow, s * F.browX, F.browY, 0.004);
    /* 法线倾角与小弧的倾角叠加：rotZ 在局部帧里作用，直接相加即可。 */
    brow.rotateZ(Math.PI * 0.25 - s * browTilt);
    headGroup.add(brow);
  }

  /* 鼻：一个 0.1R 量级的小红点（原型上几乎看不出，就是眼睛下面第一颗点）。
     🚨 做成扁椭球而不是「小球凸出来」：球在侧脸会顶成一颗红豆。 */
  headGroup.add(onFace(ellip(1, toon(HC.nose), 0, 0, 0,
    F.noseHalf * FR, F.noseH * FR * 0.82, 0.030), 0, F.noseY, 0.010));

  /* 嘴：极短的一道半环（Torus 取半圈 + 转 180° 朝下 = 上弯的笑）。
     半径 0.043、管径 0.0105 —— 在 220px 预览里也只有一两个像素，这是刻意的。
     🚨 管径别再往下收：嘴挪到 −0.70R（脸最浅的那一带）之后，0.009 的管径
     只剩 0.68px，被抗锯齿吃掉，整张脸看着像「没有嘴」。宽度可以极小，笔画不能极细。 */
  const mouth = new T.Mesh(new T.TorusGeometry(F.mouthHalf * FR, 0.0105, 6, 16, Math.PI),
    toon(HC.mouth));
  onFace(mouth, 0, F.mouthY, 0.004);
  mouth.rotateZ(Math.PI);
  headGroup.add(mouth);

  /* 腮红：大而实、压得很低（和嘴同一高度）。沿法线贴 + 只埋 0.012，
     边缘才不会「浮」在脸前面 —— 这是 semi-transparent 最容易穿帮的地方。 */
  for (const s of [-1, 1]) {
    headGroup.add(onFace(ellip(1, soft(HC.blush, 0.58), 0, 0, 0,
      F.blushRx * FR, F.blushRy * FR, 0.045), s * F.blushX, F.blushY, 0.012));
  }

  /* ---------------- 帽尖星 ----------------
     帽尖是个尖，星星直接挂在尖上（参考图就是这样）。原先「一串小球组成的软
     尾巴」被长帽身吸收掉了 —— 帽身自己会弯，不用再单做尾巴。
     星星自带一点自身摆动（见 update）：帽身是刚性曲面弯不动，帽尖星晃起来
     同样能读出「软」，而且不会在帽子上撕出一道缝。 */
  const tipStar = new T.Mesh(new T.ExtrudeGeometry(
    starShapeOf(T, 0.26, 0.12, 0.045, 0.06, 5),
    { depth: 0.10, bevelEnabled: true, bevelThickness: 0.05, bevelSize: 0.03,
      bevelSegments: 4, curveSegments: 8 },
  ), toon(HC.suit));
  /* 星心略微越过帽尖（0.02）并往 +z 抬 0.06：完全贴在尖端会被圆锥侧面吃掉
     半个星角，看着像「缺了一角」。 */
  const starBaseX = TIP_X - 0.10, starBaseY = TIP_Y + 0.16;
  tipStar.position.set(starBaseX, starBaseY, 0.04);
  tipStar.rotation.z = -0.22;      // 跟着帽尖的走向微微歪一点，比正着摆自然
  headGroup.add(tipStar);

  /* ---------------- 篮子（挎在左手）---------------- */
  /* 三个件：开口圆筒 + 筐口圆环 + 半圆提手。开口筒必须 DoubleSide，
     否则从上方看进去是个透明的洞。 */
  const basket = new T.Group();
  basket.position.set(-1.26, -1.38, 0.24);
  const bodyCyl = new T.Mesh(
    new T.CylinderGeometry(0.34, 0.26, 0.42, 22, 1, true),
    toon(HC.basket, { side: T.DoubleSide }),
  );
  basket.add(bodyCyl);
  const bottom = new T.Mesh(new T.CircleGeometry(0.26, 22), toon(HC.basket, { side: T.DoubleSide }));
  bottom.rotation.x = -Math.PI / 2;
  bottom.position.y = -0.21;
  basket.add(bottom);
  const rimMesh = new T.Mesh(new T.TorusGeometry(0.34, 0.035, 8, 26), toon(HC.basketDeep));
  rimMesh.rotation.x = Math.PI / 2;
  rimMesh.position.y = 0.21;
  basket.add(rimMesh);
  for (const wy of [-0.10, 0.04]) {
    const weave = new T.Mesh(new T.TorusGeometry(0.30 + wy * 0.2, 0.012, 6, 24), toon(HC.basketDeep));
    weave.rotation.x = Math.PI / 2;
    weave.position.y = wy;
    basket.add(weave);
  }
  const handle = new T.Mesh(new T.TorusGeometry(0.26, 0.028, 8, 20, Math.PI), toon(HC.basketDeep));
  handle.position.y = 0.21;
  basket.add(handle);
  group.add(basket);

  /* ---------------- 爱心（举手上方飘着）---------------- */
  /* 心形用两条贝塞尔 + 一个 V 形缺口，比用圆形拼更像一颗心。
     挤出后整体缩放 —— 直接改 Shape 的坐标会同时影响倒角尺寸，不好调。 */
  const hs = new T.Shape();
  hs.moveTo(0, -0.16);
  hs.bezierCurveTo(0.20, -0.02, 0.20, 0.15, 0.09, 0.19);
  hs.bezierCurveTo(0.035, 0.21, 0.005, 0.17, 0, 0.12);
  hs.bezierCurveTo(-0.005, 0.17, -0.035, 0.21, -0.09, 0.19);
  hs.bezierCurveTo(-0.20, 0.15, -0.20, -0.02, 0, -0.16);
  const heart = new T.Mesh(new T.ExtrudeGeometry(hs, {
    depth: 0.07, bevelEnabled: true, bevelThickness: 0.03, bevelSize: 0.02,
    bevelSegments: 3, curveSegments: 10,
  }), toon(HC.heart));
  heart.scale.setScalar(1.28);
  /* 🚨 x 必须明显大于帽球半径（1.02）：心贴在 1.02 处会和脸/帽在屏幕上重叠，
     看着像脸颊上贴了一块红胶布（v1 的实物）。 */
  heart.position.set(1.50, 0.60, 0.38);
  group.add(heart);

  const scene = new T.Scene();
  scene.add(group);
  lightScene(T, scene);
  const { camera, box, size } = frameCamera(T, group);
  try {
    scene.add(makeShadowPatch(T, box.min.y + 0.02, size.x * 0.40, '60,40,18'));
  } catch { /* 无 2d context */ }

  let blinkAt = 1.1, blinkStart = -1;
  const heartBaseY = heart.position.y;
  const starBaseRot = tipStar.rotation.z;

  return {
    scene, camera, group,
    update(t, dt, curX, curY) {
      /* 呼吸：很轻（1.5%），娃是「站着」的，起伏大了像在喘 */
      const breath = Math.sin(t * 1.8);
      bodyGroup.scale.set(1 + 0.012 * breath, 1 + 0.016 * breath, 1 + 0.012 * breath);

      group.position.y = 0.05 * Math.sin(t * 1.55);
      /* 自转 ±0.30 rad：再大背面（没有脸）会露太多；这个幅度只是让人看出是立体的 */
      group.rotation.y = 0.30 * Math.sin(t * 0.5);
      group.rotation.z = 0.03 * Math.sin(t * 1.05);

      /* 头：歪头 + 追指针。追指针幅度 0.14 与熊一致 —— 大了像摇头娃娃。
         加了长帽之后歪头的可读性更强：帽尖甩出去的那段位移放大了同一个小角度。 */
      headGroup.rotation.z = 0.075 * Math.sin(t * 0.85);
      headGroup.rotation.y = curX * 0.14;
      headGroup.rotation.x = curY * 0.08;

      /* 帽尖星：跟着帽尖的节奏轻轻摆（帽身是刚性曲面，弯不动 —— 让星自己晃，
         一样读得出「软」，又不会在帽子上撕出一道缝）。 */
      tipStar.rotation.z = starBaseRot + 0.13 * Math.sin(t * 1.35) + 0.05 * Math.sin(t * 2.4);
      tipStar.position.y = starBaseY + 0.014 * Math.sin(t * 2.1);

      /* 眨眼：整组一起压扁（三层一起压才像闭眼，分开压会露出脸） */
      let k = 1;
      if (blinkStart < 0 && t > blinkAt) blinkStart = t;
      if (blinkStart >= 0) {
        const p = (t - blinkStart) / 0.15;
        if (p >= 1) { blinkStart = -1; blinkAt = t + 1.5 + Math.random() * 2.9; }
        else k = 1 - 0.92 * Math.sin(p * Math.PI);
      }
      eyeL.scale.y = k; eyeR.scale.y = k;

      /* 瞳孔追指针（幅度比熊小：脸是球面，动多了像眼球在跳）。
         瞳孔组里还挂着那颗白星，一起动才是「高光」，分开动就成了贴在眼球上的纸片。 */
      const px = curX * 0.026, py = -curY * 0.024;
      for (const e of [eyeL, eyeR]) {
        const p = e.userData.pupil;
        if (p) { p.position.x = px; p.position.y = py; }
      }

      /* 举手：每 6.8s 比一次 V 再放下。两端用 sin 包络收力，
         否则手会「啪」地弹起来 —— 这也是熊挥手用过的同一招。 */
      const cyc = t % 6.8;
      let wave = 0;
      if (cyc < 1.7) wave = Math.sin(cyc * Math.PI * 3.6) * Math.sin((cyc / 1.7) * Math.PI);
      armR.rotation.z = -0.05 - wave * 0.22;
      armL.rotation.z = 0.04 * Math.sin(t * 1.9);

      /* 篮子：随手臂轻摆。幅度 0.05 rad，大了会像在甩袋子 */
      basket.rotation.z = 0.05 * Math.sin(t * 1.7 + 0.8);

      /* 爱心：上下浮 + 轻微缩放（心跳 3.1 rad/s 太快会烦，用 2.2） */
      heart.position.y = heartBaseY + 0.06 * Math.sin(t * 2.2);
      const pulse = 1 + 0.06 * Math.sin(t * 2.2 + 1.2);
      heart.scale.set(1.28 * pulse, 1.28 * pulse, 1.28);
      heart.rotation.z = 0.12 * Math.sin(t * 1.1);

      /* 星屑：错相位闪 */
      sparks.forEach((sp, i) => {
        const s = 1 + 0.22 * Math.sin(t * 2.6 + i * 2.1);
        sp.scale.setScalar(s);
      });
    },
  };
}


/* ------------------------------------------------------------
 * 对外契约。core/ai-mascots.js 读这个对象注册，core/ai-mascot3d.js
 * 读它建 3D 视图与 2D 兜底图 —— 「动四处」被这里消灭成动一处。
 * ------------------------------------------------------------ */
export const appearance = {
  id: 'starbaby', label: '星星娃', kind: 'mascot',
  description: '穿星星连帽衣的小娃娃，会歪头、举手、抛爱心',
  full: hoodFull,
  face: hoodFace,
  /* T 是 Three.js 命名空间，由渲染器注入（本文件不 import three，
     否则首屏就会把 Three.js 拖下来）。 */
  build: buildHoodView,
};
