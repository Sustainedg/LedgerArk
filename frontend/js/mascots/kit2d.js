/* ============================================================
 * 吉祥物 2D 画图共享工具箱
 * ------------------------------------------------------------
 * 与 kit3d.js 对称：跨形象共用的 2D SVG 小工具放这里。
 *
 * 🚨 本文件不 import 任何东西，也不依赖任何形象 —— 它是最底层，
 *    和 kit3d.js 平级。
 *
 * 为什么连两个三行的格式化函数都要抽出来：它们原先定义在**魔女**区块里，
 * 却被**煤炭精灵**引用（f3 / pt2）；starPathD() 则住在**小星星**区块里，
 * 却被**星星娃**拿去画星屑。这种「A 家住着 B 的东西」在大文件里看不见 ——
 * 只有把文件拆开、逐个跑一遍才会当场报错。现在它们有了自己的家，
 * 谁用谁 import，依赖是显式的。
 * ============================================================ */
import { starOutline } from './kitgeo.js';

/** 数字 → SVG 字符串（3 位小数足够，48px 上 0.001 单位 = 0.006px）。 */
export const f3 = (v) => (Math.round(v * 1000) / 1000).toString();
/** 坐标对 → SVG 字符串。 */
export const pt2 = (x, y) => f3(x) + ' ' + f3(y);

/** 顶点表 → SVG path 的 d（注意 y 取负：数学坐标朝上，SVG 朝下）。 */
export function starPathD(cx, cy, R, r, tipRound, notchRound, n = 5) {
  const pts = starOutline(R, r, tipRound, notchRound, n);
  const f = (p) => (cx + p[0]).toFixed(2) + ' ' + (cy - p[1]).toFixed(2);
  let d = 'M' + f(pts[0].b);
  for (let i = 1; i <= pts.length; i++) {
    const p = pts[i % pts.length];
    d += 'L' + f(p.a) + 'Q' + f(p.c) + ' ' + f(p.b);
  }
  return d + 'Z';
}
