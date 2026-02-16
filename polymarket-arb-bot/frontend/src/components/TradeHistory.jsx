import React, { useState } from 'react'

const fmt = (v) => '$' + Math.abs(v || 0).toFixed(2)
const fmtPnl = (v) => (v >= 0 ? '+' : '-') + fmt(v)

export default function TradeHistory({ results, fills }) {
  const contracts = results || []
  if (contracts.length === 0) return null

  // Group fills by market_slug
  const fillsBySlug = {}
  ;(fills || []).forEach(f => {
    const slug = f.market_slug
    if (!fillsBySlug[slug]) fillsBySlug[slug] = []
    fillsBySlug[slug].push(f)
  })

  return (
    <div className="bg-white/[0.03] border border-white/[0.04] rounded-lg">
      <div className="px-4 py-3 border-b border-white/[0.04]">
        <h2 className="text-[10px] font-medium text-white/30 uppercase tracking-widest">Trade History</h2>
      </div>
      <div className="divide-y divide-white/[0.03] max-h-[500px] overflow-y-auto">
        {contracts.map((c, i) => (
          <ContractRow key={i} contract={c} fills={fillsBySlug[c.market_slug] || []} />
        ))}
      </div>
    </div>
  )
}

function ContractRow({ contract, fills }) {
  const [expanded, setExpanded] = useState(false)
  const c = contract
  const profit = c.profit || 0
  const isWin = profit > 0
  const asset = (c.asset || '?').toUpperCase()
  const outcome = (c.outcome || '?').toUpperCase()
  const tradeType = c.trade_type === 'pure_arb' ? 'ARB' : 'ASYM'
  const typeColor = c.trade_type === 'pure_arb' ? 'text-sky-400/70 bg-sky-500/10 border-sky-500/10' : 'text-violet-400/70 bg-violet-500/10 border-violet-500/10'

  return (
    <div>
      <button
        onClick={() => setExpanded(!expanded)}
        className="w-full px-4 py-2.5 flex items-center justify-between hover:bg-white/[0.02] transition-colors text-left"
      >
        <div className="flex items-center gap-2">
          <span className={`w-1 h-4 rounded-full ${isWin ? 'bg-emerald-500/50' : 'bg-red-500/50'}`} />
          <span className="text-xs font-semibold text-white/80">{asset}</span>
          <span className={`text-[9px] font-medium px-1.5 py-0.5 rounded border ${typeColor}`}>{tradeType}</span>
          <span className="text-[10px] text-white/20">{outcome}</span>
        </div>
        <div className="flex items-center gap-3">
          <span className={`text-xs font-semibold ${isWin ? 'text-emerald-400/80' : 'text-red-400/80'}`}>
            {fmtPnl(profit)}
          </span>
          <svg
            className={`w-3 h-3 text-white/20 transition-transform ${expanded ? 'rotate-180' : ''}`}
            fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}
          >
            <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
          </svg>
        </div>
      </button>

      {expanded && (
        <div className="px-4 pb-3 space-y-2">
          {/* Contract summary */}
          <div className="grid grid-cols-3 gap-2 text-[10px] text-white/30 bg-white/[0.02] rounded p-2">
            <div>
              <span className="block text-white/15">Invested</span>
              <span className="text-white/50">{fmt(c.invested)}</span>
            </div>
            <div>
              <span className="block text-white/15">Payout</span>
              <span className="text-white/50">{fmt(c.payout)}</span>
            </div>
            <div>
              <span className="block text-white/15">Fees</span>
              <span className="text-white/50">{fmt(c.fees_paid)}</span>
            </div>
          </div>

          {/* Position breakdown */}
          <div className="text-[10px] text-white/30 space-y-0.5 px-1">
            {(c.yes_shares || 0) > 0 && (
              <div className="flex justify-between">
                <span>YES: {c.yes_shares} shares</span>
                <span>{fmt(c.yes_cost)}</span>
              </div>
            )}
            {(c.no_shares || 0) > 0 && (
              <div className="flex justify-between">
                <span>NO: {c.no_shares} shares</span>
                <span>{fmt(c.no_cost)}</span>
              </div>
            )}
          </div>

          {/* Fills for this contract */}
          {fills.length > 0 && (
            <div className="space-y-0.5">
              <p className="text-[9px] text-white/15 uppercase tracking-wider px-1">Fills</p>
              {fills.map((f, i) => {
                const time = new Date((f.timestamp || 0) * 1000).toLocaleTimeString()
                const action = (f.action || 'buy').toUpperCase()
                return (
                  <div key={i} className="flex justify-between text-[10px] text-white/25 px-1">
                    <span>
                      <span className={f.action === 'sell' ? 'text-red-400/50' : 'text-white/40'}>{action}</span>
                      {' '}{f.size?.toFixed?.(1) || f.size} {(f.side || '').toUpperCase()} @ ${(f.price || 0).toFixed(3)}
                    </span>
                    <span>{time}</span>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
