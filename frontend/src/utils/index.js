import dayjs from 'dayjs'

/**
 * 格式化日期
 */
export function formatDate(date, format = 'YYYY-MM-DD HH:mm:ss') {
  return dayjs(date).format(format)
}

/**
 * 格式化金额
 */
export function formatMoney(value, decimals = 2) {
  if (typeof value !== 'number') return '0.00'
  return value.toLocaleString('zh-CN', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })
}

/**
 * 格式化百分比
 */
export function formatPercent(value, decimals = 2) {
  if (typeof value !== 'number') return '0.00%'
  return `${value >= 0 ? '+' : ''}${value.toFixed(decimals)}%`
}

/**
 * 防抖函数
 */
export function debounce(fn, delay = 300) {
  let timer = null
  return function (...args) {
    if (timer) clearTimeout(timer)
    timer = setTimeout(() => {
      fn.apply(this, args)
    }, delay)
  }
}

/**
 * 节流函数
 */
export function throttle(fn, delay = 300) {
  let last = 0
  return function (...args) {
    const now = Date.now()
    if (now - last >= delay) {
      last = now
      fn.apply(this, args)
    }
  }
}

/**
 * 深拷贝
 */
export function deepClone(obj) {
  if (obj === null || typeof obj !== 'object') return obj
  if (obj instanceof Date) return new Date(obj)
  if (obj instanceof Array) return obj.map(item => deepClone(item))
  if (typeof obj === 'object') {
    const copy = {}
    Object.keys(obj).forEach(key => {
      copy[key] = deepClone(obj[key])
    })
    return copy
  }
}

/**
 * 计算收益率
 */
export function calculateReturn(buyPrice, sellPrice, direction = 'long') {
  if (direction === 'long') {
    return ((sellPrice - buyPrice) / buyPrice) * 100
  }
  return ((buyPrice - sellPrice) / buyPrice) * 100
}

/**
 * 计算手续费
 */
export function calculateCommission(amount, rate = 0.0003) {
  const commission = amount * rate
  return Math.max(commission, 5) // 最低5元
}

/**
 * 计算印花税
 */
export function calculateStampDuty(amount, direction) {
  if (direction === 'sell') {
    return amount * 0.001 // 卖出时收取千分之一
  }
  return 0
}
