import React from 'react'
import { formatMoney, formatPnl } from '../lib/utils'

export default function Positions({ positions, asymmetricStates }) {
  const positionList = Object.entries(positions || {})

  const asymStates = asymmetricStates || {}

  // Summary
  let totalInvested = 0
  let totalPayout = 0
  let totalAtRisk = 0
  positionList.forEach(([slug, pos]) => {
    totalInvested += pos.total_invested || 0
    if (pos.yes_shares > 0 && pos.no_shares > 0) {
      totalPayout += Math.min(pos.yes_shares, pos.no_shares) * 1.0
    }
    // At-risk: one-sided positions from asymmetric strategy
    const asym = asymStates[slug]
    if (asym && asym.status === 'one_leg_held') {
      totalAtRisk += asym.first_leg_cost || 0
    }
  })
  const totalProfit = totalPayout - totalInvested

  return (
    <div className="bg-slate-800 rounded-lg">
      <div className="px-4 py-3 border-b border-slate-700/50">
        <h2 className="text-sm font-semibold text-slate-300 uppercase tracking-wider">
          Open Positions
          {positionList.length > 0 && (
            <span className="ml-2 text-xs font-normal text-slate-500">({positionList.length})</span>
          )}
        </h2>
      </div>

      {positionList.length === 0 ? (
        <div className="p-6 text-center text-slate-500 text-sm">
          No open positions
        </div>
      ) : (
        <div className="p-4 space-y-3">
          {/* Summary bar */}
          <div className="rounded-md p-3 bg-green-500/5 ring-1 ring-green-500/20">
            <div className="flex justify-between text-xs text-slate-400">
              <span>Invested</span>
              <span className="text-slate-300">{formatMoney(totalInvested)}</span>
            </div>
            <div className="flex justify-between text-xs text-slate-400 mt-0.5">
              <span>Guaranteed Payout</span>
              <span className="text-slate-300">{formatMoney(totalPayout)}</span>
            </div>
            {totalAtRisk > 0 && (
              <div className="flex justify-between text-xs text-yellow-400 mt-0.5">
                <span>At Risk (asym)</span>
                <span>{formatMoney(totalAtRisk)}</span>
              </div>
            )}
            <div className="flex justify-between text-sm font-semibold text-green-400 mt-1.5 pt-1.5 border-t border-green-500/20">
              <span>Locked-in Profit</span>
              <span>{formatPnl(totalProfit)}</span>
            </div>
          </div>

          {/* Individual positions */}
          {positionList.map(([slug, pos]) => {
            const pairs = Math.min(pos.yes_shares, pos.no_shares)
            const payout = pairs * 1.0
            const profit = payout - pos.total_invested
            const combined = pos.yes_avg_cost + pos.no_avg_cost
            const profitPct = pos.total_invested > 0 ? ((payout / pos.total_invested - 1) * 100).toFixed(1) : '0.0'
            const asym = asymStates[slug]
            const isOneSided = asym && asym.status === 'one_leg_held'

            return (
              <div key={slug} className="rounded-md p-3 bg-slate-700/30">
                <div className="flex justify-between items-center mb-2">
                  <span className="font-semibold text-sm">{(pos.asset || slug).toUpperCase()}</span>
                  {isOneSided ? (
                    <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-yellow-500/20 text-yellow-400 ring-1 ring-yellow-500/30">
                      At Risk: {formatMoney(asym.first_leg_cost || 0)}
                    </span>
                  ) : (
                    <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-green-500/20 text-green-400">
                      {formatPnl(profit)} ({profitPct}%)
                    </span>
                  )}
                </div>
                <div className="text-xs space-y-1">
                  <div className="flex justify-between">
                    <span className="text-green-400">UP: {pos.yes_shares.toFixed(0)} @ ${pos.yes_avg_cost.toFixed(2)}</span>
                    <span className="text-slate-500">{formatMoney(pos.yes_shares * pos.yes_avg_cost)}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-red-400">DOWN: {pos.no_shares.toFixed(0)} @ ${pos.no_avg_cost.toFixed(2)}</span>
                    <span className="text-slate-500">{formatMoney(pos.no_shares * pos.no_avg_cost)}</span>
                  </div>
                  <div className="flex justify-between pt-1 mt-1 border-t border-slate-700/50 text-slate-500">
                    <span>Combined: ${combined.toFixed(2)}</span>
                    <span>Payout: ${payout.toFixed(0)}</span>
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
