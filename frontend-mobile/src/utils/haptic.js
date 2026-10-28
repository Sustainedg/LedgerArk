// AI生成
/* 触感反馈 —— Web 端只有 Vibration API：Android Chrome 支持，iOS Safari 不支持。
 *
 * 返回「是否真的震了」：只有真调用了 vibrate 才为 true，调用方可据此决定要不要补一个
 * 视觉回弹兜底。任何异常（无振动器 / 非安全上下文 / 权限策略）都静默吞掉，
 * 绝不让「反馈失败」变成交互报错。
 */
export function haptic(pattern = 10) {
  try {
    if (typeof navigator !== 'undefined' && typeof navigator.vibrate === 'function') {
      return navigator.vibrate(pattern) === true
    }
  } catch { /* 忽略：设备/浏览器不支持 */ }
  return false
}
