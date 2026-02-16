import React from 'react'
import { formatMoney, formatPrice } from '../lib/utils'

export default function OpenPositions({ positions }) {
  const posList = Object.entries(positions || {})
  if (posList.length === 0) return null

  return (
    <div className="bg-[#0d0d14] rounded-xl border border-white/[0.04]">
      <div className="px-4 py-2.5 border-b border-white/[0.04]">
        <h3 className="text-xs font-semibold text-white/50">Open Positions</h3>
      </div>
      <div className="divide-y divide-white/[0.03]">
        {posList.map(([slug, pos]) => {
          const pairs = Math.min(pos.yes_shares || 0, pos.no_shares || 0)
          const invested = pos.total_invested || 0
          return (
            <div key={slug} className="px-4 py-2.5 flex items-center gap-4 text-xs">
              <span className="text-white/70 font-medium w-10 uppercase">{pos.asset || slug.split('-')[0]}</span>
              <div className="flex-1 flex items-center gap-3">
                <span className="text-white/40">
                  YES: <span className="text-white/60 tabular-nums">{Math.round(pos.yes_shares || 0)}</span>
                  <span className="text-white/20 mx-1">@</span>
                  <span className="tabular-nums">{formatPrice(pos.yes_avg_cost)}</span>
                </span>
                <span className="text-white/40">
                  NO: <span className="text-white/60 tabular-nums">{Math.round(pos.no_shares || 0)}</span>
                  <span className="text-white/20 mx-1">@</span>
                  <span className="tabular-nums">{formatPrice(pos.no_avg_cost)}</span>
                </span>
              </div>
              <div className="text-right">
                <div className="text-white/40">
                  <span className="text-[9px] text-white/20 mr-1">PAIRS</span>
                  <span className="text-white/60 tabular-nums">{Math.round(pairs)}</span>
                </div>
                <div className="text-[10px] text-white/20 tabular-nums">{formatMoney(invested)} locked</div>
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
