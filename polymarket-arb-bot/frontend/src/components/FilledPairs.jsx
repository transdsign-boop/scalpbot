import React from 'react'

export default function FilledPairs({ results }) {
  const items = results || []

  return (
    <div className="bg-[#0d0d14] rounded-xl border border-white/[0.04] flex flex-col h-full">
      <div className="px-4 py-2.5 border-b border-white/[0.04] flex items-center justify-between">
        <h3 className="text-xs font-semibold text-white/50">Filled Pairs</h3>
        <span className="text-[10px] text-white/20 tabular-nums">{items.length}</span>
      </div>
      <div className="flex-1 overflow-y-auto max-h-64">
        {items.length === 0 ? (
          <div className="px-4 py-6 text-center text-[11px] text-white/15">No settled trades</div>
        ) : (
          <table className="w-full text-[11px]">
            <thead>
              <tr className="text-white/20 text-[9px] uppercase tracking-wider">
                <th className="px-4 py-1.5 text-left font-medium">Asset</th>
                <th className="px-2 py-1.5 text-center font-medium">Pair</th>
                <th className="px-2 py-1.5 text-right font-medium">Cost</th>
                <th className="px-2 py-1.5 text-right font-medium">Redemption</th>
                <th className="px-4 py-1.5 text-right font-medium">Profit</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.02]">
              {items.map((r, i) => {
                const yes = r.yes_shares || 0
                const no = r.no_shares || 0
                const matched = yes > 0 && no > 0 && Math.abs(yes - no) < 1
                const profitColor = r.profit > 0 ? 'text-emerald-400/70' : r.profit < 0 ? 'text-red-400/70' : 'text-white/30'

                return (
                  <tr key={i} className="text-white/40">
                    <td className="px-4 py-1.5 text-white/60 font-medium uppercase">{r.asset}</td>
                    <td className="px-2 py-1.5 text-center tabular-nums">
                      <span className={matched ? 'text-emerald-400/50' : 'text-amber-400/50'}>
                        {yes}/{no}
                      </span>
                      <span className="ml-1 text-[9px] text-white/15">{matched ? 'filled' : 'missed'}</span>
                    </td>
                    <td className="px-2 py-1.5 text-right tabular-nums">${r.invested.toFixed(2)}</td>
                    <td className="px-2 py-1.5 text-right tabular-nums">${r.payout.toFixed(2)}</td>
                    <td className={`px-4 py-1.5 text-right tabular-nums font-medium ${profitColor}`}>
                      {r.profit >= 0 ? '+' : '-'}${Math.abs(r.profit).toFixed(4)}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
