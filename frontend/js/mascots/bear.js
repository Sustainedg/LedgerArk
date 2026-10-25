/* ============================================================
 * 吉祥物 · 小熊（id: bear）
 * ------------------------------------------------------------
 * 一只形象的**全部真相**都在这一个文件里：2D SVG 几何、2D 画法、
 * 3D 建模。改这只只开这一个文件。
 *
 * 🚨 2D 与 3D **同源**：3D 的调色板与比例常量必须与 2D 的逐项对齐 ——
 *    2D 是 WebGL 不可用 / 加载失败 / 建模抛异常时的回退形态。两套一旦
 *    漂移，用户就会看到「WebGL 挂了之后换了只颜色不同的小熊」。
 *    老代码里 3D 从 ai-mascots.js import 这些常量，现在它们同文件，
 *    天然同源，改一处两边同时生效。
 *
 * 对外只导出 appearance。其余全部是文件内私有，不 export ——
 * 免得下一个加形象的人误以为这些是可以跨形象复用的公共函数。
 * ============================================================ */
import { makeToonKit, meshKit, lightScene, frameCamera } from './kit3d.js';

/* ------------------------------------------------------------
 * 内置吉祥物：小熊（圆鼓鼓的肚子 + 会呼吸 / 摇耳朵 / 轻轻晃）
 * ------------------------------------------------------------ */
/* 调色板：暖蜂蜜棕 + 奶油肚 + 粉腮红。颜色写死（形象是「贴纸」，不随主题变），
   这样深色模式下小熊仍是那只暖色小熊，而不是被主题色吃掉。
   与下面 3D 的 C 表逐色对齐 —— 2D 是 3D 的回退形态，两套配色一旦
   漂移，用户会看到「WebGL 失败后换了只颜色不同的熊」。 */
const BEAR = {
  fur: '#C28E5E', furDark: '#B4864F', belly: '#F7E6D0',
  innerEar: '#E7B49B', dark: '#3E2C20', blush: '#F58F88',
};

/* ------------------------------------------------------------
 * 2D 版与 3D 版共用同一套「可爱判据」：头比身子大、眼白框住大瞳孔 + 双高光、
 * ω 形微笑嘴、口鼻凸出、粉脚垫。
 * ------------------------------------------------------------ */
/* ⚠️ 下面的每个坐标都是从本文件 3D 部分的造型**按同一比例换算**出来的
   （头心为原点，单位半径 = 头半径），不是随手画的。两套图必须看得出是同一只熊：
   耳朵的位置角度、眼距、口鼻占比一旦分叉，用户会在「WebGL 失败回退 2D」或
   「消息头像 vs 悬浮球」之间看到两张不同的脸。改 3D 造型时请同步这里。
   换算方式：2D 坐标 = 头心 + (3D 相对坐标 × 头半径)。 */
