/* ============================================================
 * 吉祥物 · 煤炭精灵（id: soot）
 * ------------------------------------------------------------
 * 一只形象的**全部真相**都在这一个文件里：2D SVG 几何、2D 画法、
 * 3D 建模。改这只只开这一个文件。
 *
 * 🚨 2D 与 3D **同源**：3D 的调色板与比例常量必须与 2D 的逐项对齐 ——
 *    2D 是 WebGL 不可用 / 加载失败 / 建模抛异常时的回退形态。两套一旦
 *    漂移，用户就会看到「WebGL 挂了之后换了只颜色不同的煤炭精灵」。
 *    老代码里 3D 从 ai-mascots.js import 这些常量，现在它们同文件，
 *    天然同源，改一处两边同时生效。
 *
 * 对外只导出 appearance。其余全部是文件内私有，不 export ——
 * 免得下一个加形象的人误以为这些是可以跨形象复用的公共函数。
 * ============================================================ */
import { f3, pt2 } from './kit2d.js';
import { makeToonKit, meshKit, lightScene, frameCamera } from './kit3d.js';

const SOOT_GEO = {
  R: 1.00,
  squash: 0.965,          // 略扁（实物的毛被压扁了一点）
  furAmp: 0.048,          // 绒毛边缘的起伏幅度（相对 R）
  furFreq: [17, 23, 9],   // 三个正弦叠加：17 = 主毛簇 / 23 = 细毛 / 9 = 整体不规则
};

/** 轮廓半径（θ 从 +x 起、逆时针）。
 *  2D 按它画锯齿轮廓，3D 按它做顶点位移 —— **必须是同一个函数**，
 *  否则两套图的绒毛疏密不同，并排摆在设置页里像两个形象。 */
function sootFurR(th) {
  const [a, b, c] = SOOT_GEO.furFreq;
  return 1 + SOOT_GEO.furAmp * (
    Math.sin(a * th + 0.6) * 0.62
    + Math.sin(b * th + 2.1) * 0.30
    + Math.sin(c * th - 1.2) * 0.32);
}

const SOOT_EYES = {
  dx: 0.300, dy: 0.015,   // 眼白中心（左右各一）
  rx: 0.302, ry: 0.335,   // 眼白半轴 —— 两只并起来刚好占满脸
  pupilR: 0.150,          // 瞳孔半径（≈ 眼白的 50%）
  pupilIn: 0.030,         // 瞳孔往**内**偏一点（实物有点对眼，很关键）
  pupilDown: 0.025,       // 再往下偏一点（像在偷看自己脚下）
  hi: 0.050,              // 瞳孔上的高光小圆
};

const SOOT_HAT = {
  brimY: 0.72, brimRx: 1.02, brimRy: 0.235,
  /* 锥底半径 = 球在 brimY 处的截面半径（≈0.694）+ 一点点余量 ⇒
     球的顶盖正好藏在帽子里，不露黑边。 */
  coneBaseY: 0.72, coneBaseR: 0.70, coneH: 0.80, tipDx: -0.02,
  weave: [0.28, 0.55, 0.80],   // 编织纹：沿锥高的相对位置
};

/* 四肢：肩/胯 → 肘/膝 → 手/脚，各带三个指头（相对端点的方向）。
 * 实物的四肢是**细长且明显外撇**的：贴着身体的短肢会读成「一只毛球长腿」，
 * 外撇到 1.5R 才像挂件那四根藕节一样的腿。 */
const SOOT_ARM = {
  shoulder: [0.78, 0.16], elbow: [1.20, -0.06], hand: [1.42, -0.62],
  w: 0.100,
  fingers: [[0.16, -0.22], [0.25, -0.03], [0.20, 0.15]],
};
const SOOT_LEG = {
  hip: [0.26, -0.82], knee: [0.52, -1.28], foot: [0.48, -1.88],
  w: 0.090,
  toes: [[0.22, -0.04], [0.16, 0.12], [-0.02, 0.20]],
};

const SOOT = {
  fur: '#1E1E22', furHi: '#33333A',
  limb: '#3C3C44',            // 四肢比身体浅一档（实物就是深灰，不是纯黑）
  hat: '#E2C168', hatDeep: '#C6A24A', hatLine: '#B08F3E',
  white: '#FFFFFF', ink: '#15151A',
};

