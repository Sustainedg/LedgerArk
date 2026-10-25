/* ============================================================
 * 吉祥物 · 小星星（id: starkid）
 * ------------------------------------------------------------
 * 一只形象的**全部真相**都在这一个文件里：2D SVG 几何、2D 画法、
 * 3D 建模。改这只只开这一个文件。
 *
 * 🚨 2D 与 3D **同源**：3D 的调色板与比例常量必须与 2D 的逐项对齐 ——
 *    2D 是 WebGL 不可用 / 加载失败 / 建模抛异常时的回退形态。两套一旦
 *    漂移，用户就会看到「WebGL 挂了之后换了只颜色不同的小星星」。
 *    老代码里 3D 从 ai-mascots.js import 这些常量，现在它们同文件，
 *    天然同源，改一处两边同时生效。
 *
 * 对外只导出 appearance。其余全部是文件内私有，不 export ——
 * 免得下一个加形象的人误以为这些是可以跨形象复用的公共函数。
 * ============================================================ */
import { starOutline } from './kitgeo.js';
import { starPathD } from './kit2d.js';
import { makeToonKit, meshKit, lightScene, frameCamera } from './kit3d.js';

const STAR_GEO = { R: 1, r: 0.47, tipRound: 0.10, notchRound: 0.12 };

/* 星脸的全部坐标（相对星尖半径 R）。2D 与 3D **都读这一份** —— 星的脸是挤出的
   平脸，两套图的五官错一点，切到 WebGL 就会「换了一张脸」。
   🚨 这些数是被星身宽度**卡死**的：五角星从 y=0 往下迅速收窄（r=0.47 时
   y=0 处半宽 0.61R、y=-0.10 处只剩 0.50R），所以眼睛必须往上放（eyeY=0.095）。
   旧版的腮红看着没问题，其实是**溢出星身**的（0.60R 中心 + 0.135R 半径 > 边界
   0.66R），全靠粉黄两色都浅才没被发现；星形收紧后那圈位置彻底没了 ⇒ 直接不要
   腮红。干净的五角星 + 一对大眼更贴「就是星星的样子」。 */
const STAR_FACE = {
  eyeX: 0.330, eyeY: 0.095, eyeRx: 0.240, eyeRy: 0.255,
  pupilRx: 0.158, pupilRy: 0.175, pupilDy: -0.020,
  hiR1: 0.074, hiX1: -0.062, hiY1: 0.052,
  hiR2: 0.037, hiX2: 0.070, hiY2: -0.088,
  mouthHalf: 0.135, mouthY: -0.215,
};

const STAR = {
  body: '#FFD97A',   // 星身：奶油黄（暖奶油调，不是柠檬黄）
  cream: '#FFF6DE',  // 星屑 / 高光
  ink: '#4A3626',    // 眼 / 嘴
  white: '#FFFFFF',
};

/** 小星星的五官（2D）。px / py 把「以 R 为单位」的相对坐标换成绝对坐标 ——
 *  整只版和头像版共用这一份，保证两张脸是同一张。所有位置读 STAR_FACE。 */
function starFaceParts(px, py, R) {
  const F = STAR_FACE;
  const e = [];
  /* 眼：眼白 → 瞳孔 → 一大一小双高光（与熊同一套判据：没有眼白就是两颗黑洞）。
     瞳孔 / 高光的纵向都写成「眼心 + 偏移」，改 eyeY 时整只眼睛一起走，
     不会出现「眼白上移了、高光还留在原地」这种只有放大才看得见的错位。 */
  for (const s of [-1, 1]) {
    const cx = F.eyeX * s;
    e.push('<ellipse cx="' + px(cx) + '" cy="' + py(F.eyeY) + '" rx="' + (F.eyeRx * R).toFixed(2)
      + '" ry="' + (F.eyeRy * R).toFixed(2) + '" fill="' + STAR.white + '"/>');
    e.push('<ellipse cx="' + px(cx) + '" cy="' + py(F.eyeY + F.pupilDy) + '" rx="' + (F.pupilRx * R).toFixed(2)
      + '" ry="' + (F.pupilRy * R).toFixed(2) + '" fill="' + STAR.ink + '"/>');
    e.push('<circle cx="' + px(cx + F.hiX1) + '" cy="' + py(F.eyeY + F.hiY1) + '" r="'
      + (F.hiR1 * R).toFixed(2) + '" fill="' + STAR.white + '"/>');
    e.push('<circle cx="' + px(cx + F.hiX2) + '" cy="' + py(F.eyeY + F.hiY2) + '" r="'
      + (F.hiR2 * R).toFixed(2) + '" fill="' + STAR.white + '"/>');
  }
  /* 嘴：ω 形（中间一点朝上、两边下弯）。小星星没有口鼻，嘴直接画在脸上。
     mouthHalf = ω 的**半宽**，两段二次贝塞尔各占一半（控制点在 ±mouthHalf/2）。
     🚨 up 是**控制点**的抬升量不是弧高：二次贝塞尔只走到控制点的一半，
     所以 up=0.10 画出来的弧高只有 0.05。想让嘴「高一点」改 up，想让嘴
     「整体往下挪」改 mouthY，两者别混。3D 用同一个 mouthHalf 推导半环半径。 */
  const mw = 'stroke="' + STAR.ink + '" stroke-width="' + (0.042 * R).toFixed(2)
    + '" fill="none" stroke-linecap="round"';
  const up = 0.10;   /* 控制点抬升量（实际弧高约一半） */
  e.push('<path d="M' + px(-F.mouthHalf) + ' ' + py(F.mouthY)
    + 'Q' + px(-F.mouthHalf * 0.5) + ' ' + py(F.mouthY + up) + ' ' + px(0) + ' ' + py(F.mouthY)
    + '" ' + mw + '/>');
  e.push('<path d="M' + px(0) + ' ' + py(F.mouthY)
    + 'Q' + px(F.mouthHalf * 0.5) + ' ' + py(F.mouthY + up) + ' ' + px(F.mouthHalf) + ' ' + py(F.mouthY)
    + '" ' + mw + '/>');
  return e.join('');
}