function bearFull(size) {
  /* 整只坐姿小熊。头半径取 11（48 格满构图）。.bear-body 整体轻晃，
     .bear-belly 呼吸，.bear-ear-l/r 摇耳朵 —— 动画在 style.css 里按 class 绑。 */
  return '<svg class="bear-mascot bear-mascot--full" viewBox="0 0 48 48"'
    + ' width="' + size + '" height="' + size + '" aria-hidden="true">'
    + '<g class="bear-body">'
    /* 身体（短圆，比头小一圈）+ 奶油肚 */
    + '<ellipse cx="24" cy="33.2" rx="10.2" ry="10.8" fill="' + BEAR.fur + '"/>'
    + '<ellipse class="bear-belly" cx="24" cy="33.6" rx="6.6" ry="6.3" fill="' + BEAR.belly + '"/>'
    /* 手臂 / 脚 + 粉脚垫 */
    + '<ellipse cx="13.8" cy="34.7" rx="2.9" ry="4.2" fill="' + BEAR.furDark + '"/>'
    + '<ellipse cx="34.2" cy="34.7" rx="2.9" ry="4.2" fill="' + BEAR.furDark + '"/>'
    + '<ellipse cx="18.9" cy="41.3" rx="4.0" ry="2.8" fill="' + BEAR.furDark + '"/>'
    + '<ellipse cx="29.1" cy="41.3" rx="4.0" ry="2.8" fill="' + BEAR.furDark + '"/>'
    + '<ellipse cx="18.9" cy="41.1" rx="1.5" ry="1.0" fill="' + BEAR.innerEar + '"/>'
    + '<ellipse cx="29.1" cy="41.1" rx="1.5" ry="1.0" fill="' + BEAR.innerEar + '"/>'
    /* 耳朵（要摇的，单独带 class）+ 内耳 */
    + '<circle class="bear-ear bear-ear-l" cx="15.9" cy="8.1" r="4.4" fill="' + BEAR.fur + '"/>'
    + '<circle class="bear-ear bear-ear-r" cx="32.1" cy="8.1" r="4.4" fill="' + BEAR.fur + '"/>'
    + '<circle cx="16.3" cy="8.4" r="2.3" fill="' + BEAR.innerEar + '"/>'
    + '<circle cx="31.7" cy="8.4" r="2.3" fill="' + BEAR.innerEar + '"/>'
    + '<circle cx="24" cy="16" r="11" fill="' + BEAR.fur + '"/>'
    /* 口鼻（凸出脸面）+ 腮红 */
    + '<ellipse cx="24" cy="17.3" rx="4.0" ry="3.2" fill="' + BEAR.belly + '"/>'
    + '<ellipse cx="16.7" cy="16.4" rx="1.9" ry="1.35" fill="' + BEAR.blush + '" opacity="0.7"/>'
    + '<ellipse cx="31.3" cy="16.4" rx="1.9" ry="1.35" fill="' + BEAR.blush + '" opacity="0.7"/>'
    /* 眼：眼白 → 瞳孔 → 一大一小两个高光。缺了眼白，瞳孔就是两个黑洞 */
    + '<ellipse cx="19.8" cy="13.6" rx="3.1" ry="3.3" fill="#fff"/>'
    + '<ellipse cx="28.2" cy="13.6" rx="3.1" ry="3.3" fill="#fff"/>'
    + '<ellipse cx="19.9" cy="13.9" rx="1.93" ry="2.12" fill="' + BEAR.dark + '"/>'
    + '<ellipse cx="28.1" cy="13.9" rx="1.93" ry="2.12" fill="' + BEAR.dark + '"/>'
    + '<circle cx="19.2" cy="13.1" r="0.83" fill="#fff"/>'
    + '<circle cx="28.8" cy="13.1" r="0.83" fill="#fff"/>'
    + '<circle cx="20.7" cy="14.8" r="0.42" fill="#fff"/>'
    + '<circle cx="27.3" cy="14.8" r="0.42" fill="#fff"/>'
    + '<ellipse cx="24" cy="16.1" rx="1.9" ry="1.45" fill="' + BEAR.dark + '"/>'
    /* ω 形微笑嘴：一竖 + 两个下弯小弧 */
    + '<path d="M24 16.9v0.7" stroke="' + BEAR.dark + '" stroke-width="0.8" stroke-linecap="round"/>'
    + '<path d="M24 17.6q-0.95 1-1.85 0" stroke="' + BEAR.dark + '" stroke-width="0.8"'
    + ' fill="none" stroke-linecap="round"/>'
    + '<path d="M24 17.6q0.95 1 1.85 0" stroke="' + BEAR.dark + '" stroke-width="0.8"'
    + ' fill="none" stroke-linecap="round"/>'
    + '</g></svg>';
}

