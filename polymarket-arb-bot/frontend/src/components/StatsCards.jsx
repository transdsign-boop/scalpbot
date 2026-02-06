import React from 'react'
import { formatMoney, formatPnl } from '../lib/utils'

export default function StatsCards({ state }) {
  const positions = state.positions || {}
  const results = state.recent_results || []
  const asymStates = state.asymmetric_states || {}

  // Compute realized P&L
  const realizedPnl = results.reduce((sum, r) => sum + (r.profit || 0), 0)

  // Compute unrealized P&L + invested from open positions
  let unrealized = 0
  let invested = 0
  for (const slug in positions) {
    const pos = positions[slug]
    invested += pos.total_invested || 0
    if (pos.yes_shares > 0 && pos.no_shares > 0) {
      const pairs = Math.min(pos.yes_shares, pos.no_shares)
      unrealized += pairs * 1.0 - pos.total_invested
    }
  }

  const totalPnl = realizedPnl + unrealized

  // Win rate
  const wins = results.filter(r => (r.profit || 0) > 0).length
  const winRate = results.length > 0 ? Math.round((wins / results.length) * 100) : 0

  const cards = [
    {
      label: 'Total P&L',
      value: formatPnl(totalPnl),
      valueColor: totalPnl > 0 ? 'text-green-400' : totalPnl < 0 ? 'text-red-400' : 'text-slate-100',
      bg: totalPnl > 0 ? 'ring-1 ring-green-500/30 bg-green-500/5' : totalPnl < 0 ? 'ring-1 ring-red-500/30 bg-red-500/5' : '',
      subs: [
        { label: 'Realized', value: formatPnl(realizedPnl) },
        { label: 'Open', value: formatPnl(unrealized) },
      ],
    },
    {
      label: 'Cash Balance',
      value: formatMoney(state.balance),
      subs: [
        { label: 'Invested', value: formatMoney(invested) },
      ],
    },
    {
      label: 'Win Rate',
      value: `${winRate}%`,
      subs: [
        { label: 'Fees', value: formatMoney(state.total_fees) },
        { label: `${wins}W / ${results.length - wins}L`, value: '' },
      ],
    },
    {
      label: 'Scans',
      value: (state.scan_count || 0).toLocaleString(),
      subs: [
        { label: 'Arbs found', value: (state.arb_detections || 0).toLocaleString() },
        { label: 'Asym active', value: Object.keys(asymStates).length.toString() },
      ],
    },
  ]

  return (
    <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
      {cards.map((card) => (
        <div
          key={card.label}
          className={`bg-slate-800 rounded-lg p-4 ${card.bg || ''}`}
        >
          <p className="text-xs font-medium text-slate-400 uppercase tracking-wider mb-1">{card.label}</p>
          <p className={`text-2xl font-bold ${card.valueColor || 'text-slate-100'}`}>
            {card.value}
          </p>
          {card.subs && (
            <div className="mt-2 space-y-0.5">
              {card.subs.map((sub, i) => (
                <div key={i} className="flex justify-between text-xs text-slate-400">
                  <span>{sub.label}</span>
                  <span className="text-slate-300">{sub.value}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      ))}
    </div>
  )
}
