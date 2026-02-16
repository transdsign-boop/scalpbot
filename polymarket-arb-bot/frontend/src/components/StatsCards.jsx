import React from 'react'

const fmt = (v) => '$' + Math.abs(v || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const fmtPnl = (v) => (v >= 0 ? '+' : '-') + fmt(v)

export default function StatsCards({ state, accountValue, totalPnl }) {
  const results = state.recent_results || []
  const wins = results.filter(r => (r.profit || 0) > 0).length

  return (
    <div className="grid grid-cols-4 gap-3">
      <Card label="Account" value={fmt(accountValue)} sub={`Cash ${fmt(state.balance)}`} />
      <Card
        label="P&L"
        value={fmtPnl(totalPnl)}
        valueColor={totalPnl >= 0 ? 'text-emerald-400' : 'text-red-400'}
        sub={`Fees ${fmt(state.total_fees)}`}
      />
      <Card
        label="Win Rate"
        value={results.length > 0 ? `${Math.round(wins / results.length * 100)}%` : '--'}
        sub={`${wins}W ${results.length - wins}L of ${results.length}`}
      />
      <Card
        label="Activity"
        value={state.arb_detections || 0}
        sub={`${(state.scan_count || 0).toLocaleString()} scans`}
      />
    </div>
  )
}

function Card({ label, value, valueColor, sub }) {
  return (
    <div className="bg-white/[0.03] border border-white/[0.04] rounded-lg px-4 py-3">
      <p className="text-[10px] font-medium text-white/30 uppercase tracking-widest">{label}</p>
      <p className={`text-xl font-semibold mt-0.5 ${valueColor || 'text-white/90'}`}>{value}</p>
      {sub && <p className="text-[11px] text-white/25 mt-1">{sub}</p>}
    </div>
  )
}