function bearFace(size) {
  /* 紧凑形态：只画头（耳朵 + 脸），给 26px 消息头像用 —— 整只熊在那么小的地方
     会糊成一团，只留头反而一眼能认出是熊。头半径放大到 15（整只版是 11），
     因为小尺寸下细节会整条消失，五官得先占满画面。换算比例与整只版完全一致。 */
  return '<svg class="bear-mascot bear-mascot--face" viewBox="0 0 48 48"'
    + ' width="' + size + '" height="' + size + '" aria-hidden="true">'
    + '<g class="bear-body">'
    + '<circle class="bear-ear bear-ear-l" cx="12.9" cy="13.2" r="6" fill="' + BEAR.fur + '"/>'
    + '<circle class="bear-ear bear-ear-r" cx="35.1" cy="13.2" r="6" fill="' + BEAR.fur + '"/>'
    + '<circle cx="13.5" cy="13.6" r="3.1" fill="' + BEAR.innerEar + '"/>'
    + '<circle cx="34.5" cy="13.6" r="3.1" fill="' + BEAR.innerEar + '"/>'
    + '<circle cx="24" cy="26" r="15" fill="' + BEAR.fur + '"/>'
    + '<ellipse cx="24" cy="27.8" rx="5.5" ry="4.4" fill="' + BEAR.belly + '"/>'
    + '<ellipse cx="14.1" cy="26.6" rx="2.6" ry="1.85" fill="' + BEAR.blush + '" opacity="0.7"/>'
    + '<ellipse cx="33.9" cy="26.6" rx="2.6" ry="1.85" fill="' + BEAR.blush + '" opacity="0.7"/>'
    + '<ellipse cx="18.3" cy="22.7" rx="4.28" ry="4.53" fill="#fff"/>'
    + '<ellipse cx="29.7" cy="22.7" rx="4.28" ry="4.53" fill="#fff"/>'
    + '<ellipse cx="18.4" cy="23.15" rx="2.63" ry="2.89" fill="' + BEAR.dark + '"/>'
    + '<ellipse cx="29.6" cy="23.15" rx="2.63" ry="2.89" fill="' + BEAR.dark + '"/>'
    + '<circle cx="17.4" cy="22" r="1.13" fill="#fff"/>'
    + '<circle cx="30.6" cy="22" r="1.13" fill="#fff"/>'
    + '<circle cx="19.5" cy="24.3" r="0.57" fill="#fff"/>'
    + '<circle cx="28.5" cy="24.3" r="0.57" fill="#fff"/>'
    + '<ellipse cx="24" cy="26.4" rx="2.6" ry="1.98" fill="' + BEAR.dark + '"/>'
    + '<path d="M24 27.5v1" stroke="' + BEAR.dark + '" stroke-width="1.05" stroke-linecap="round"/>'
    + '<path d="M24 28.5q-1.3 1.35-2.5 0" stroke="' + BEAR.dark + '" stroke-width="1.05"'
    + ' fill="none" stroke-linecap="round"/>'
    + '<path d="M24 28.5q1.3 1.35 2.5 0" stroke="' + BEAR.dark + '" stroke-width="1.05"'
    + ' fill="none" stroke-linecap="round"/>'
    + '</g></svg>';
}

/* ------------------------------------------------------------
 * 内置吉祥物 ②：小星星（搪胶质感的五角星，会呼吸 / 眨眼 / 轻轻晃）
 * ------------------------------------------------------------
 * 2026-10-25 改造：用户要求「不要有 4 个角，就是星星的样子」。
 * 旧版是「五角星当身体 + 四个星尖各套一颗橘色圆球当手和脚」—— 那四颗球正好
 * 盖住左右两个侧尖和下面两个尖，整只只剩顶角露着，读起来是「一颗圆胖糖挂
 * 四个球」，那四个球就是用户说的「4 个角」。现在球全撤，五角星完整露出来。
 *
 * 连带把星形比例收紧了（见 STAR_GEO）：角上的球一撤，原来那个「凹角极浅」
 * 的胖星就藏不住了。 */
/* 与 3D 版共用同一组「星形比例」（都以星尖半径 R 为单位）：
 *   R = 星尖半径、r = 凹角半径、tipRound / notchRound = 尖角 / 凹角的圆角。
 * 🚨 本文件 3D 部分**直接用这一份常量**挤出 ExtrudeGeometry —— 两边各写一套
 *   数字，用户就会在「悬浮球 vs 消息头像」看到两个胖瘦不同的星。改造型只改这里。
 *
 * r/R 的来历：标准五角星 = cos72°/cos36° ≈ 0.382（五条边正好等长）。
 * 旧值 0.55 是「圆胖海星」的比例，凹角几乎看不出内凹；收到 0.47 之后星尖才
 * 明确探出来，同时比 0.382 胖一点，保住搪胶软糖那种「吹胀」的手感。
 * 0.42 以下别试：26px 消息头像会变成一枚硬边图标。 */
/* ============================================================
 * 模型 ①：小熊
 * ============================================================ */
/* 调色板：暖蜂蜜棕 + 奶油肚 + 粉腮红。颜色写死（形象是「贴纸」，不随主题变），
   这样深色模式下小熊仍是那只暖色小熊，而不是被主题色吃掉。与上面 2D 的
   BEAR 表逐色对齐 —— 2D 是回退形态，两套配色一旦漂移，用户会看到「WebGL 失败后
   换了只颜色不同的熊」。 */