function starFull(size) {
  /* 整只小星星：五角星就是全部，没有头身之分，也没有手脚。
     R 从 14 提到 19.5，两个原因：① 旧版的 14 是为了给「手脚球外撑到 1.49R」
     留边距，球一撤边距就空出来了；② 五角星外接框 = 1.902R × 1.809R，R=14 时
     只占 48 画布的 55%，而 3D 版由 frameCamera 自动取景、能铺到 ~84%。
     19.5 让 2D 占到 80%，和其它五个吉祥物的留白率齐平，WebGL 回退时不会
     「忽然小一圈」。CY 25.86 是按上下留白相等解出来的，别凭手感调。 */
  const R = 19.5, CX = 24, CY = 25.86;
  const px = (k) => (CX + k * R).toFixed(2);
  const py = (k) => (CY - k * R).toFixed(2);
  const G = STAR_GEO;
  /* 星屑按 STAR_GEO 的同一组比例缩出来（n=5）：整个形象里**任何一颗星都是五角**，
     旧版这两颗是四角「闪光符」，用户看到的就是「4 个角」。 */
  const sparkle = (x, y, r) => starPathD(x, y, r,
    G.r * r, G.tipRound * r, G.notchRound * r, 5);
  /* .star-body 整体轻晃；两颗小星 .star-spark 各自闪 —— 动画在 style.css */
  const g = '<path d="' + starPathD(CX, CY, G.R * R, G.r * R, G.tipRound * R, G.notchRound * R)
    + '" fill="' + STAR.body + '"/>' + starFaceParts(px, py, R);
  return '<svg class="star-mascot star-mascot--full" viewBox="0 0 48 48"'
    + ' width="' + size + '" height="' + size + '" aria-hidden="true">'
    + '<g class="star-body">' + g + '</g>'
    + '<path class="star-spark" d="' + sparkle(5.6, 7.0, 2.2)
    + '" fill="' + STAR.cream + '"/>'
    + '<path class="star-spark star-spark--b" d="' + sparkle(42.6, 10.8, 1.5)
    + '" fill="' + STAR.cream + '"/>'
    + '</svg>';
}

function starFace(size) {
  /* 紧凑形态（26px 消息头像）：只留星形本体 + 脸，去掉飘星 —— 那个尺寸下
     两颗星屑只是两粒灰点，占位置不增识别度。
     R 与整只版同为 18：星星的剪影里本来就有大片空白，同一半径下它看着比熊的
     圆头小一圈，不顶满在 26px 就成了一颗小黄点。 */
  const R = 19.5, CX = 24, CY = 25.86;
  const px = (k) => (CX + k * R).toFixed(2);
  const py = (k) => (CY - k * R).toFixed(2);
  const G = STAR_GEO;
  const g = '<path d="' + starPathD(CX, CY, G.R * R, G.r * R, G.tipRound * R, G.notchRound * R)
    + '" fill="' + STAR.body + '"/>' + starFaceParts(px, py, R);
  return '<svg class="star-mascot star-mascot--face" viewBox="0 0 48 48"'
    + ' width="' + size + '" height="' + size + '" aria-hidden="true">'
    + '<g class="star-body">' + g + '</g></svg>';
}

/* ============================================================
 * 模型 ②：小星星（搪胶玩具风）
 * ============================================================ */