/** 身体轮廓：沿 sootFurR 采样一圈。 */
function sootBodyPath(R) {
  const N = 120;
  const pts = [];
  for (let i = 0; i < N; i++) {
    const th = (i / N) * Math.PI * 2;
    const r = sootFurR(th) * R;
    pts.push([Math.cos(th) * r, Math.sin(th) * r * SOOT_GEO.squash]);
  }
  let d = 'M' + pt2(pts[0][0], pts[0][1]);
  for (let i = 1; i < N; i++) d += 'L' + pt2(pts[i][0], pts[i][1]);
  return d + 'Z';
}

/** 两只大白眼（眼白 + 瞳孔 + 高光）。 */
function sootEyeParts(R) {
  const E = SOOT_EYES;
  let out = '';
  for (const s of [-1, 1]) {
    const cx = s * E.dx * R, cy = E.dy * R;
    out += '<ellipse cx="' + f3(cx) + '" cy="' + f3(cy) + '" rx="' + f3(E.rx * R)
      + '" ry="' + f3(E.ry * R) + '" fill="' + SOOT.white + '"/>';
    const px = cx - s * E.pupilIn * R, py = cy - E.pupilDown * R;
    out += '<circle cx="' + f3(px) + '" cy="' + f3(py) + '" r="' + f3(E.pupilR * R)
      + '" fill="' + SOOT.ink + '"/>';
    out += '<circle cx="' + f3(px - E.hi * R * 0.55) + '" cy="' + f3(py + E.hi * R * 0.85)
      + '" r="' + f3(E.hi * R) + '" fill="' + SOOT.white + '" opacity="0.92"/>';
  }
  return out;
}

/** 一顶编织草帽：帽檐 + 锥筒 + 三道编织纹 + 帽尖那圈收口。 */
function sootHatSvg(R) {
  const H = SOOT_HAT;
  const tipY = (H.coneBaseY + H.coneH) * R;
  const baseY = H.coneBaseY * R;
  const bx = H.coneBaseR * R;
  let out = '';
  /* ① 帽檐：先一道深色（帽子下面的阴影 / 檐的背面），再压一层亮面。
     只画亮面的话，浅色帽檐会像一片黄油飘在黑毛上面。 */
  out += '<ellipse cx="0" cy="' + f3(H.brimY * R) + '" rx="' + f3(H.brimRx * R)
    + '" ry="' + f3(H.brimRy * R) + '" fill="' + SOOT.hatDeep + '"/>';
  /* ② 锥筒：两条边略微内凹（草帽是编出来的，不是几何圆锥） */
  out += '<path d="M' + pt2(-bx, baseY)
    + 'Q' + pt2(-bx * 0.56, baseY + H.coneH * R * 0.52) + ' ' + pt2(H.tipDx * R, tipY)
    + 'Q' + pt2(bx * 0.56, baseY + H.coneH * R * 0.52) + ' ' + pt2(bx, baseY)
    + 'Z" fill="' + SOOT.hat + '"/>';
  /* ③ 编织纹：三道横跨锥面的弧线（越往上越短、越平） */
  for (const k of H.weave) {
    const y = baseY + (tipY - baseY) * k;
    const half = bx * (1 - k) * 0.92;
    out += '<path d="M' + pt2(-half, y)
      + 'Q' + pt2(0, y + 0.055 * R) + ' ' + pt2(half, y)
      + '" stroke="' + SOOT.hatLine + '" stroke-width="' + f3(0.032 * R)
      + '" fill="none" opacity="0.55"/>';
  }
  /* ④ 檐口：一圈略深的边，把帽檐从「椭圆色块」变成「有厚度的盘」 */
  out += '<ellipse cx="0" cy="' + f3(H.brimY * R) + '" rx="' + f3(H.brimRx * R)
    + '" ry="' + f3(H.brimRy * R) + '" fill="none" stroke="' + SOOT.hatLine
    + '" stroke-width="' + f3(0.030 * R) + '" opacity="0.75"/>';
  return out;
}

