import React from 'react'
import { formatTime } from '../lib/utils'

export default function MarketsTable({ markets, asymmetricStates, onSelectMarket }) {
  const marketList = Object.values(markets || {})
  marketList.sort((a, b) => (a.asset || '').localeCompare(b.asset || ''))

  const now = Date.now() / 1000

  if (marketList.length === 0) {
    return (
      <div className="bg-slate-800 rounded-lg">
        <div className="px-4 py-3 border-b border-slate-700/50">
          <h2 className="text-sm font-semibold text-slate-300 uppercase tracking-wider">Active Markets</h2>
        </div>
        <div className="p-8 text-center text-slate-500 text-sm">
          Waiting for markets...
        </div>
      </div>
    )
  }

  return (
    <div className="bg-slate-800 rounded-lg">
      <div className="px-4 py-3 border-b border-slate-700/50">
        <h2 className="text-sm font-semibold text-slate-300 uppercase tracking-wider">Active Markets</h2>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-xs text-slate-400 uppercase tracking-wider border-b border-slate-700/50">
              <th className="text-left px-4 py-2.5 font-medium">Asset</th>
              <th className="text-right px-4 py-2.5 font-medium text-green-400">UP Ask</th>
              <th className="text-right px-4 py-2.5 font-medium text-red-400">DOWN Ask</th>
              <th className="text-right px-4 py-2.5 font-medium">Combined</th>
              <th className="text-center px-4 py-2.5 font-medium">Arb</th>
              <th className="text-center px-4 py-2.5 font-medium">Asym</th>
              <th className="text-right px-4 py-2.5 font-medium">Time Left</th>
              <th className="px-4 py-2.5 w-10"></th>
            </tr>
          </thead>
          <tbody>
            {marketList.map((m) => {
              const remaining = m.end_time ? Math.max(0, Math.round(m.end_time - now)) : 0
              const combined = m.combined_cost
              const asym = (asymmetricStates || {})[m.slug]
              const costColor = combined < 0.97 ? 'text-green-400' : combined < 0.99 ? 'text-yellow-400' : 'text-slate-300'
              const timeColor = remaining < 30 ? 'text-red-400 font-bold' : remaining < 120 ? 'text-yellow-400' : 'text-slate-300'

              return (
                <tr
                  key={m.slug}
                  className="border-b border-slate-700/30 hover:bg-slate-700/30 transition-colors"
                >
                  <td className="px-4 py-2.5 font-semibold whitespace-nowrap">
                    {(m.asset || '').toUpperCase()}
                    <span className="inline-block w-1.5 h-1.5 rounded-full bg-green-400 ml-2 animate-pulse" />
                  </td>
                  <td className="px-4 py-2.5 text-right text-green-400 whitespace-nowrap">
                    ${(m.yes_ask ?? 0).toFixed(2)}
                    <span className="text-slate-500 text-xs ml-1">{Math.round(m.yes_ask_size || 0)}</span>
                  </td>
                  <td className="px-4 py-2.5 text-right text-red-400 whitespace-nowrap">
                    ${(m.no_ask ?? 0).toFixed(2)}
                    <span className="text-slate-500 text-xs ml-1">{Math.round(m.no_ask_size || 0)}</span>
                  </td>
                  <td className={`px-4 py-2.5 text-right font-mono ${costColor}`}>
                    ${(combined ?? 0).toFixed(4)}
                  </td>
                  <td className="px-4 py-2.5 text-center">
                    {m.arb_opportunity ? (
                      <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold bg-green-500/20 text-green-400 ring-1 ring-green-500/30">
                        ARB
                      </span>
                    ) : (
                      <span className="text-xs text-slate-500">No</span>
                    )}
                  </td>
                  <td className="px-4 py-2.5 text-center">
                    {asym ? (
                      <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold ${
                        asym.status === 'one_leg_held' ? 'bg-yellow-500/20 text-yellow-400 ring-1 ring-yellow-500/30'
                        : asym.status === 'abandoning' ? 'bg-red-500/20 text-red-400 ring-1 ring-red-500/30'
                        : asym.status === 'paired' ? 'bg-green-500/20 text-green-400 ring-1 ring-green-500/30'
                        : 'bg-slate-500/20 text-slate-400'
                      }`}>
                        {asym.status === 'one_leg_held' ? 'LEG1' : asym.status === 'abandoning' ? 'EXIT' : asym.status === 'paired' ? 'PAIR' : asym.status}
                      </span>
                    ) : (
                      <span className="text-xs text-slate-500">-</span>
                    )}
                  </td>
                  <td className={`px-4 py-2.5 text-right whitespace-nowrap ${timeColor}`}>
                    {formatTime(remaining)}
                  </td>
                  <td className="px-4 py-2.5">
                    <button
                      onClick={() => onSelectMarket(m.slug)}
                      className="p-1 rounded hover:bg-slate-600 text-slate-400 hover:text-slate-200 transition-colors"
                      title="View orderbook"
                    >
                      <svg xmlns="http://www.w3.org/2000/svg" className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                        <path strokeLinecap="round" strokeLinejoin="round" d="M2.036 12.322a1.012 1.012 0 0 1 0-.639C3.423 7.51 7.36 4.5 12 4.5c4.638 0 8.573 3.007 9.963 7.178.07.207.07.431 0 .639C20.577 16.49 16.64 19.5 12 19.5c-4.638 0-8.573-3.007-9.963-7.178Z" />
                        <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z" />
                      </svg>
                    </button>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
