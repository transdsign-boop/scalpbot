import React from 'react'
import { formatMoney, formatPnl } from '../lib/utils'

export default function ContractHistory({ results }) {
  const contracts = results || []

  const totalProfit = contracts.reduce((sum, c) => sum + (c.profit || 0), 0)
  const totalInvested = contracts.reduce((sum, c) => sum + (c.invested || 0), 0)
  const totalFees = contracts.reduce((sum, c) => sum + (c.fees_paid || 0), 0)
  const wins = contracts.filter(c => (c.profit || 0) > 0).length
  const losses = contracts.length - wins
  const profitColor = totalProfit >= 0 ? 'text-green-400' : 'text-red-400'
  const ringColor = totalProfit >= 0 ? 'ring-green-500/20 bg-green-500/5' : 'ring-red-500/20 bg-red-500/5'

  return (
    <div className="bg-slate-800 rounded-lg">
      <div className="px-4 py-3 border-b border-slate-700/50">
        <h2 className="text-sm font-semibold text-slate-300 uppercase tracking-wider">
          Contract History
          {contracts.length > 0 && (
            <span className="ml-2 text-xs font-normal text-slate-500">({contracts.length})</span>
          )}
        </h2>
      </div>

      {contracts.length === 0 ? (
        <div className="p-6 text-center text-slate-500 text-sm">
          No settled contracts yet
        </div>
      ) : (
        <div className="p-4 space-y-3">
          {/* Summary */}
          <div className={`rounded-md p-3 ring-1 ${ringColor}`}>
            <div className="flex justify-between text-xs text-slate-400">
              <span>Contracts Settled</span>
              <span className="text-slate-300">{contracts.length} ({wins}W / {losses}L)</span>
            </div>
            <div className="flex justify-between text-xs text-slate-400 mt-0.5">
              <span>Total Invested</span>
              <span className="text-slate-300">{formatMoney(totalInvested)}</span>
            </div>
            <div className="flex justify-between text-xs text-slate-400 mt-0.5">
              <span>Total Fees</span>
              <span className="text-slate-300">{formatMoney(totalFees)}</span>
            </div>
            <div className={`flex justify-between text-sm font-semibold ${profitColor} mt-1.5 pt-1.5 border-t border-slate-700/30`}>
              <span>Realized P&L</span>
              <span>{formatPnl(totalProfit)}</span>
            </div>
          </div>

          {/* Individual contracts */}
          <div className="max-h-80 overflow-y-auto space-y-2">
            {contracts.map((c, i) => {
              const profit = c.profit || 0
              const isWin = profit > 0
              const borderColor = isWin ? 'border-l-green-400' : 'border-l-red-400'
              const pColor = isWin ? 'text-green-400' : 'text-red-400'
              const asset = (c.asset || '?').toUpperCase()
              const outcome = (c.outcome || '?').toUpperCase()
              const yesShares = c.yes_shares || 0
              const noShares = c.no_shares || 0
              const yesCost = c.yes_cost || 0
              const noCost = c.no_cost || 0
              const tradeType = c.trade_type || 'unknown'
              const isArb = tradeType === 'pure_arb'

              return (
                <div key={i} className={`rounded-md p-3 bg-slate-700/30 border-l-2 ${borderColor}`}>
                  <div className="flex justify-between items-center mb-1.5">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-sm">{asset}</span>
                      <span className="text-xs px-1.5 py-0.5 rounded bg-slate-700 text-slate-300">{outcome}</span>
                      <span className={`text-xs px-1.5 py-0.5 rounded ${isArb ? 'bg-blue-500/20 text-blue-400' : 'bg-purple-500/20 text-purple-400'}`}>
                        {isArb ? 'ARB' : 'ASYM'}
                      </span>
                    </div>
                    <span className={`font-semibold text-sm ${pColor}`}>{formatPnl(profit)}</span>
                  </div>
                  <div className="text-xs space-y-0.5 text-slate-400">
                    <div className="flex justify-between">
                      <span className="text-green-400">UP: {yesShares} @ ${yesShares > 0 ? (yesCost / yesShares).toFixed(4) : '—'}</span>
                      <span>{formatMoney(yesCost)}</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-red-400">DOWN: {noShares} @ ${noShares > 0 ? (noCost / noShares).toFixed(4) : '—'}</span>
                      <span>{formatMoney(noCost)}</span>
                    </div>
                    <div className="flex justify-between pt-1 mt-1 border-t border-slate-700/50">
                      <span>Invested: {formatMoney(c.invested)} | Fees: {formatMoney(c.fees_paid)}</span>
                      <span>Payout: {formatMoney(c.payout)}</span>
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      )}
    </div>
  )
}
