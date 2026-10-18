/* ============================================================
 * 模态表单共用脚手架 —— 15+ 个表单重复的 footer / save-handler 收拢。
 * ------------------------------------------------------------
 * 典型用法：
 *   footer: formFooter('gp-save', g ? delBtn('gp-del', '删除分组') : ''),
 *   onMount() {
 *     $('#gp-save').addEventListener('click', () =>
 *       handleSave({
 *         existing: g, create: v => API.createGroup(v), update: (id, v) => API.updateGroup(id, v),
 *         payload: { name: ..., ... },
 *       })
 *     );
 *   }
 * ============================================================ */
import { closeModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';

/** 标准表单底栏：``[extra] <spacer> 取消 保存``。
 *  ``saveId`` 是保存按钮的 id；``extra`` 是左侧额外按钮（如删除）的 HTML。 */
export function formFooter(saveId, extra = '') {
  return `${extra}<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="${saveId}">保存</button>`;
}

/** 危险按钮（删除等）—— 与 ``formFooter`` 的 ``extra`` 配合使用。 */
export function delBtn(id, label = '删除') {
  return `<button class="btn danger" id="${id}">${label}</button>`;
}

/** 保存处理器：create-or-update → closeModal → reload → toast。
 *
 *  ``existing``  有值 ⇒ 调 ``update(existing.id, payload)``，否则调 ``create(payload)``。
 *  ``payload``   可以是对象或返回对象的函数（需要读取表单字段时用函数）。
 *  ``successMsg`` 不传则自动 ``existing ? '已更新' : '已新增'``。
 *  ``onSaved``   保存成功后的额外回调（在 reload 之后）。 */
export async function handleSave({ existing, create, update, payload, successMsg, onSaved }) {
  const v = typeof payload === 'function' ? payload() : payload;
  try {
    if (existing) await update(existing.id, v);
    else await create(v);
    closeModal();
    await reload();
    toast(successMsg || (existing ? '已更新' : '已新增'), 'success');
    if (onSaved) await onSaved();
  } catch (err) { handleError(err); }
}

/** 删除处理器：confirm → delete → closeModal → reload → toast。
 *  与 ``handleSave`` 对称，给表单内的删除按钮用。 */
export async function handleDelete({ doDelete, confirmMsg = '确定删除？', successMsg = '已删除', onDeleted }) {
  if (!confirm(confirmMsg)) return;
  try {
    await doDelete();
    closeModal();
    await reload();
    toast(successMsg, 'success');
    if (onDeleted) await onDeleted();
  } catch (err) { handleError(err); }
}