/* 调色板：奶油黄星身 + 墨色五官。与上面 2D 的 STAR 表逐色对齐。
   2026-10-25 撤掉了 `deep`（蜜黄手脚球）与 `blush`（腮红）—— 手脚本就是用户
   要删掉的「4 个角」，腮红在收紧后的星形上根本没有不溢出的位置（见 STAR_FACE
   的注释）。留着两个没人用的色号只会让下一个人以为还有手脚。 */
const SC = {
  body: 0xFFD97A,
  cream: 0xFFF6DE,
  ink: 0x4A3626,
  white: 0xFFFFFF,
};

function buildStarView(T) {
  const { toon } = makeToonKit(T);
  const { ball, ellip } = meshKit(T);

  const group = new T.Group();
  /* 头部整体挂在这里：轻晃 / 挤压呼吸都只动这一个 group */
  const headGroup = new T.Group();
  headGroup.position.set(0, 0.30, 0);
  group.add(headGroup);

  /* ---------------- 星身：圆角五角星挤出 + 软胶倒角 ---------------- */
  /* 倒角是「搪胶感」的全部来源：bevelThickness 给厚度上的圆边、bevelSize 让
     侧影比正面轮廓胖一圈。但这两个数在**五角星**上要比在圆头模型上克制得多：
     🚨 bevelSize 是**星形杀手**：它把轮廓整体向外偏移，而凹角是尖凹角，偏移
     在那里放得最大 —— 直接从两侧把凹角填平。旧版取 0.22 没事，是因为旧星
     r=0.55 本来就圆胖，填了也看不出来；换上 r=0.47 的星之后五个角会当场糊掉、
     变回一颗圆胖糖（第一版实测就是这样）。
     🚨 也不能一味往小收：toon 材质把法线量化成 8 档，倒角太窄就占不满一档 ——
     平的正面和倒角之间会变成**一条硬折线**（0.055 那版实测：角是尖了，但侧面
     挂着一道折痕）。0.10 是「角还看得出来」+「倒角还占得住一档」的交点。
     🚨 它同时决定**平脸的边界** = 轮廓 − bevelSize：眼睛外缘在 0.575R，所以
     bevelSize 也吃不了太大，否则眼白会压到倒角上，正面看是两块鼓起的白斑。 */
  const BEVEL_T = 0.34, DEPTH = 0.32, BEVEL_S = 0.10;
  const geo = new T.ExtrudeGeometry(makeStarShape(T), {
    depth: DEPTH, bevelEnabled: true, bevelThickness: BEVEL_T, bevelSize: BEVEL_S,
    bevelSegments: 12, curveSegments: 10, steps: 1,
  });
  geo.center();
  /* 正视平面（正面的那块平脸）所在的 z：挤出后 z 跨度为
     [-BEVEL_T, DEPTH+BEVEL_T]，居中后正面平面就在 (DEPTH+2*BEVEL_T)/2。 */
  const FACE_Z = (DEPTH + 2 * BEVEL_T) / 2;
  headGroup.add(new T.Mesh(geo, toon(SC.body)));

  /* ---------------- 脸：全部贴在那块平脸上 ---------------- */
  /* 五官位置一律读 STAR_FACE —— 与 2D 是同一份常量，两边错一点就会
     「切到 WebGL 换了一张脸」。 */
  const F = STAR_FACE;
  /* 🚨 星形的正面是平的，眼睛必须是**很薄**的椭球（sz≈0.16）。做成球体
     会凸出 0.2 以上，从侧面看就是两颗长在脸上的瘤 —— 熊是球头所以能凸，
     星是平面所以不能，这是两个模型最容易互相抄错的一处。 */
  const makeEye = (sx) => {
    const g = new T.Group();
    g.position.set(sx * F.eyeX, F.eyeY, 0);
    g.add(ellip(F.eyeRx, toon(SC.white), 0, 0, FACE_Z - 0.02, 1.0, F.eyeRy / F.eyeRx, 0.16));
    const pupil = ellip(F.pupilRx, toon(SC.ink), 0, F.pupilDy, FACE_Z + 0.01, 1.0,
      F.pupilRy / F.pupilRx, 0.16);
    g.add(pupil);
    g.add(ball(F.hiR1, toon(SC.white), F.hiX1, F.hiY1, FACE_Z + 0.02));
    g.add(ball(F.hiR2, toon(SC.white), F.hiX2, F.hiY2, FACE_Z + 0.02));
    g.userData.pupil = pupil;
    return g;
  };
  const eyeL = makeEye(-1), eyeR = makeEye(1);
  headGroup.add(eyeL); headGroup.add(eyeR);

  /* 嘴：ω 形，两个下弯半圈并排（Torus 取半圈 + 转 180° 朝下）。
     半环半径 = mouthHalf/2、圆心在 ±mouthHalf/2 ⇒ 整张嘴正好跨 ±mouthHalf，
     与 2D 那两段贝塞尔同宽。🚨 别再写死 0.072 / 0.065：那会让 3D 的嘴比 2D
     宽出近一倍，切换 WebGL 时能明显看出「换了张嘴」。 */
  const mr = F.mouthHalf / 2;
  const arc = () => new T.Mesh(new T.TorusGeometry(mr, 0.017, 8, 14, Math.PI), toon(SC.ink));
  const mL = arc(); mL.position.set(-mr, F.mouthY, FACE_Z + 0.005); mL.rotation.z = Math.PI;
  const mR = arc(); mR.position.set(mr, F.mouthY, FACE_Z + 0.005); mR.rotation.z = Math.PI;
  headGroup.add(mL); headGroup.add(mR);

  const scene = new T.Scene();
  scene.add(group);
  lightScene(T, scene);
  const { camera, box, size } = frameCamera(T, group);
  try {
    scene.add(makeShadowPatch(T, box.min.y + 0.02, size.x * 0.42, '62,44,18'));
  } catch { /* 无 2d context */ }

  let blinkAt = 0.9, blinkStart = -1;

  return {
    scene, camera, group,
    update(t, dt, curX, curY) {
      /* 挤压呼吸：横向收、纵向涨，像一颗有弹性的软糖。幅度 1.5% 就够 ——
         再大就成了「心跳」，看着发慌。 */
      const jelly = Math.sin(t * 2.1);
      headGroup.scale.set(1 - 0.012 * jelly, 1 + 0.016 * jelly, 1 - 0.012 * jelly);

      /* 整体：浮 + 侧倾 + 极缓的自转。自转幅度只有 0.28 rad ——
         星星是扁的，转到侧面就只剩一条线，转多了会「消失」。 */
      group.position.y = 0.055 * Math.sin(t * 1.65);
      group.rotation.y = 0.28 * Math.sin(t * 0.5);
      group.rotation.z = 0.045 * Math.sin(t * 1.05);

      /* 头：追指针微转 + 歪头 */
      headGroup.rotation.z = 0.05 * Math.sin(t * 0.85);
      headGroup.rotation.y = curX * 0.16;
      headGroup.rotation.x = curY * 0.08;

      /* 瞳孔跟随（幅度比熊小：星的脸是平的，动多了像贴纸在滑）。
         基准值必须取 STAR_FACE.pupilDy —— 写死 -0.015 会让瞳孔在「静止」时
         就已经偏了 0.005，指针一回来眼珠看着比 2D 高一点点。 */
      const px = curX * 0.032, py = -curY * 0.026;
      for (const e of [eyeL, eyeR]) {
        const p = e.userData.pupil;
        if (p) { p.position.x = px; p.position.y = F.pupilDy + py; }
      }

      /* 眨眼 */
      let k = 1;
      if (blinkStart < 0 && t > blinkAt) blinkStart = t;
      if (blinkStart >= 0) {
        const p = (t - blinkStart) / 0.15;
        if (p >= 1) { blinkStart = -1; blinkAt = t + 1.4 + Math.random() * 3.0; }
        else k = 1 - 0.92 * Math.sin(p * Math.PI);
      }
      eyeL.scale.y = k; eyeR.scale.y = k;
    },
  };
}

