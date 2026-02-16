import React from 'react'
import { formatMoney } from '../lib/utils'

export default function TradeLog({ fills, results }) {
  // Merge fills and results
  const entries = []
  if (fills) fills.forEach(f => entries.push({ type: 'fill', ...f }))
  if (results) results.forEach(r => entries.push({ type: 'result', ...r }))

  // Sort by timestamp descending
  entries.sort((a, b) => (b.timestamp || 0) - (a.timestamp || 0))
  const display = entries.slice(0, 50)

  return (
    <div className="bg-slate-800 rounded-lg">
      <div className="px-4 py-3 border-b border-slate-700/50">
        <h2 className="text-sm font-semibold text-slate-300 uppercase tracking-wider">
          Recent Fills
          {display.length > 0 && (
            <span className="ml-2 text-xs font-normal text-slate-500">({display.length})</span>
          )}
        </h2>
      </div>

      {display.length === 0 ? (
        <div className="p-6 text-center text-slate-500 text-sm">
          No activity yet
        </div>
      ) : (
        <div className="divide-y divide-slate-700/30 max-h-96 overflow-y-auto">
          {display.map((entry, i) => {
            if (entry.type === 'result') return <ResultEntry key={`r-${i}`} r={entry} />
            return <FillEntry key={`f-${i}`} f={entry} />
          })}
        </div>
      )}
    </div>
  )
}

function ResultEntry({ r }) {
  const time = new Date((r.timestamp || 0) * 1000).toLocaleTimeString()
  const profit = r.profit || (r.payout - r.invested)
  const isWin = profit > 0
  const borderColor = isWin ? 'border-l-green-400' : 'border-l-red-400'
  const profitColor = isWin ? 'text-green-400' : 'text-red-400'
  const tradeType = r.trade_type || 'unknown'
  const isArb = tradeType === 'pure_arb'

  return (
    <div className={`px-4 py-2.5 border-l-2 ${borderColor}`}>
      <div className="flex justify-between items-start">
        <div>
          <div className="flex items-center gap-2 mb-0.5">
            <span className={`text-xs font-semibold ${profitColor}`}>SETTLED</span>
            <span className="font-semibold text-sm">{(r.asset || '').toUpperCase()}</span>
            <span className="text-xs px-1.5 py-0.5 rounded bg-slate-700 text-slate-300">
              {(r.outcome || '').toUpperCase()}
            </span>
            <span className={`text-xs px-1.5 py-0.5 rounded ${isArb ? 'bg-blue-500/20 text-blue-400' : 'bg-purple-500/20 text-purple-400'}`}>
              {isArb ? 'ARB' : 'ASYM'}
            </span>
          </div>
          <div className="text-xs text-slate-500">
            {time} | Invested {formatMoney(r.invested)} → Payout {formatMoney(r.payout)}
          </div>
        </div>
        <div className="text-right">
          <div className={`font-semibold text-sm ${profitColor}`}>
            {profit >= 0 ? '+' : '-'}${Math.abs(profit).toFixed(2)}
          </div>
          <div className="text-xs text-slate-500">Fee: {formatMoney(r.fees_paid)}</div>
        </div>
      </div>
    </div>
  )
}

function FillEntry({ f }) {
  const time = new Date((f.timestamp || 0) * 1000).toLocaleTimeString()
  const sideColor = f.side === 'yes' ? 'text-green-400' : 'text-red-400'
  const sideLabel = (f.side || '').toUpperCase()

  return (
    <div className="px-4 py-2.5">
      <div className="flex justify-between items-start">
        <div>
          <div className="flex items-center gap-2 mb-0.5">
            <span className={`text-xs font-semibold ${sideColor}`}>{sideLabel}</span>
            <span className="font-semibold text-sm">{(f.asset || '').toUpperCase()}</span>
          </div>
          <div className="text-xs text-slate-500">
            {time} | {f.size} shares @ ${(f.price || 0).toFixed(4)}
          </div>
        </div>
        <div className="text-right">
          <div className="text-sm text-slate-200">{formatMoney(f.cost)}</div>
          <div className="text-xs text-slate-500">Fee: {formatMoney(f.fee)}</div>
        </div>
      </div>
    </div>
  )
}
