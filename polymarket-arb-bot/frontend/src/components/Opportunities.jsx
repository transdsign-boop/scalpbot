import React from 'react'
import { formatDatetime } from '../lib/utils'

export default function Opportunities({ opportunities }) {
  const items = opportunities || []

  return (
    <div className="bg-[#0d0d14] rounded-xl border border-white/[0.04] flex flex-col h-full">
      <div className="px-4 py-2.5 border-b border-white/[0.04] flex items-center justify-between">
        <h3 className="text-xs font-semibold text-white/50">Opportunities</h3>
        <span className="text-[10px] text-white/20 tabular-nums">{items.length}</span>
      </div>
      <div className="flex-1 overflow-y-auto max-h-64 divide-y divide-white/[0.02]">
        {items.length === 0 ? (
          <div className="px-4 py-6 text-center text-[11px] text-white/15">No opportunities detected yet</div>
        ) : (
          items.map((opp, i) => (
            <div key={i} className="px-4 py-2 flex items-center gap-3 text-[11px]">
              <span className="text-white/20 tabular-nums text-[10px] flex-shrink-0 w-[90px]">
                {formatDatetime(opp.timestamp)}
              </span>
              <span className="text-white/60 font-medium w-8 uppercase">{opp.asset}</span>
              <span className="text-white/40 tabular-nums">${opp.combined_cost?.toFixed(4)}</span>
              <span className="text-emerald-400/70 tabular-nums flex-1">+${opp.net_profit?.toFixed(4)}</span>
              <span className="text-emerald-400/50 tabular-nums text-[10px]">{opp.profit_pct?.toFixed(1)}%</span>
            </div>
          ))
        )}
      </div>
    </div>
  )
}
