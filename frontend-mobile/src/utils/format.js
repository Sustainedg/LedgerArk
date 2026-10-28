// AI生成
/* 格式化纯函数 */
export const fmtDate = d => {
  const x = new Date(d)
  if (isNaN(x)) return d
  return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}`
}

export const fmtMD = d => {
  const x = new Date(d)
  if (isNaN(x)) return d
  return `${x.getMonth() + 1}月${x.getDate()}日`
}

export const todayStr = () => fmtDate(new Date())

export function fmtMoney(amt, code, currencies, showSign) {
  const c = (currencies || []).find(x => x.code === code) || { code, symbol: code }
  const v = Math.abs(Number(amt) || 0).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  const sign = amt < 0 ? '-' : (showSign && amt > 0 ? '+' : '')
  return `${sign}${c.symbol}${v}`
}

export function fmtBase(amt, baseCurrency, currencies, opts = {}) {
  return fmtMoney(amt, baseCurrency || 'CNY', currencies, opts.sign)
}

export const accountTypeLabel = a => {
  const types = { asset: '资产', liability: '负债', income: '收入', expense: '支出', equity: '权益' }
  return types[a?.type] || a?.type || ''
}

/** 资产/负债类账户 nature — 只展示这些，排除收支分类和权益 */
export const WORTH_NATURES = ['asset', 'liability']

/** 判断是否为应显示的资金账户 */
export function isDisplayableAccount(a) {
  return !a.isSystem && !a.archived
    && WORTH_NATURES.includes(a.nature)
    && !a.hasChildren
    && !(a.metaData || {}).holding
    && !(a.metaData || {}).contra
}