/** 一条四肢：肩 → 肘 → 端，中点平滑（后半段换成 Q，避免关节处出折角）。 */
function sootLimbPath(pts, R, dir) {
  const P = pts.map(([x, y]) => [x * R * dir, y * R]);
  let d = 'M' + pt2(P[0][0], P[0][1]);
  for (let i = 1; i < P.length - 1; i++) {
    const mx = (P[i][0] + P[i + 1][0]) / 2, my = (P[i][1] + P[i + 1][1]) / 2;
    d += 'Q' + pt2(P[i][0], P[i][1]) + ' ' + pt2(mx, my);
  }
  const last = P[P.length - 1];
  return d + 'L' + pt2(last[0], last[1]);
}

/** 一条四肢 + 末端三个指头。dir = -1 左 / +1 右。 */
function sootLimb(A, dir, R, cls) {
  const end = A.hand || A.foot;
  let out = '<g class="' + cls + '">'
    + '<path d="' + sootLimbPath([A.shoulder || A.hip, A.elbow || A.knee, end], R, dir) + '"'
    + ' stroke="' + SOOT.limb + '" stroke-width="' + f3(A.w * R)
    + '" stroke-linecap="round" stroke-linejoin="round" fill="none"/>';
  const tips = A.fingers || A.toes;
  for (const [dx, dy] of tips) {
    out += '<path d="M' + pt2(dir * end[0] * R, end[1] * R)
      + 'L' + pt2(dir * (end[0] + dx) * R, (end[1] + dy) * R) + '"'
      + ' stroke="' + SOOT.limb + '" stroke-width="' + f3(A.w * R * 0.86)
      + '" stroke-linecap="round" fill="none"/>';
  }
  return out + '</g>';
}

/** 整只煤炭精灵：四根细肢 + 黑毛球 + 大白眼 + 草帽。
 *  画的顺序 = 「腿/手 → 身体 → 眼睛 → 帽子」：四肢画在身体**之前**，
 *  关节才被毛球吃掉（画在之后就是四根插在球上的棍子）。 */
function sootFull(size) {
  /* 单位空间 = 身体半径；内容纵向 -1.93（脚底）~ +1.52（帽尖），横向 ±1.72。
     挂环撤掉后纵向矮了一截，S 从 11.7 提到 12.4、CU 重算回画面正中。
     scale(S, -S) 负责 y 翻转 ⇒ 下面所有数字都是「y 向上」的数学坐标。 */
  const S = 12.4, CU = [0, -0.14];
  const tf = 'translate(24 24) scale(' + S + ' ' + (-S) + ') translate('
    + f3(-CU[0]) + ' ' + f3(-CU[1]) + ')';
  return '<svg class="soot-mascot soot-mascot--full" viewBox="0 0 48 48"'
    + ' width="' + size + '" height="' + size + '" aria-hidden="true">'
    + '<g transform="' + tf + '">'
    /* 🚨 动画挂在**内层** g 上：外层带 transform 属性，CSS 的 transform 会覆盖
       表现属性 —— 挂外层会把这层 translate+scale 整个吃掉，整只缩成 1:1。 */
    + '<g class="soot-sway">'
    + '<g class="soot-limbs">'
    + sootLimb(SOOT_LEG, -1, 1, 'soot-leg soot-leg-l')
    + sootLimb(SOOT_LEG, 1, 1, 'soot-leg soot-leg-r')
    + sootLimb(SOOT_ARM, -1, 1, 'soot-arm soot-arm-l')
    + sootLimb(SOOT_ARM, 1, 1, 'soot-arm soot-arm-r')
    + '</g>'
    + '<g class="soot-body">'
    + '<path d="' + sootBodyPath(1) + '" fill="' + SOOT.fur + '"/>'
    /* 顶部一点点高光：让「毛球」有体积，不然纯黑一片 */
    + '<ellipse cx="-0.36" cy="0.58" rx="0.40" ry="0.22" fill="' + SOOT.furHi
    + '" opacity="0.75"/>'
    + sootEyeParts(1)
    + '</g>'
    + '<g class="soot-hat">' + sootHatSvg(1) + '</g>'
    + '</g></g></svg>';
}

/** 紧凑形态（26px 消息头像）：只留「黑球 + 大白眼 + 草帽」。
 *  🚨 26px 下四肢只剩几道灰线（糊成一团），必须整组丢掉；
 *    能认出来的三样是：一团黑毛、两只白眼、一顶黄草帽。 */
