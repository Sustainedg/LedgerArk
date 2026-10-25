/* ============================================================
 * 吉祥物共享几何（最底层）
 * ------------------------------------------------------------
 * starOutline() 生成的顶点表**同时**被 2D（拼 SVG path）与 3D（拼
 * THREE.Shape）使用 —— 所以它既不属于 kit2d 也不属于 kit3d，单独一层。
 *
 * 🚨 本文件不许 import 任何东西。这是整棵依赖树的根：
 *      kitgeo.js ← kit2d.js / kit3d.js ← mascots/<id>.js
 *      mascots/<id>.js ← core/ai-mascots.js ← core/ai-mascot3d.js
 * ============================================================ */
/** 圆角星形的顶点表（数学坐标，y 朝上，顶角固定在 +90°）。
 *  返回每项 { a, c, b }：a = 沿前一条边进入本角前的折点，c = 角顶点（二次贝塞尔
 *  控制点），b = 离开本角后的折点。2D 用它拼 SVG path，3D 用它拼 THREE.Shape。 */
export function starOutline(R, r, tipRound, notchRound, n = 5) {
  const N = n * 2;
  const V = [], T = [];
  for (let i = 0; i < N; i++) {
    const ang = Math.PI / 2 + i * Math.PI / n;
    const rad = i % 2 === 0 ? R : r;
    V.push([Math.cos(ang) * rad, Math.sin(ang) * rad]);
    T.push(i % 2 === 0 ? tipRound : notchRound);
  }
  /* 圆角做法：把每个角「切掉」，用二次贝塞尔从切点弯到另一个切点，控制点取角本身。
     这对凸角是圆角、对凹角是「圆弧内凹」—— 星形五凸五凹，一个算法正好两种都吃。 */
  const cut = (from, to, dist) => {
    const dx = from[0] - to[0], dy = from[1] - to[1];
    const len = Math.hypot(dx, dy) || 1;
    return [to[0] + dx / len * dist, to[1] + dy / len * dist];
  };
  const out = [];
  for (let i = 0; i < N; i++) {
    const cur = V[i], prev = V[(i - 1 + N) % N], next = V[(i + 1) % N];
    const d = T[i];
    out.push({ a: cut(prev, cur, d), c: cur, b: cut(next, cur, d) });
  }
  return out;
}
