import React from 'react'

export default function MarketsBar({ markets }) {
  const list = Object.values(markets || {})
  list.sort((a, b) => (a.asset || '').localeCompare(b.asset || ''))
  const now = Date.now() / 1000

  if (list.length === 0) {
    return (
      <div className="bg-white/[0.03] border border-white/[0.04] rounded-lg px-4 py-3">
        <p className="text-xs text-white/20">Waiting for markets...</p>
      </div>
    )
  }

  return (
    <div className="flex gap-2 overflow-x-auto pb-1">
      {list.map(m => {
        const remaining = m.end_time ? Math.max(0, Math.round(m.end_time - now)) : 0
        const mins = Math.floor(remaining / 60)
        const secs = remaining % 60
        const timeStr = remaining <= 0 ? 'Expired' : `${mins}:${secs.toString().padStart(2, '0')}`
        const combined = m.combined_cost || 0
        const isArb = combined > 0 && combined < 0.97
        const urgent = remaining < 30 && remaining > 0

        return (
          <div
            key={m.slug}
            className={`flex-shrink-0 bg-white/[0.03] border rounded-lg px-3 py-2 min-w-[140px] ${
              isArb ? 'border-emerald-500/20' : 'border-white/[0.04]'
            }`}
          >
            <div className="flex items-center justify-between mb-1">
              <span className="text-xs font-semibold text-white/80">{(m.asset || '').toUpperCase()}</span>
              <span className={`text-[10px] font-mono ${urgent ? 'text-red-400' : 'text-white/25'}`}>{timeStr}</span>
            </div>
            <div className="flex items-center justify-between text-[11px]">
              <span className="text-white/30">${combined.toFixed(3)}</span>
              {isArb && (
                <span className="text-[9px] font-medium px-1 py-0.5 rounded bg-emerald-500/10 text-emerald-400/70">
                  ARB
                </span>
              )}
            </div>
          </div>
        )
      })}
    </div>
  )
}