function sootFace(size) {
  /* 挂环撤掉后内容只剩「帽尖 1.52 ~ 球底 -1.05」，S 15→16.2、CU 重算回正中。 */
  const S = 16.2, CU = [0, 0.24];
  const tf = 'translate(24 24) scale(' + S + ' ' + (-S) + ') translate('
    + f3(-CU[0]) + ' ' + f3(-CU[1]) + ')';
  return '<svg class="soot-mascot soot-mascot--face" viewBox="0 0 48 48"'
    + ' width="' + size + '" height="' + size + '" aria-hidden="true">'
    + '<g transform="' + tf + '">'
    + '<g class="soot-sway">'
    + '<g class="soot-body">'
    + '<path d="' + sootBodyPath(1) + '" fill="' + SOOT.fur + '"/>'
    + '<ellipse cx="-0.34" cy="0.62" rx="0.42" ry="0.24" fill="' + SOOT.furHi
    + '" opacity="0.55"/>'
    + sootEyeParts(1)
    + '</g>'
    + '<g class="soot-hat">' + sootHatSvg(1) + '</g>'
    + '</g></g></svg>';
}
/* ============================================================
 * 模型 ⑥：煤炭精灵（黑毛球 + 草帽）
 * ============================================================ */
/* 配色与上面 2D 的 SOOT 表逐色对齐（2D 是回退形态，漂了就成了两只）。
   🚨 毛球**不能用纯黑 0x000000**：纯黑在 toon 阶梯下收不到任何明暗，
   64px 上就是一个没有体积的洞。0x1E1E22 才留得住一道边缘光。 */
const SPC = {
  fur: 0x1E1E22,
  furHi: 0x33333A,
  limb: 0x3C3C44,      // 四肢浅一档（实物就是深灰，不是黑）
  hat: 0xE2C168,
  hatDeep: 0xC6A24A,
  hatLine: 0xB08F3E,
  white: 0xFFFFFF,
  ink: 0x15151A,
};

/** 身体：一段被 sootFurR 扰动过的球。
 *  🚨 扰动必须**逐顶点沿半径方向**乘，不能整体 scale —— 否则毛边只是均匀变胖，
 *  看上去还是个光滑球。 */
function sootBodyGeometry(T) {
  const g = new T.SphereGeometry(SOOT_GEO.R, 128, 96);
  const pos = g.attributes.position;
  const v = new T.Vector3();
  for (let i = 0; i < pos.count; i++) {
    v.fromBufferAttribute(pos, i);
    const az = Math.atan2(v.z, v.x);
    const el = Math.asin(Math.max(-1, Math.min(1, v.y / SOOT_GEO.R)));
    /* 经向用 2D 同一个 sootFurR（正视投影的疏密才对得上）；
       纬向再叠一层低频，免得绕一圈的绒毛变成「一圈等高线」。 */
    const r = (1 + (sootFurR(az) - 1) * 0.55) * (1 + 0.022 * Math.sin(11 * el + 1.1));
    pos.setXYZ(i, v.x * r, v.y * r * SOOT_GEO.squash, v.z * r);
  }
  g.computeVertexNormals();
  return g;
}

/** 草帽：帽檐（一只扁回转盘）+ 锥筒（母线略外凸）+ 三道编织环。 */
function sootHatGroup(T) {
  const toonMat = makeToonKit(T).toon;
  const H = SOOT_HAT;
  const g = new T.Group();

  /* 帽檐：回转盘。profile 从中心 → 外沿 → 翻上来一点 → 收回到锥底，
     绕一周就是「有厚度、边缘微微上翘」的檐。 */
  const brimPts = [
    new T.Vector2(0.02, 0),
    new T.Vector2(H.brimRx * 0.55, 0.004),
    new T.Vector2(H.brimRx, 0.014),
    new T.Vector2(H.brimRx, 0.046),
    new T.Vector2(H.brimRx * 0.55, 0.038),
    new T.Vector2(H.coneBaseR * 1.01, 0.048),
  ];
  g.add(new T.Mesh(new T.LatheGeometry(brimPts, 48), toonMat(SPC.hatDeep)));

  /* 锥筒：母线 r(t) = coneBaseR·(1-t)^0.82 —— 指数 <1 让根部鼓、尖部收，
     比直线母线的「生日帽」更像编出来的斗笠。 */
  const conePts = [];
  const N = 12;
  for (let i = 0; i <= N; i++) {
    const t = i / N;
    conePts.push(new T.Vector2(Math.max(H.coneBaseR * Math.pow(1 - t, 0.82), 0.012),
      0.05 + H.coneH * t));
  }
  g.add(new T.Mesh(new T.LatheGeometry(conePts, 48), toonMat(SPC.hat)));

  /* 编织纹：三道细环，半径跟着锥面走（写在锥面上，不是浮在空中） */
  for (const k of H.weave) {
    const rr = H.coneBaseR * Math.pow(1 - k, 0.82);
    const yy = 0.05 + H.coneH * k;
    const ring = new T.Mesh(new T.TorusGeometry(rr + 0.004, 0.011, 6, 40), toonMat(SPC.hatLine));
    ring.rotation.x = Math.PI / 2;
    ring.position.y = yy;
    g.add(ring);
  }

  g.position.y = H.brimY;
  return g;
}

