import React from 'react'
import { formatPrice } from '../lib/utils'

function MarketCard({ market, position }) {
  const combined = market.combined_cost
  const isArb = market.arb_opportunity
  const asset = (market.asset || '').toUpperCase()
  const hasPosition = position && ((position.yes_shares || 0) > 0 || (position.no_shares || 0) > 0)
  const yes = hasPosition ? (position.yes_shares || 0) : 0
  const no = hasPosition ? (position.no_shares || 0) : 0
  const matched = yes > 0 && no > 0 && Math.abs(yes - no) < 1

  return (
    <div className={`bg-[#0d0d14] rounded-xl border p-4 transition-all ${
      hasPosition
        ? 'border-blue-500/30 shadow-[0_0_15px_rgba(59,130,246,0.08)]'
        : isArb
          ? 'border-emerald-500/30 shadow-[0_0_15px_rgba(16,185,129,0.08)]'
          : 'border-white/[0.04]'
    }`}>
      <div className="flex items-center justify-between mb-3">
        <span className="text-sm font-semibold text-white/80">{asset}</span>
        <div className="flex items-center gap-1.5">
          {hasPosition && (
            <span className="px-1.5 py-0.5 rounded text-[9px] font-bold bg-blue-500/15 text-blue-400 uppercase tracking-wider">
              Filled
            </span>
          )}
          {isArb && (
            <span className="px-1.5 py-0.5 rounded text-[9px] font-bold bg-emerald-500/15 text-emerald-400 uppercase tracking-wider">
              Arb
            </span>
          )}
        </div>
      </div>

      <div className="text-xl font-semibold tabular-nums mb-3 text-white/90">
        {combined != null ? `$${combined.toFixed(4)}` : '—'}
      </div>

      <div className="grid grid-cols-2 gap-2 text-xs">
        <div>
          <div className="text-[9px] text-white/20 uppercase">YES Ask</div>
          <div className="text-white/50 tabular-nums">{formatPrice(market.yes_ask)}</div>
        </div>
        <div>
          <div className="text-[9px] text-white/20 uppercase">NO Ask</div>
          <div className="text-white/50 tabular-nums">{formatPrice(market.no_ask)}</div>
        </div>
      </div>

      {hasPosition && (
        <div className="mt-3 pt-2.5 border-t border-white/[0.04]">
          <div className="grid grid-cols-2 gap-2 text-xs">
            <div>
              <div className="text-[9px] text-blue-400/40 uppercase">YES</div>
              <div className="text-blue-300/60 tabular-nums">{yes}</div>
            </div>
            <div>
              <div className="text-[9px] text-blue-400/40 uppercase">NO</div>
              <div className="text-blue-300/60 tabular-nums">{no}</div>
            </div>
          </div>
          <div className="mt-1.5 text-[9px] tabular-nums text-white/20">
            {matched ? 'Paired' : 'Lopsided'} · ${(position.total_invested || 0).toFixed(2)} invested
          </div>
        </div>
      )}
    </div>
  )
}

export default function MarketsGrid({ markets, positions }) {
  const marketList = Object.values(markets || {})
  const posMap = positions || {}

  if (marketList.length === 0) {
    return (
      <div className="bg-[#0d0d14] rounded-xl border border-white/[0.04] p-6 text-center text-xs text-white/20">
        No active markets
      </div>
    )
  }

  return (
    <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
      {marketList.map((m) => (
        <MarketCard key={m.slug} market={m} position={posMap[m.slug]} />
      ))}
    </div>
  )
}
