import React, { useState, useEffect } from 'react'

const MODES = [
  {
    key: 'sandbox',
    label: 'Sandbox',
    desc: 'Simulated fills',
    activeClass: 'bg-white/[0.06] border-white/10 text-white/80',
  },
  {
    key: 'live',
    label: 'Live',
    desc: 'Real orders',
    activeClass: 'bg-red-500/10 border-red-500/20 text-red-300/80',
  },
]

export default function ResetModal({ open, onClose, currentBalance, currentMode, asymEnabled, arbThreshold, asymThreshold, orderSize }) {
  const [balance, setBalance] = useState(currentBalance || 1000)
  const [status, setStatus] = useState(null)
  const [confirmLive, setConfirmLive] = useState(false)
  const [pendingMode, setPendingMode] = useState(null)
  const [localArbThreshold, setLocalArbThreshold] = useState(arbThreshold ?? 0.99)
  const [localAsymThreshold, setLocalAsymThreshold] = useState(asymThreshold ?? 0.97)
  const [localOrderSize, setLocalOrderSize] = useState(orderSize ?? 5)

  // Sync local threshold state when props update from server
  useEffect(() => { if (arbThreshold != null) setLocalArbThreshold(arbThreshold) }, [arbThreshold])
  useEffect(() => { if (asymThreshold != null) setLocalAsymThreshold(asymThreshold) }, [asymThreshold])
  useEffect(() => { if (orderSize != null) setLocalOrderSize(orderSize) }, [orderSize])

  if (!open) return null

  async function handleSaveThresholds() {
    const arb = parseFloat(localArbThreshold)
    const asym = parseFloat(localAsymThreshold)
    if (isNaN(arb) || arb < 0.90 || arb > 1.00 || isNaN(asym) || asym < 0.90 || asym > 1.00) {
      setStatus({ type: 'error', message: 'Thresholds must be 0.90 - 1.00' })
      return
    }
    setStatus({ type: 'loading', message: 'Saving thresholds...' })
    try {
      const res = await fetch('/api/set-thresholds', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ arb_threshold: arb, asym_threshold: asym }),
      })
      if (res.ok) {
        setStatus({ type: 'success', message: 'Thresholds saved' })
        setTimeout(() => setStatus(null), 2000)
      } else {
        const err = await res.json()
        setStatus({ type: 'error', message: err.detail || 'Failed' })
      }
    } catch (e) {
      setStatus({ type: 'error', message: e.message })
    }
  }

  async function handleSaveOrderSize() {
    const val = parseInt(localOrderSize, 10)
    if (isNaN(val) || val < 5 || val > 1000) {
      setStatus({ type: 'error', message: 'Order size must be 5 - 1000' })
      return
    }
    setStatus({ type: 'loading', message: 'Saving order size...' })
    try {
      const res = await fetch('/api/set-order-size', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ order_size: val }),
      })
      if (res.ok) {
        setStatus({ type: 'success', message: 'Order size saved' })
        setTimeout(() => setStatus(null), 2000)
      } else {
        const err = await res.json()
        setStatus({ type: 'error', message: err.detail || 'Failed' })
      }
    } catch (e) {
      setStatus({ type: 'error', message: e.message })
    }
  }

  async function handleReset() {
    const val = parseFloat(balance)
    if (isNaN(val) || val < 10) {
      setStatus({ type: 'error', message: 'Minimum balance is $10' })
      return
    }

    setStatus({ type: 'loading', message: 'Resetting...' })

    try {
      const res = await fetch('/api/reset', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ starting_balance: val }),
      })

      if (res.ok) {
        setStatus({ type: 'success', message: `Reset with $${val.toFixed(2)}` })
        setTimeout(() => { setStatus(null); onClose() }, 1500)
      } else {
        const err = await res.json()
        setStatus({ type: 'error', message: err.detail || 'Reset failed' })
      }
    } catch (e) {
      setStatus({ type: 'error', message: e.message })
    }
  }

  async function handleModeSwitch(mode) {
    if (mode === currentMode) return
    if (mode === 'live') {
      setPendingMode(mode)
      setConfirmLive(true)
      return
    }
    await doModeSwitch(mode)
  }

  async function handleAsymToggle(enabled) {
    setStatus({ type: 'loading', message: `${enabled ? 'Enabling' : 'Disabling'} asym...` })
    try {
      const res = await fetch('/api/set-asym', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled }),
      })
      if (res.ok) {
        setStatus({ type: 'success', message: `Asym ${enabled ? 'on' : 'off'}` })
        setTimeout(() => setStatus(null), 2000)
      } else {
        const err = await res.json()
        setStatus({ type: 'error', message: err.detail || 'Failed' })
      }
    } catch (e) {
      setStatus({ type: 'error', message: e.message })
    }
  }

  async function doModeSwitch(mode) {
    setConfirmLive(false)
    setPendingMode(null)
    setStatus({ type: 'loading', message: `Switching to ${mode.replace('_', ' ')}...` })

    try {
      const res = await fetch('/api/set-mode', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode }),
      })

      if (res.ok) {
        setStatus({ type: 'success', message: `Now in ${mode.replace('_', ' ')}` })
        setTimeout(() => setStatus(null), 2000)
      } else {
        const err = await res.json()
        setStatus({ type: 'error', message: err.detail || 'Failed' })
      }
    } catch (e) {
      setStatus({ type: 'error', message: e.message })
    }
  }

  const statusColors = {
    success: 'text-emerald-400/80',
    error: 'text-red-400/80',
    loading: 'text-white/40',
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/70 backdrop-blur-sm" onClick={onClose} />

      <div className="relative bg-[#0f0f15] rounded-xl border border-white/[0.06] shadow-2xl w-full max-w-md">
        <div className="px-5 py-4 border-b border-white/[0.04] flex items-center justify-between">
          <h3 className="text-sm font-semibold text-white/80">Settings</h3>
          <button onClick={onClose} className="text-white/20 hover:text-white/50 transition-colors">
            <svg xmlns="http://www.w3.org/2000/svg" className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M6 18 18 6M6 6l12 12" />
            </svg>
          </button>
        </div>

        <div className="px-5 py-4 space-y-4">
          {/* Mode Selector */}
          <div>
            <label className="block text-[10px] font-medium text-white/30 uppercase tracking-widest mb-2">Mode</label>
            <div className="grid grid-cols-2 gap-2">
              {MODES.map((m) => {
                const active = m.key === currentMode
                return (
                  <button
                    key={m.key}
                    onClick={() => handleModeSwitch(m.key)}
                    disabled={status?.type === 'loading'}
                    className={`rounded-lg border p-2 text-left transition-all disabled:opacity-50 ${
                      active
                        ? m.activeClass
                        : 'bg-white/[0.02] border-white/[0.04] text-white/30 hover:border-white/[0.08] hover:text-white/50'
                    }`}
                  >
                    <div className="text-[11px] font-semibold">{m.label}</div>
                    <div className="text-[9px] mt-0.5 opacity-60">{m.desc}</div>
                  </button>
                )
              })}
            </div>
          </div>

          {confirmLive && (
            <div className="rounded-lg border border-red-500/20 bg-red-500/5 p-3">
              <p className="text-xs text-red-300/70 mb-2">Switch to LIVE? Real orders, real money.</p>
              <div className="flex gap-2">
                <button
                  onClick={() => { setConfirmLive(false); setPendingMode(null) }}
                  className="px-3 py-1.5 text-[10px] rounded-lg border border-white/[0.06] text-white/40 hover:bg-white/[0.03]"
                >
                  Cancel
                </button>
                <button
                  onClick={() => doModeSwitch(pendingMode)}
                  className="px-3 py-1.5 text-[10px] rounded-lg bg-red-500/20 text-red-300/80 hover:bg-red-500/30 font-medium"
                >
                  Confirm
                </button>
              </div>
            </div>
          )}

          <div className="border-t border-white/[0.04]" />

          {/* Asym Toggle */}
          <div>
            <label className="block text-[10px] font-medium text-white/30 uppercase tracking-widest mb-2">Asymmetric Strategy</label>
            <div className="flex items-center gap-3">
              <button
                onClick={() => handleAsymToggle(!asymEnabled)}
                disabled={status?.type === 'loading'}
                className={`relative inline-flex h-5 w-9 items-center rounded-full transition-colors disabled:opacity-50 ${
                  asymEnabled ? 'bg-white/20' : 'bg-white/[0.06]'
                }`}
              >
                <span
                  className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white/60 transition-transform ${
                    asymEnabled ? 'translate-x-[18px]' : 'translate-x-[3px]'
                  }`}
                />
              </button>
              <span className={`text-xs ${asymEnabled ? 'text-white/50' : 'text-white/20'}`}>
                {asymEnabled ? 'On' : 'Off'}
              </span>
            </div>
          </div>

          {/* Entry Thresholds */}
          <div>
            <label className="block text-[10px] font-medium text-white/30 uppercase tracking-widest mb-2">Entry Thresholds</label>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-[10px] text-white/20 mb-1">Pure Arb</label>
                <input
                  type="number"
                  value={localArbThreshold}
                  onChange={(e) => setLocalArbThreshold(e.target.value)}
                  min="0.90"
                  max="1.00"
                  step="0.01"
                  className="w-full px-3 py-1.5 bg-white/[0.03] border border-white/[0.06] rounded-lg text-white/70 text-xs focus:outline-none focus:border-white/10"
                />
              </div>
              <div>
                <label className="block text-[10px] text-white/20 mb-1">Asymmetric</label>
                <input
                  type="number"
                  value={localAsymThreshold}
                  onChange={(e) => setLocalAsymThreshold(e.target.value)}
                  min="0.90"
                  max="1.00"
                  step="0.01"
                  className="w-full px-3 py-1.5 bg-white/[0.03] border border-white/[0.06] rounded-lg text-white/70 text-xs focus:outline-none focus:border-white/10"
                />
              </div>
            </div>
            <button
              onClick={handleSaveThresholds}
              disabled={status?.type === 'loading'}
              className="mt-2 px-3 py-1.5 text-[10px] rounded-lg bg-white/[0.06] text-white/40 hover:bg-white/[0.10] hover:text-white/60 transition-colors disabled:opacity-50"
            >
              Save Thresholds
            </button>
          </div>

          <div className="border-t border-white/[0.04]" />

          {/* Order Size */}
          <div>
            <label className="block text-[10px] font-medium text-white/30 uppercase tracking-widest mb-2">Order Size</label>
            <div className="flex items-center gap-3">
              <input
                type="number"
                value={localOrderSize}
                onChange={(e) => setLocalOrderSize(e.target.value)}
                min="5"
                max="1000"
                step="1"
                className="w-24 px-3 py-1.5 bg-white/[0.03] border border-white/[0.06] rounded-lg text-white/70 text-xs focus:outline-none focus:border-white/10"
              />
              <span className="text-[10px] text-white/20">shares (5 - 1000)</span>
            </div>
            <button
              onClick={handleSaveOrderSize}
              disabled={status?.type === 'loading'}
              className="mt-2 px-3 py-1.5 text-[10px] rounded-lg bg-white/[0.06] text-white/40 hover:bg-white/[0.10] hover:text-white/60 transition-colors disabled:opacity-50"
            >
              Save Order Size
            </button>
          </div>

          <div className="border-t border-white/[0.04]" />

          {/* Balance Reset */}
          <div>
            <label className="block text-[10px] font-medium text-white/30 uppercase tracking-widest mb-2">Reset Balance</label>
            <div className="flex">
              <span className="inline-flex items-center px-2.5 rounded-l-lg bg-white/[0.03] text-white/20 text-xs border border-r-0 border-white/[0.06]">$</span>
              <input
                type="number"
                value={balance}
                onChange={(e) => setBalance(e.target.value)}
                min="10"
                step="100"
                className="flex-1 px-3 py-1.5 bg-white/[0.03] border border-white/[0.06] rounded-r-lg text-white/70 text-xs focus:outline-none focus:border-white/10"
              />
            </div>
            <p className="mt-1 text-[10px] text-white/15">Resets all positions, trades, and P&L.</p>
          </div>

          {status && (
            <p className={`text-xs ${statusColors[status.type]}`}>{status.message}</p>
          )}
        </div>

        <div className="px-5 py-3 border-t border-white/[0.04] flex justify-end gap-2">
          <button
            onClick={onClose}
            className="px-3 py-1.5 text-xs rounded-lg border border-white/[0.06] text-white/30 hover:bg-white/[0.03] transition-colors"
          >
            Close
          </button>
          <button
            onClick={handleReset}
            disabled={status?.type === 'loading'}
            className="px-3 py-1.5 text-xs rounded-lg bg-red-500/15 text-red-400/70 hover:bg-red-500/25 font-medium transition-colors disabled:opacity-50"
          >
            {status?.type === 'loading' ? 'Resetting...' : 'Reset Bot'}
          </button>
        </div>
      </div>
    </div>
  )
}
