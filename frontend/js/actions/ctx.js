/* ============================================================
 * 动作分片的共享上下文。
 *
 * 以前 108 个动作是一张平铺在 `actions.js` 里的大对象字面量，加一个动作要
 * 往下翻 700 行、还得担心撞上别人的键。现在按域拆成 `actions/<域>.js`，
 * 每个分片导出一个工厂函数，签名统一为 `build<域>Actions(ctx)`。
 *
 * 为什么用「传 ctx」而不是各分片自己 import：
 *   `act` / `id` / `guard` / `wallpaperPatch` 都是**本次点击**才有的值 ——
 *   `act` 是 DOM 元素（handler 要读它的 dataset、还要在测试中把它禁用/改文案），
 *   `guard` 是本次点击的错误边界。做成模块级变量就变成全局可变状态，
 *   那正是 `core/store.js` 要收口的东西，不该在动作层再开一个。
 *
 * `a`（动作名本身）也一并传下去：回收站的 `_h1` / `_h2` 要靠它区分
 * 「单条」与「批量」（`a === 'trash-restore'`）。
 * ============================================================ */

/**
 * 某性质的根科目 id：分类树的「添加顶层」要挂到它下面。
 * 根科目由后端标记 `metaData.root`，前端据此定位，不硬编码五个根 id。
 *
 * @param {import('../core/store.js').DB} db
 * @param {string} nature `income` | `expense`
 * @returns {string} 根科目 id，找不到时是空串
 */
export function rootIdOfNature(db, nature) {
  return (db.accounts.find(a => a.nature === nature && (a.metaData || {}).root) || {}).id || '';
}

/**
 * 极简 CSV 解析（导入流水用）。
 *
 * 只处理「无引号、无转义」的那种表格 —— 流水导出的 CSV 由本项目自己生成，
 * 不含带逗号的字段。真要支持带引号字段，得换 PapaParse 那类库。
 *
 * @param {string} text
 * @returns {object[]} 首行是表头，其余每行一个对象；不足两行时返回空数组
 */
export function parseCsv(text) {
  const lines = text.split(/\r?\n/).filter(l => l.trim());
  if (lines.length < 2) return [];
  const headers = lines[0].split(',').map(h => h.trim());
  return lines.slice(1).map(line => {
    const values = line.split(',').map(v => v.trim());
    const obj = {};
    headers.forEach((h, i) => {
      obj[h] = values[i] || '';
    });
    return obj;
  });
}