/** 一条四肢：沿三点曲线扫一根管（半径恒定，与 2D 的 stroke-width 同一个量级）。 */
function sootLimbMesh(T, mat, pts, w, fingers) {
  const g = new T.Group();
  const curve = new T.CatmullRomCurve3(pts.map(([x, y, z]) =>
    new T.Vector3(x, y, z || 0)));
  g.add(new T.Mesh(new T.TubeGeometry(curve, 14, w / 2, 7, false), mat));
  const end = pts[pts.length - 1];
  for (const [dx, dy] of fingers) {
    const tip = new T.Vector3(end[0] + dx, end[1] + dy, (end[2] || 0) + 0.01);
    const fc = new T.QuadraticBezierCurve3(
      new T.Vector3(end[0], end[1], end[2] || 0),
      new T.Vector3(end[0] + dx * 0.55, end[1] + dy * 0.35, (end[2] || 0) + 0.02),
      tip);
    g.add(new T.Mesh(new T.TubeGeometry(fc, 6, w * 0.36, 6, false), mat));
  }
  return g;
}

function buildSootView(T) {
  const { toon } = makeToonKit(T);
  const { ball, ellip } = meshKit(T);
  /* 🚨 眼睛用**不受光**的材质：场景的半球光是暖白（0xFFF6E9），toon 白球会被染成
     米黄，一眼就不是参考图里的「纯白绒布 + 纯黑瞳孔」。眼睛本来也不该吃明暗。 */
  const flat = (c) => new T.MeshBasicMaterial({ color: c });
  const E = SOOT_EYES, H = SOOT_HAT, A = SOOT_ARM, L = SOOT_LEG;

  const group = new T.Group();
  /* 两层：sway 的原点搬到**帽尖**，内层再搬回来 —— 这样 sway.rotation
     转的是「戴帽子的整只」，而不是绕球心自转（后者像陀螺）。
     （2026-10-25 撤掉帽尖挂环后，枢轴从环心（1.80）挪到帽尖 1.52。）
     🚨 2D 的 .soot-sway 枢轴（style.css transform-origin）也是帽尖，两套动画才是同一个摆法。 */
  const tipY = H.coneBaseY + H.coneH;
  const sway = new T.Group();
  sway.position.y = tipY;
  group.add(sway);
  const inner = new T.Group();
  inner.position.y = -tipY;
  sway.add(inner);

  const bodyGroup = new T.Group();
  inner.add(bodyGroup);

  /* ---------------- 毛球 ---------------- */
  bodyGroup.add(new T.Mesh(sootBodyGeometry(T), toon(SPC.fur)));
  /* 左上那一点体积光：黑球没有它，在深色主题里就是一团不动声色的黑 */
  const sheen = ellip(0.40, toon(SPC.furHi), -0.34, 0.50, 0.62, 1.0, 0.55, 0.45);
  sheen.material.transparent = true;
  sheen.material.opacity = 0.9;
  bodyGroup.add(sheen);

  /* ---------------- 两只大白眼 ---------------- */
  const eyeGroups = [-1, 1].map((s) => {
    const g = new T.Group();
    const cx = s * E.dx, cy = E.dy;
    /* 🚨 三层的 z 是本模型最容易写错的地方（踩过两次）：
       眼白球心 0.86 + 半径 0.30 ⇒ 前表面 1.16，而毛球表面在 0.95 附近，
       所以露出来的是**帽形**的一块，剪影半径 0.29（≈2D 的 0.30，对得上）。
       瞳孔球心必须压到 1.14（≈眼白前表面）：这样露的是**半个球**，
       剪影半径才是全额 0.15；压到 0.96 时只剩一个针尖大的黑点（第二版实物）。
       高光再往前 0.12，才浮在瞳孔表面而不是埋进去。 */
    const zc = 0.86, whiteFront = zc + 0.30;
    g.add(ellip(1, flat(SPC.white), cx, cy, zc, E.rx, E.ry, 0.30));
    const pupil = ellip(1, flat(SPC.ink), cx - s * E.pupilIn, cy - E.pupilDown,
      whiteFront - 0.02, E.pupilR, E.pupilR, E.pupilR);
    g.add(pupil);
    /* 高光：贴在同一颗瞳孔的左上，跟着瞳孔一起动才像「反光」 */
    const hi = ball(E.hi, flat(SPC.white), cx - s * E.pupilIn - 0.045,
      cy - E.pupilDown + 0.052, whiteFront + 0.10);
    g.add(hi);
    g.userData.pupil = pupil;
    g.userData.hi = hi;
    bodyGroup.add(g);
    return g;
  });

  /* ---------------- 草帽（不吃呼吸缩放）---------------- */
  const hatGroup = sootHatGroup(T);
  inner.add(hatGroup);

  /* ---------------- 四根细肢 ---------------- */
  /* 🚨 枢轴放在肩 / 胯，动画转的是「这根肢体」，不是整只球。 */
  const arms = [-1, 1].map((s) => {
    const g = new T.Group();
    g.position.set(s * A.shoulder[0], A.shoulder[1], 0.06);
    const seg = sootLimbMesh(T, toon(SPC.limb), [
      [0, 0, 0],
      [(A.elbow[0] - A.shoulder[0]) * s * 0.9, A.elbow[1] - A.shoulder[1], 0.02],
      [(A.hand[0] - A.shoulder[0]) * s, A.hand[1] - A.shoulder[1], 0.04],
    ], A.w, A.fingers.map(([dx, dy]) => [dx * s, dy]));
    g.add(seg);
    inner.add(g);
    return g;
  });
  const legs = [-1, 1].map((s) => {
    const g = new T.Group();
    /* 胯点埋进球里（球在该处半径 > 起点半径），露出来的才是「从毛里伸出来的腿」 */
    g.position.set(s * L.hip[0], L.hip[1], 0.02);
    const seg = sootLimbMesh(T, toon(SPC.limb), [
      [0, 0, 0],
      [(L.knee[0] - L.hip[0]) * s, L.knee[1] - L.hip[1], 0.01],
      [(L.foot[0] - L.hip[0]) * s, L.foot[1] - L.hip[1], 0.02],
    ], L.w, L.toes.map(([dx, dy]) => [dx * s, dy]));
    g.add(seg);
    inner.add(g);
    return g;
  });

  const scene = new T.Scene();
  scene.add(group);
  lightScene(T, scene);
  const { camera } = frameCamera(T, group);
  /* 🚨 不给落地阴影：它是**挂在环上的挂件**，脚下出现一圈影子会变成「站在地上」，
     和魔女「她在飞所以不给影子」是同一条判据。 */

  let blinkAt = 1.4, blinkStart = -1;
  const ARM_RZ = [arms[0].rotation.z, arms[1].rotation.z];
  const LEG_RZ = [legs[0].rotation.z, legs[1].rotation.z];

  return {
    scene, camera, group,
    update(t, dt, curX, curY) {
      /* 摆动：主频 1.15 + 一点更快的抖动，才像被风吹的挂件而不是钟摆 */
      sway.rotation.z = 0.055 * Math.sin(t * 1.15) + 0.016 * Math.sin(t * 2.45 + 0.7);
      sway.rotation.x = 0.020 * Math.sin(t * 0.95 + 0.4);

      /* 呼吸：横向鼓、纵向压（毛球是软的，起伏方向和气球的「一起胀」相反） */
      const breath = Math.sin(t * 1.7);
      bodyGroup.scale.set(1 + 0.020 * breath, 1 - 0.024 * breath, 1 + 0.020 * breath);

      /* 草帽：比身体慢半拍，幅度小（戴上去的东西只会轻轻晃） */
      hatGroup.rotation.z = -0.030 * Math.sin(t * 1.15 - 0.55);
      hatGroup.rotation.x = -0.014 * Math.sin(t * 0.95 - 0.2);

      /* 四肢：两组反相，看起来像在空气里划 */
      arms[0].rotation.z = ARM_RZ[0] + 0.10 * Math.sin(t * 1.30);
      arms[1].rotation.z = ARM_RZ[1] - 0.10 * Math.sin(t * 1.30 + 0.9);
      legs[0].rotation.z = LEG_RZ[0] + 0.07 * Math.sin(t * 1.55 + 1.6);
      legs[1].rotation.z = LEG_RZ[1] - 0.07 * Math.sin(t * 1.55 + 2.4);

      /* 瞳孔追指针（幅度最小的一只：眼睛占了半张脸，动多了像在扫视） */
      const px = curX * 0.026, py = -curY * 0.022;
      /* 瞳孔的横向基准是**各自眼心 − 向内偏一点**（±dx ∓ pupilIn），
         不能拿 0 当基准 —— 那样两只瞳孔会在中间挤成一只 */
      [-1, 1].forEach((s, i) => {
        const e = eyeGroups[i];
        const baseX = s * E.dx - s * E.pupilIn;
        const p = e.userData.pupil, h = e.userData.hi;
        if (p) { p.position.x = baseX + px; p.position.y = E.dy - E.pupilDown + py; }
        if (h) {
          h.position.x = baseX + px - 0.045;
          h.position.y = E.dy - E.pupilDown + py + 0.052;
        }
      });

      /* 眨眼：整组压扁（眼白 + 瞳孔 + 高光一起压才像闭眼） */
      let k = 1;
      if (blinkStart < 0 && t > blinkAt) blinkStart = t;
      if (blinkStart >= 0) {
        const p2 = (t - blinkStart) / 0.16;
        if (p2 >= 1) { blinkStart = -1; blinkAt = t + 1.8 + Math.random() * 3.4; }
        else k = 1 - 0.90 * Math.sin(p2 * Math.PI);
      }
      for (const e of eyeGroups) e.scale.y = k;
    },
  };
}

