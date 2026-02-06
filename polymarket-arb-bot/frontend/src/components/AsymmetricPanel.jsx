import React from 'react'
import { formatMoney, formatPrice, formatTime } from '../lib/utils'

const STATUS_BADGES = {
  one_leg_held: { label: 'Holding', bg: 'bg-yellow-500/20', text: 'text-yellow-400', ring: 'ring-yellow-500/30' },
  abandoning: { label: 'Abandoning', bg: 'bg-red-500/20', text: 'text-red-400', ring: 'ring-red-500/30' },
  paired: { label: 'Paired', bg: 'bg-green-500/20', text: 'text-green-400', ring: 'ring-green-500/30' },
}

export default function AsymmetricPanel({ asymmetricStates, positions }) {
  const entries = Object.entries(asymmetricStates || {})

  if (entries.length === 0) return null

  return (
    <div className="bg-slate-800 rounded-lg">
      <div className="px-4 py-3 border-b border-slate-700/50">
        <h2 className="text-sm font-semibold text-slate-300 uppercase tracking-wider">
          Asymmetric Positions
          <span className="ml-2 text-xs font-normal text-slate-500">({entries.length})</span>
        </h2>
      </div>

      <div className="p-4 space-y-3">
        {entries.map(([slug, asym]) => {
          const badge = STATUS_BADGES[asym.status] || STATUS_BADGES.one_leg_held
          const elapsed = asym.first_leg_time
            ? Math.round((Date.now() / 1000) - asym.first_leg_time)
            : 0
          const pos = (positions || {})[slug]
          const atRisk = asym.first_leg_cost || 0

          return (
            <div key={slug} className="rounded-md p-3 bg-slate-700/30">
              <div className="flex justify-between items-center mb-2">
                <span className="font-semibold text-sm text-slate-200 truncate mr-2">
                  {slug.split('-').slice(-3).join('-')}
                </span>
                <span className={`text-xs font-semibold px-2 py-0.5 rounded-full ${badge.bg} ${badge.text} ring-1 ${badge.ring}`}>
                  {badge.label}
                </span>
              </div>

              <div className="text-xs space-y-1">
                {/* First leg */}
                <div className="flex justify-between">
                  <span className={asym.first_leg_side === 'yes' ? 'text-green-400' : 'text-red-400'}>
                    1st: {(asym.first_leg_side || '?').toUpperCase()} x{asym.first_leg_size || 0} @ {formatPrice(asym.first_leg_price)}
                  </span>
                  <span className="text-slate-500">{formatMoney(atRisk)}</span>
                </div>

                {/* Second leg (if paired) */}
                {asym.second_leg_price > 0 && (
                  <div className="flex justify-between">
                    <span className={asym.first_leg_side === 'yes' ? 'text-red-400' : 'text-green-400'}>
                      2nd: {asym.first_leg_side === 'yes' ? 'NO' : 'YES'} @ {formatPrice(asym.second_leg_price)}
                    </span>
                    <span className="text-slate-500">
                      Combined: {formatPrice(asym.first_leg_price + asym.second_leg_price)}
                    </span>
                  </div>
                )}

                {/* Target & timing */}
                <div className="flex justify-between pt-1 mt-1 border-t border-slate-700/50">
                  <span className="text-slate-500">
                    Target: {formatPrice(asym.target_combined)}
                  </span>
                  <span className="text-slate-500">
                    Elapsed: {formatTime(elapsed)}
                  </span>
                </div>

                {/* At risk */}
                {asym.status === 'one_leg_held' && (
                  <div className="flex justify-between">
                    <span className="text-yellow-400">At risk</span>
                    <span className="text-yellow-400">{formatMoney(atRisk)}</span>
                  </div>
                )}

                {/* Abandon reason */}
                {asym.abandon_reason && (
                  <div className="text-red-400 text-xs mt-1 truncate" title={asym.abandon_reason}>
                    {asym.abandon_reason}
                  </div>
                )}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