/** 圆角星形 → THREE.Shape。顶点表来自 kitgeo.js 的 starOutline，
 *  与 2D SVG 用的是**同一组比例**，两套图才是同一只星。 */
function makeStarShape(T) {
  const G = STAR_GEO;
  const pts = starOutline(G.R, G.r, G.tipRound, G.notchRound);
  const s = new T.Shape();
  s.moveTo(pts[0].b[0], pts[0].b[1]);
  for (let i = 1; i <= pts.length; i++) {
    const p = pts[i % pts.length];
    s.lineTo(p.a[0], p.a[1]);
    s.quadraticCurveTo(p.c[0], p.c[1], p.b[0], p.b[1]);
  }
  s.closePath();
  return s;
}

/* ------------------------------------------------------------
 * 对外契约。core/ai-mascots.js 读这个对象注册，core/ai-mascot3d.js
 * 读它建 3D 视图与 2D 兜底图 —— 「动四处」被这里消灭成动一处。
 * ------------------------------------------------------------ */
export const appearance = {
  id: 'starkid', label: '小星星', kind: 'mascot',
  description: '一颗会眨眼、轻轻晃的五角星',
  full: starFull,
  face: starFace,
  /* T 是 Three.js 命名空间，由渲染器注入（本文件不 import three，
     否则首屏就会把 Three.js 拖下来）。 */
  build: buildStarView,
};