/* ---------------- 落地阴影：一个径向渐变贴片 ---------------- */
/* 没有影子的吉祥物是「漂」在空中的，加了才站得住。用平面贴片而不是真阴影贴图
   （shadowMap 对 64px 画布是不必要的开销）。 */
function makeShadowPatch(T, y, radius, rgb) {
  const cv = document.createElement('canvas');
  cv.width = cv.height = 128;
  const g = cv.getContext('2d');
  const grd = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  grd.addColorStop(0, 'rgba(' + rgb + ',0.34)');
  grd.addColorStop(0.55, 'rgba(' + rgb + ',0.13)');
  grd.addColorStop(1, 'rgba(' + rgb + ',0)');
  g.fillStyle = grd; g.fillRect(0, 0, 128, 128);
  const tex = new T.CanvasTexture(cv);
  if (T.SRGBColorSpace) tex.colorSpace = T.SRGBColorSpace;
  const mat = new T.MeshBasicMaterial({
    map: tex, transparent: true, depthWrite: false, opacity: 1,
  });
  const patch = new T.Mesh(new T.PlaneGeometry(radius * 2.4, radius * 1.5), mat);
  patch.rotation.x = -Math.PI / 2;
  patch.position.set(0, y, 0.1);
  patch.renderOrder = -1;
  return patch;
}


/* ------------------------------------------------------------
 * 对外契约。core/ai-mascots.js 读这个对象注册，core/ai-mascot3d.js
 * 读它建 3D 视图与 2D 兜底图 —— 「动四处」被这里消灭成动一处。
 * ------------------------------------------------------------ */
export const appearance = {
  id: 'soot', label: '煤炭精灵', kind: 'mascot',
  description: '一顶草帽的黑毛球，会轻轻晃',
  full: sootFull,
  face: sootFace,
  /* T 是 Three.js 命名空间，由渲染器注入（本文件不 import three，
     否则首屏就会把 Three.js 拖下来）。 */
  build: buildSootView,
};