const C = {
  fur: 0xC28E5E,      // 主体毛色
  furDeep: 0xB4864F,  // 四肢 / 耳背：只比主体深一档。再深就变成「贴片」，
                      // 手脚会像贴纸一样浮在身体上
  belly: 0xF7E6D0,    // 奶油肚 / 口鼻
  innerEar: 0xE7B49B, // 内耳 + 脚垫（粉棕，别用腮红那个亮粉，会抢眼）
  ink: 0x3E2C20,      // 眼睛 / 嘴线
  nose: 0x4A3527,     // 鼻头：比眼睛浅一点，避免和眼睛抢焦点
  blush: 0xF58F88,
  white: 0xFFFFFF,
};

/* 瞳孔相对眼球中心的纵向偏移。压在 0 时瞳孔会显得「往上看」（眼白全堆在下缘），
   像走神；微微下移才有「正在看着你」的对视感。动画里做指针跟随也以它为基准。 */
const PUPIL_Y = -0.03;

function buildBearView(T) {
  const { toon, soft } = makeToonKit(T);
  const { ball, ellip } = meshKit(T);

  const group = new T.Group();

  /* ---------------- 身体：短圆，1 : 0.9 里的「0.9」---------------- */
  /* bodyGroup 的原点放在**腹部中心**（不是世界原点），呼吸缩放才绕肚子，
     否则一吸气整只熊会往脚下沉。手臂 / 脚 / 尾巴都挂在里面，跟着一起起伏。 */
  const bodyGroup = new T.Group();
  bodyGroup.position.set(0, -0.72, 0);
  /* 身体刻意在 y 向拉长（1.12）—— 目的是让「头轮廓」与「身体轮廓」的交叉点
     落在两者宽度恰好相等的高度上，接缝就自然消失。早先试过「加一颗补缝球」，
     那会外扩成一圈围脖；也试过不拉长，那会露出头底形成断裂的葫芦腰。
     正解是让两个球充分相交、宽度在交点处相等。 */
  bodyGroup.add(ellip(0.88, toon(C.fur), 0, 0, 0, 1.05, 1.12, 0.90));
  /* 奶油肚：扁球贴在身前。凸出量必须够（这里约 0.06）—— 与身体表面只差
     0.02 时会深度冲突，边缘出现一圈毛刺状锯齿，那就是「脏」。 */
  bodyGroup.add(ellip(0.60, toon(C.belly), 0, -0.04, 0.48, 1.0, 0.95, 0.62));
  /* 尾巴：转身时露出来，一小点是「活物」的偶然感 */
  bodyGroup.add(ellip(0.17, toon(C.belly), 0, -0.34, -0.74, 1, 1, 1));

  /* 手臂：枢轴放肩，球偏移到外侧 —— 挥手时绕肩转，不是原地自转。
     用拉长的椭球而非正球：正球贴上去只是两颗瘤，拉长才有「短胳膊」的走向。 */
  const armPivotL = new T.Group(); armPivotL.position.set(-0.74, 0.36, 0.20);
  armPivotL.add(ellip(0.29, toon(C.furDeep), -0.19, -0.50, 0.16, 0.92, 1.30, 0.92));
  const armPivotR = new T.Group(); armPivotR.position.set(0.74, 0.36, 0.20);
  armPivotR.add(ellip(0.29, toon(C.furDeep), 0.19, -0.50, 0.16, 0.92, 1.30, 0.92));
  bodyGroup.add(armPivotL); bodyGroup.add(armPivotR);

  /* 脚：扁球 + 脚垫，往 +z 探出身体（坐着时脚尖冲前，是这个姿势的读法）。
     脚垫朝正前，是小熊的灵魂细节之一，64px 下也能看见那小片粉。 */
  for (const s of [-1, 1]) {
    bodyGroup.add(ellip(0.36, toon(C.furDeep), s * 0.46, -0.74, 0.50, 1.0, 0.70, 1.16));
    bodyGroup.add(ellip(0.16, toon(C.innerEar), s * 0.46, -0.74, 0.87, 0.86, 0.86, 0.30));
  }
  group.add(bodyGroup);

  /* ---------------- 头：比身子大，全部子件绕头心（0.84）排布 ---------------- */
  const headGroup = new T.Group();
  headGroup.position.set(0, 0.84, 0);
  headGroup.add(ball(1.0, toon(C.fur), 0, 0, 0));

  /* 耳朵：枢轴在**耳根**（贴着头内侧那一点），球体再偏到耳尖。
     枢轴若放在球心，摇耳朵就等于让球自转 —— 球对称，肉眼看不见。
     这是「代码有动画但看着不动」的经典坑。 */
  const earPivotL = new T.Group(); earPivotL.position.set(-0.58, 0.56, -0.10);
  earPivotL.add(ball(0.40, toon(C.fur), -0.16, 0.16, 0));
  const earPivotR = new T.Group(); earPivotR.position.set(0.58, 0.56, -0.10);
  earPivotR.add(ball(0.40, toon(C.fur), 0.16, 0.16, 0));
  headGroup.add(earPivotL); headGroup.add(earPivotR);
  /* 内耳：故意往 +z 偏，从耳球前表面凸出一点点 —— 露出的是个月牙，
     比贴一块完整的圆片更像真耳朵的内侧凹陷。 */
  headGroup.add(ball(0.21, toon(C.innerEar), -0.765, 0.745, 0.18));
  headGroup.add(ball(0.21, toon(C.innerEar), 0.765, 0.745, 0.18));

  /* 口鼻：凸出脸面约 0.09，和脸颊形成明暗分界 —— 脸才不会像个光球 */
  headGroup.add(ellip(0.36, toon(C.belly), 0, -0.12, 0.76, 1.02, 0.82, 0.82));
  /* 鼻头：扁椭球，比口鼻再凸出一点 */
  headGroup.add(ellip(0.145, toon(C.nose), 0, 0.04, 1.00, 1.20, 0.92, 0.70));

  /* 嘴：ω 形 = 两个下弯小弧并排（Torus 取半圈 + 转 180° 朝下）。
     位置略嵌进口鼻（不是浮在表面），看起来像刻上去的。 */
  const arc = () => new T.Mesh(new T.TorusGeometry(0.082, 0.021, 8, 14, Math.PI), toon(C.ink));
  const mL = arc(); mL.position.set(-0.072, -0.10, 1.062); mL.rotation.z = Math.PI;
  const mR = arc(); mR.position.set(0.072, -0.10, 1.062); mR.rotation.z = Math.PI;
  headGroup.add(mL); headGroup.add(mR);

  /* 腮红：扁椭球贴脸颊，中心 z 取在头表面之外 —— 埋进去就看不见了，
     这是贴脸类装饰最容易算错的一个数。 */
  headGroup.add(ellip(0.17, soft(C.blush, 0.85), -0.66, -0.04, 0.745, 1.0, 0.72, 0.32));
  headGroup.add(ellip(0.17, soft(C.blush, 0.85), 0.66, -0.04, 0.745, 1.0, 0.72, 0.32));

  /* ---------------- 眼睛：眼白 → 瞳孔 → 双高光，三层都放进 eyeGroup ---------------- */
  /* 眨眼靠把整个 eyeGroup 的 y 压扁 —— 三层一起压成一条横线，视觉上就是闭眼。
     分开压会露出后头的头球，看着像眼球掉出来。 */
  const makeEye = (sx) => {
    const g = new T.Group();
    g.position.set(sx * 0.38, 0.22, 0);
    g.add(ellip(0.285, toon(C.white), 0, 0.02, 0.80, 1.0, 1.06, 0.62));
    const pupil = ellip(0.175, toon(C.ink), 0, PUPIL_Y, 0.93, 1.0, 1.10, 0.55);
    g.add(pupil);
    /* 主高光在左上、副高光在右下：单一高光像玻璃珠，两个才有湿润感。
       两眼高光朝同一侧（统一光源），不镜像。 */
    g.add(ball(0.075, toon(C.white), -0.065, 0.075, 1.00));
    g.add(ball(0.038, toon(C.white), 0.075, -0.065, 1.00));
    /* 瞳孔引用挂在 userData 上，动画里就不用数 children 下标 —— 往眼组里
       加个睫毛 / 眼线就会把下标移位，那种 bug 不报错、只是眼神不动。 */
    g.userData.pupil = pupil;
    return g;
  };
  const eyeL = makeEye(-1), eyeR = makeEye(1);
  headGroup.add(eyeL); headGroup.add(eyeR);

  group.add(headGroup);

  const scene = new T.Scene();
  scene.add(group);
  lightScene(T, scene);
  const { camera, box, size } = frameCamera(T, group);
  try {
    scene.add(makeShadowPatch(T, box.min.y + 0.02, size.x * 0.55, '58,38,22'));
  } catch { /* 拿不到 2d context 就干脆不要影子 */ }

  /* 动画状态放闭包：每个模型一份，互不干扰 */
  let blinkAt = 1.4, blinkStart = -1;

  return {
    scene, camera, group,
    update(t, dt, curX, curY) {
      /* 呼吸：躯干非等比缩放（y 涨得多一点） */
      const breath = Math.sin(t * 1.9);
      bodyGroup.scale.set(1 + 0.018 * breath, 1 + 0.032 * breath, 1 + 0.018 * breath);

      /* 整体：上下浮 + 缓慢转身（展示 3D 体积）+ 轻微侧倾 */
      group.position.y = 0.045 * Math.sin(t * 1.6);
      group.rotation.y = 0.38 * Math.sin(t * 0.55);
      group.rotation.z = 0.03 * Math.sin(t * 1.1);

      /* 头：歪头 + 追指针微转。追指针幅度压到 0.14 —— 大了像摇头娃娃，
         而且会和上面的整体转身打架。 */
      headGroup.rotation.z = 0.055 * Math.sin(t * 0.9);
      headGroup.rotation.y = curX * 0.14;
      headGroup.rotation.x = curY * 0.07 + 0.02 * Math.sin(t * 1.5 + 1.0);
      headGroup.position.y = 0.84 + 0.012 * Math.sin(t * 1.9 + 0.9);

      /* 摇耳朵：两耳相位差 0.6，避免完全同步 */
      earPivotL.rotation.z = 0.13 * Math.sin(t * 2.6);
      earPivotR.rotation.z = -0.13 * Math.sin(t * 2.6 + 0.6);

      /* 瞳孔：跟着指针做微小平移（不转头，只眼球动） */
      const px = curX * 0.055, py = PUPIL_Y - curY * 0.045;
      const pl = eyeL.userData.pupil, pr = eyeR.userData.pupil;
      if (pl) { pl.position.x = px; pl.position.y = py; }
      if (pr) { pr.position.x = px; pr.position.y = py; }

      /* 眨眼：0.16s 内用 sin 包络压扁再弹回（sin 起止都平滑，不会突然一跳） */
      let k = 1;
      if (blinkStart < 0 && t > blinkAt) blinkStart = t;
      if (blinkStart >= 0) {
        const p = (t - blinkStart) / 0.16;
        if (p >= 1) { blinkStart = -1; blinkAt = t + 1.6 + Math.random() * 2.8; }
        else k = 1 - 0.92 * Math.sin(p * Math.PI);
      }
      eyeL.scale.y = k; eyeR.scale.y = k;

      /* 挥手：每 7.5s 挥一次，1.6s 内 4 个来回，两端用 sin 包络收力。
         包络很重要 —— 没有它手会「啪」地立起来再「啪」地掉下去。 */
      const cyc = t % 7.5;
      let wave = 0;
      if (cyc < 1.6) wave = Math.sin(cyc * Math.PI * 4) * Math.sin((cyc / 1.6) * Math.PI);
      armPivotR.rotation.z = 0.10 + wave * 0.85;
      armPivotL.rotation.z = -0.10 - wave * 0.18;   // 左手只跟着轻轻晃
    },
  };
}

/* ------------------------------------------------------------
 * 对外契约。core/ai-mascots.js 读这个对象注册，core/ai-mascot3d.js
 * 读它建 3D 视图与 2D 兜底图 —— 「动四处」被这里消灭成动一处。
 * ------------------------------------------------------------ */
export const appearance = {
  id: 'bear', label: '小熊', kind: 'mascot',
  description: '圆鼓鼓肚子的小熊，会轻轻呼吸、摇耳朵',
  full: bearFull,
  face: bearFace,
  /* T 是 Three.js 命名空间，由渲染器注入（本文件不 import three，
     否则首屏就会把 Three.js 拖下来）。 */
  build: buildBearView,
};
