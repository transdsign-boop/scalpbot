import React from 'react'

const fmt = (v) => '$' + Math.abs(v || 0).toFixed(2)

export default function Positions({ positions }) {
  const list = Object.entries(positions || {})
  if (list.length === 0) return null

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
      {list.map(([slug, pos]) => {
        const yes = pos.yes_shares || 0
        const no = pos.no_shares || 0
        const pairs = Math.min(yes, no)
        const isArb = pairs >= 1 && Math.abs(yes - no) < Math.max(pairs * 0.5, 2)
        const combined = (pos.yes_avg_cost || 0) + (pos.no_avg_cost || 0)
        const payout = pairs * 1.0
        const asset = (pos.asset || slug.split('-')[0]).toUpperCase()
        const excessYes = yes - pairs
        const excessNo = no - pairs

        return (
          <div key={slug} className="bg-white/[0.03] border border-white/[0.04] rounded-lg p-4">
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2">
                <span className="text-sm font-semibold text-white/90">{asset}</span>
                {isArb ? (
                  <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-400/80 border border-emerald-500/10">
                    ARB
                  </span>
                ) : (
                  <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-amber-500/10 text-amber-400/80 border border-amber-500/10">
                    PARTIAL
                  </span>
                )}
              </div>
              {pairs > 0 && (
                <span className="text-xs text-white/40">{fmt(payout)} payout</span>
              )}
            </div>

            {/* Bar visualization */}
            <div className="space-y-1.5">
              <ShareBar label="YES" shares={yes} cost={pos.yes_avg_cost || 0} />
              <ShareBar label="NO" shares={no} cost={pos.no_avg_cost || 0} />
            </div>

            <div className="mt-3 pt-2 border-t border-white/[0.04] flex justify-between text-[11px] text-white/30">
              <span>{pairs.toFixed(0)} paired</span>
              {combined > 0 && <span>combined ${combined.toFixed(3)}</span>}
              {(excessYes >= 1 || excessNo >= 1) && (
                <span className="text-amber-400/50">
                  {excessYes >= 1 ? `${excessYes.toFixed(0)} YES` : `${excessNo.toFixed(0)} NO`} exposed
                </span>
              )}
            </div>
          </div>
        )
      })}
    </div>
  )
}

function ShareBar({ label, shares, cost }) {
  const maxWidth = 100
  const width = Math.min(shares / 20 * maxWidth, maxWidth) // scale 0-20 shares to 0-100%
  const isYes = label === 'YES'

  return (
    <div className="flex items-center gap-2 text-[11px]">
      <span className={`w-6 text-right font-medium ${isYes ? 'text-white/50' : 'text-white/50'}`}>{label}</span>
      <div className="flex-1 h-4 bg-white/[0.03] rounded overflow-hidden relative">
        <div
          className={`h-full rounded ${isYes ? 'bg-white/[0.08]' : 'bg-white/[0.06]'}`}
          style={{ width: `${Math.max(width, shares > 0 ? 3 : 0)}%` }}
        />
        {shares > 0 && (
          <span className="absolute inset-0 flex items-center px-2 text-[10px] text-white/40">
            {shares.toFixed(1)} @ ${cost.toFixed(2)}
          </span>
        )}
      </div>
    </div>
  )
}
