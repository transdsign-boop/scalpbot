import React, { useState, useEffect } from 'react'
import { formatMoney, formatPnl, formatDuration } from '../lib/utils'

export default function TopBar({ state, accountValue, totalPnl, onStop, onStart }) {
  const [loading, setLoading] = useState(false)
  const [now, setNow] = useState(Date.now() / 1000)
  const [prevScan, setPrevScan] = useState(0)
  const [scanFlash, setScanFlash] = useState(false)
  const botRunning = state.bot_running !== false
  const scanCount = state.scan_count || 0

  // Flash when scan count increments
  useEffect(() => {
    if (scanCount > 0 && scanCount !== prevScan) {
      setPrevScan(scanCount)
      setScanFlash(true)
      const t = setTimeout(() => setScanFlash(false), 300)
      return () => clearTimeout(t)
    }
  }, [scanCount])
  const uptime = botRunning && state.bot_started_at
    ? Math.floor(now - state.bot_started_at)
    : 0
  const cfg = state.config || {}
  const assets = cfg.assets || []

  // Tick every second for countdown
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now() / 1000), 1000)
    return () => clearInterval(id)
  }, [])

  // Shared countdown: pick the min time_remaining across all markets
  const markets = Object.values(state.markets || {})
  const minRemaining = markets.length > 0
    ? Math.max(0, Math.min(...markets.map(m => m.time_remaining || 0)))
    : null

  async function handleToggle() {
    setLoading(true)
    try {
      const endpoint = botRunning ? '/api/stop' : '/api/start'
      await fetch(endpoint, { method: 'POST' })
    } catch (e) { /* ignore */ }
    setLoading(false)
  }

  const pnlColor = totalPnl >= 0 ? 'text-emerald-400' : 'text-red-400'

  return (
    <div className="bg-[#0d0d14] border border-white/[0.04] rounded-xl px-5 py-4">
      <div className="flex items-center justify-between gap-6">
        {/* Start/Stop */}
        <button
          onClick={handleToggle}
          disabled={loading}
          className={`flex-shrink-0 w-12 h-12 rounded-xl flex items-center justify-center transition-all disabled:opacity-50 ${
            botRunning
              ? 'bg-red-500/15 hover:bg-red-500/25 text-red-400'
              : 'bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-400'
          }`}
          title={botRunning ? 'Stop bot' : 'Start bot'}
        >
          {botRunning ? (
            <svg xmlns="http://www.w3.org/2000/svg" className="w-5 h-5" viewBox="0 0 24 24" fill="currentColor">
              <rect x="6" y="6" width="12" height="12" rx="1" />
            </svg>
          ) : (
            <svg xmlns="http://www.w3.org/2000/svg" className="w-5 h-5 ml-0.5" viewBox="0 0 24 24" fill="currentColor">
              <path d="M8 5v14l11-7z" />
            </svg>
          )}
        </button>

        {/* Countdown Timer */}
        <div className="flex-shrink-0 text-center px-2">
          <div className="text-[9px] text-white/20 uppercase tracking-widest mb-0.5">Contract</div>
          {minRemaining != null ? (
            <div className={`text-2xl font-bold tabular-nums tracking-tight ${
              minRemaining <= 60 ? 'text-red-400' : minRemaining <= 180 ? 'text-amber-400' : 'text-white/80'
            }`}>
              {Math.floor(minRemaining / 60)}:{(Math.floor(minRemaining % 60)).toString().padStart(2, '0')}
            </div>
          ) : (
            <div className="text-2xl font-bold tabular-nums text-white/15">--:--</div>
          )}
        </div>

        {/* Balance + PnL */}
        <div className="flex-1 min-w-0">
          <div className="text-[10px] text-white/30 uppercase tracking-widest mb-0.5">Account Value</div>
          <div className="flex items-baseline gap-2">
            <span className="text-2xl font-semibold text-white/90 tabular-nums">{formatMoney(accountValue)}</span>
            <span className={`text-sm font-medium tabular-nums ${pnlColor}`}>{formatPnl(totalPnl)}</span>
          </div>
        </div>

        {/* Config Summary */}
        <div className="hidden sm:flex items-center gap-4 text-xs text-white/40">
          <div>
            <div className="text-[9px] text-white/20 uppercase">Threshold</div>
            <div className="text-white/60 tabular-nums">${cfg.threshold || '0.99'}</div>
          </div>
          <div>
            <div className="text-[9px] text-white/20 uppercase">Order</div>
            <div className="text-white/60 tabular-nums">{cfg.order_size || 100}</div>
          </div>
          <div>
            <div className="text-[9px] text-white/20 uppercase">Assets</div>
            <div className="text-white/60">{assets.length || '—'}</div>
          </div>
          <div>
            <div className="text-[9px] text-white/20 uppercase">Uptime</div>
            <div className="text-white/60 tabular-nums">{botRunning ? formatDuration(uptime) : 'Stopped'}</div>
          </div>
          <div>
            <div className="text-[9px] text-white/20 uppercase">Scans</div>
            <div className="flex items-center gap-1.5">
              <span className={`w-1.5 h-1.5 rounded-full transition-all duration-300 ${
                !botRunning ? 'bg-white/10' :
                scanFlash ? 'bg-emerald-400 scale-125' : 'bg-emerald-400/40'
              }`} />
              <span className="text-white/60 tabular-nums">{scanCount.toLocaleString()}</span>
            </div>
          </div>
          {(state.arb_detections || 0) > 0 && (
            <div>
              <div className="text-[9px] text-white/20 uppercase">Arbs</div>
              <div className="text-emerald-400/80 tabular-nums font-medium">{state.arb_detections}</div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
