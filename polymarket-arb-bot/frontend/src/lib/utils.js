export function formatMoney(val) {
  if (val === null || val === undefined) return '$0.00'
  return '$' + Math.abs(val).toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
}

export function formatPnl(val) {
  if (val === null || val === undefined) return '$0.00'
  const sign = val >= 0 ? '+' : '-'
  return sign + '$' + Math.abs(val).toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
}

export function formatPrice(val) {
  if (val === null || val === undefined) return '—'
  return '$' + val.toFixed(4)
}

export function formatTime(seconds) {
  if (!seconds || seconds <= 0) return 'Expired'
  const m = Math.floor(seconds / 60)
  const s = Math.round(seconds % 60)
  if (m > 0) return `${m}m ${s.toString().padStart(2, '0')}s`
  return `${s}s`
}
