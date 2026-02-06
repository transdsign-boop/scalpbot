import React from 'react'
import { formatTime } from '../lib/utils'

function BookSide({ asks, bids, label, labelColor, maxSize }) {
  const displayAsks = (asks || []).slice(0, 5).reverse()
  const displayBids = (bids || []).slice(0, 5)
  const spread = asks?.length && bids?.length
    ? (asks[0][0] - bids[0][0]).toFixed(4)
    : 'N/A'

  return (
    <div className="flex-1 min-w-0">
      <div className="text-center mb-2">
        <span className={`inline-block px-2.5 py-0.5 rounded-full text-xs font-semibold ${labelColor}`}>
          {label}
        </span>
      </div>

      {/* Asks */}
      <div className="text-xs text-slate-500 uppercase tracking-wider mb-1 px-1">Asks</div>
      <div className="space-y-px mb-1">
        {displayAsks.length === 0 ? (
          <div className="text-center text-slate-600 text-xs py-2">No asks</div>
        ) : displayAsks.map(([price, size], i) => {
          const pct = maxSize > 0 ? (size / maxSize) * 100 : 0
          return (
            <div key={i} className="relative flex justify-between items-center px-2 py-1 rounded text-xs">
              <div
                className="absolute inset-y-0 right-0 bg-red-500/10 rounded"
                style={{ width: `${pct}%` }}
              />
              <span className="relative text-red-400 font-mono">${price.toFixed(4)}</span>
              <span className="relative text-slate-400">{Math.round(size)}</span>
            </div>
          )
        })}
      </div>

      {/* Spread */}
      <div className="text-center text-xs text-slate-500 py-1.5 border-y border-slate-700/50 my-1">
        Spread: ${spread}
      </div>

      {/* Bids */}
      <div className="text-xs text-slate-500 uppercase tracking-wider mb-1 px-1 mt-1">Bids</div>
      <div className="space-y-px">
        {displayBids.length === 0 ? (
          <div className="text-center text-slate-600 text-xs py-2">No bids</div>
        ) : displayBids.map(([price, size], i) => {
          const pct = maxSize > 0 ? (size / maxSize) * 100 : 0
          return (
            <div key={i} className="relative flex justify-between items-center px-2 py-1 rounded text-xs">
              <div
                className="absolute inset-y-0 right-0 bg-green-500/10 rounded"
                style={{ width: `${pct}%` }}
              />
              <span className="relative text-green-400 font-mono">${price.toFixed(4)}</span>
              <span className="relative text-slate-400">{Math.round(size)}</span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export default function Orderbook({ markets, selectedSlug }) {
  const market = selectedSlug ? (markets || {})[selectedSlug] : null

  return (
    <div className="bg-slate-800 rounded-lg">
      <div className="px-4 py-3 border-b border-slate-700/50">
        <h2 className="text-sm font-semibold text-slate-300 uppercase tracking-wider">Orderbook</h2>
      </div>
      {!market || !market.yes_book || !market.no_book ? (
        <div className="p-8 text-center text-slate-500 text-sm">
          Select a market to view orderbook
        </div>
      ) : (
        <div className="p-4">
          <div className="flex gap-4">
            {(() => {
              const allSizes = [
                ...(market.yes_book.asks || []).map(a => a[1]),
                ...(market.yes_book.bids || []).map(b => b[1]),
                ...(market.no_book.asks || []).map(a => a[1]),
                ...(market.no_book.bids || []).map(b => b[1]),
              ]
              const maxSize = Math.max(...allSizes, 1)
              return (
                <>
                  <BookSide
                    asks={market.yes_book.asks}
                    bids={market.yes_book.bids}
                    label="YES / UP"
                    labelColor="bg-green-500/20 text-green-400"
                    maxSize={maxSize}
                  />
                  <BookSide
                    asks={market.no_book.asks}
                    bids={market.no_book.bids}
                    label="NO / DOWN"
                    labelColor="bg-red-500/20 text-red-400"
                    maxSize={maxSize}
                  />
                </>
              )
            })()}
          </div>
          <div className="text-center text-xs text-slate-500 mt-3 pt-3 border-t border-slate-700/50">
            {(market.asset || '').toUpperCase()} | Combined: ${(market.combined_cost || 0).toFixed(4)} | Time left: {formatTime(market.end_time ? Math.max(0, Math.round(market.end_time - Date.now() / 1000)) : 0)}
          </div>
        </div>
      )}
    </div>
  )
}
