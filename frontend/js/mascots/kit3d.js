/* ============================================================
 * 吉祥物 3D 建模共享工具箱
 * ------------------------------------------------------------
 * 六个形象**都要用**的几何 / 材质 / 布光 / 取景工具。放这里而不放在
 * core/ai-mascot3d.js，是为了让依赖方向只有一条：
 *
 *   mascots/kit3d.js   ← mascots/<id>.js（六个形象）
 *   mascots/<id>.js    ← core/ai-mascots.js（注册表）
 *   core/ai-mascots.js ← core/ai-mascot3d.js（渲染器）
 *
 * 🚨 kit3d.js 不许 import 任何东西 —— 它是最底层。反过来若把工具箱放进
 *    ai-mascot3d.js，形象文件就要 import 渲染器，而渲染器又要 import 注册表，
 *    注册表再 import 形象文件 —— 成一个环。
 *
 * 🚨 makeStarShape()（小星星专用、依赖 STAR_GEO 的半径）不在本文件，
 *    它跟着小星星住在 mascots/starkid.js。本文件的 starShapeOf() 是
 *    任意半径的通版，星屑 / 帽尖星用它。
 * ============================================================ */
import { starOutline } from './kitgeo.js';

/* ---------------- 共享几何 / 材质工具 ---------------- */

/** toon 材质工厂。8 档渐变 —— 3 档时球体上会出现大块硬边暗斑，档数加到 8、
 *  暗部起点抬到 105，明暗过渡才像软胶玩具而不是塑料切面。
 *  第三个参数是透传给 MeshToonMaterial 的选项（side 之类）—— 编篮子的开口圆筒
 *  必须 DoubleSide 才看得见内壁。 */
export function makeToonKit(T) {
  const tones = new Uint8Array([105, 130, 155, 180, 205, 228, 245, 255]);
  const gradient = new T.DataTexture(tones, tones.length, 1, T.RedFormat);
  gradient.needsUpdate = true;
  return {
    toon: (c, o) => new T.MeshToonMaterial({ color: c, gradientMap: gradient, ...(o || {}) }),
    soft: (c, o2) => new T.MeshToonMaterial({
      color: c, gradientMap: gradient, transparent: true, opacity: o2,
    }),
  };
}

export function meshKit(T) {
  const ball = (r, mat, x, y, z) => {
    /* 分段给到 40×28：肚皮 / 腮红这类「贴脸」件与主体球的交线由三角面逼近，
       段数不足时那条交线会变成一圈锯齿。 */
    const m = new T.Mesh(new T.SphereGeometry(r, 40, 28), mat);
    m.position.set(x || 0, y || 0, z || 0);
    return m;
  };
  const ellip = (r, mat, x, y, z, sx, sy, sz) => {
    const m = ball(r, mat, x, y, z);
    m.scale.set(sx, sy, sz);
    return m;
  };
  return { ball, ellip };
}

/** 任意半径的圆角星 → 可挤出的 Shape（星屑 / 帽尖星用；小星星本体走 makeStarShape）。
 *  与 2D 的 starPathD 同一份顶点表，星屑在两套图里是同一颗星屑。 */
export function starShapeOf(T, R, r, tipRound, notchRound, n = 4) {
  const pts = starOutline(R, r, tipRound, notchRound, n);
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

/** 挤出成一块有厚度的星屑（薄片，带小倒角，正对镜头时边缘不会是一条刀锋）。 */
export function starChip(T, mat, R, depth) {
  return new T.Mesh(new T.ExtrudeGeometry(
    starShapeOf(T, R, R * 0.30, R * 0.26, R * 0.16, 4),
    { depth, bevelEnabled: true, bevelThickness: depth * 0.5, bevelSize: R * 0.10,
      bevelSegments: 2, curveSegments: 5 },
  ), mat);
}

/** 一盏冷白主光 + 一盏暖补光 + 一盏背后轮廓光 + 半球环境光。
 *  光比刻意压得小：反差大虽然立体，但 64px 下会变成「一半脸是黑的」，不亲切。 */
export function lightScene(T, scene) {
  scene.add(new T.HemisphereLight(0xFFF6E9, 0xA07048, 1.3));
  const key = new T.DirectionalLight(0xFFFFFF, 1.25); key.position.set(3, 6, 5); scene.add(key);
  const fill = new T.DirectionalLight(0xFFE9D2, 0.42); fill.position.set(-4, 2, 3); scene.add(fill);
  /* toon 不吃环境光，没有背后这盏侧脸会糊死 */
  const rim = new T.DirectionalLight(0xFFF2E0, 0.55); rim.position.set(-2, 2.5, -5); scene.add(rim);
}

/** 按包围盒自动取景。
 *  🚨 用 max(宽, 高) 而不是只看高：小熊是竖长的（看高够用），小星星是横宽的 ——
 *  只按高算距离会把两侧的星尖裁出画外。手写相机距离的代价就是「改一次比例裁一次」，
 *  这个旧坑（旧版小熊头顶被裁）别重犯。 */
export function frameCamera(T, group) {
  group.updateMatrixWorld(true);
  const box = new T.Box3().setFromObject(group);
  const size = box.getSize(new T.Vector3());
  const center = box.getCenter(new T.Vector3());
  const fov = 38;
  const extent = Math.max(size.x, size.y);
  const dist = (extent / 2) / Math.tan((fov / 2) * Math.PI / 180) * 1.16;
  const camera = new T.PerspectiveCamera(fov, 1, 0.1, 80);
  camera.position.set(center.x, center.y, center.z + dist);
  camera.lookAt(center.x, center.y, center.z);
  return { camera, box, size };
}
