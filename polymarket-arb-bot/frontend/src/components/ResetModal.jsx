import React, { useState } from 'react'

export default function ResetModal({ open, onClose, currentBalance }) {
  const [balance, setBalance] = useState(currentBalance || 1000)
  const [status, setStatus] = useState(null) // { type: 'success' | 'error' | 'loading', message }

  if (!open) return null

  async function handleReset() {
    const val = parseFloat(balance)
    if (isNaN(val) || val < 10) {
      setStatus({ type: 'error', message: 'Minimum balance is $10' })
      return
    }

    setStatus({ type: 'loading', message: 'Stopping bot and resetting state...' })

    try {
      const res = await fetch('/api/reset', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ starting_balance: val }),
      })

      if (res.ok) {
        setStatus({ type: 'success', message: `Bot reset with $${val.toFixed(2)} balance.` })
        setTimeout(() => {
          setStatus(null)
          onClose()
        }, 1500)
      } else {
        const err = await res.json()
        setStatus({ type: 'error', message: err.detail || 'Reset failed' })
      }
    } catch (e) {
      setStatus({ type: 'error', message: 'Error: ' + e.message })
    }
  }

  const statusColors = {
    success: 'text-green-400',
    error: 'text-red-400',
    loading: 'text-yellow-400',
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      {/* Backdrop */}
      <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={onClose} />

      {/* Modal */}
      <div className="relative bg-slate-800 rounded-xl border border-slate-700/50 shadow-2xl w-full max-w-md">
        <div className="px-6 py-4 border-b border-slate-700/50 flex items-center justify-between">
          <h3 className="text-lg font-semibold">Bot Settings</h3>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-200 transition-colors">
            <svg xmlns="http://www.w3.org/2000/svg" className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M6 18 18 6M6 6l12 12" />
            </svg>
          </button>
        </div>

        <div className="px-6 py-5">
          <label className="block text-sm font-medium text-slate-300 mb-2">
            Starting Balance (USDC)
          </label>
          <div className="flex">
            <span className="inline-flex items-center px-3 rounded-l-lg bg-slate-700 text-slate-400 text-sm border border-r-0 border-slate-600">
              $
            </span>
            <input
              type="number"
              value={balance}
              onChange={(e) => setBalance(e.target.value)}
              min="10"
              step="100"
              className="flex-1 px-3 py-2 bg-slate-700 border border-slate-600 rounded-r-lg text-slate-100 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500/50 focus:border-blue-500"
            />
          </div>
          <p className="mt-1.5 text-xs text-slate-500">
            Minimum $10. This resets all positions, trades, and P&L.
          </p>

          {status && (
            <p className={`mt-3 text-sm ${statusColors[status.type]}`}>
              {status.message}
            </p>
          )}
        </div>

        <div className="px-6 py-4 border-t border-slate-700/50 flex justify-end gap-3">
          <button
            onClick={onClose}
            className="px-4 py-2 text-sm rounded-lg border border-slate-600 text-slate-300 hover:bg-slate-700 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={handleReset}
            disabled={status?.type === 'loading'}
            className="px-4 py-2 text-sm rounded-lg bg-red-600 hover:bg-red-500 text-white font-medium transition-colors disabled:opacity-50"
          >
            {status?.type === 'loading' ? 'Resetting...' : 'Reset Bot'}
          </button>
        </div>
      </div>
    </div>
  )
}
