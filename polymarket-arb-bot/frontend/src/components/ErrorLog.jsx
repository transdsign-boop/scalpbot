import React, { useState } from 'react'

function formatTime(ts) {
  if (!ts) return ''
  const d = new Date(ts * 1000)
  return d.toLocaleTimeString()
}

export default function ErrorLog({ errors = [] }) {
  const [expanded, setExpanded] = useState(false)
  const errorCount = errors.filter(e => e.level === 'error').length
  const warnCount = errors.length - errorCount

  if (errors.length === 0) return null

  return (
    <div className="bg-white/[0.03] border border-white/[0.04] rounded-lg">
      <button
        onClick={() => setExpanded(!expanded)}
        className="w-full px-4 py-2.5 flex items-center justify-between hover:bg-white/[0.02] transition-colors"
      >
        <div className="flex items-center gap-2">
          <h2 className="text-[10px] font-medium text-white/30 uppercase tracking-widest">Errors</h2>
          {errorCount > 0 && (
            <span className="text-[9px] font-medium px-1.5 py-0.5 rounded bg-red-500/10 text-red-400/70 border border-red-500/10">
              {errorCount}
            </span>
          )}
          {warnCount > 0 && (
            <span className="text-[9px] font-medium px-1.5 py-0.5 rounded bg-amber-500/10 text-amber-400/70 border border-amber-500/10">
              {warnCount}
            </span>
          )}
        </div>
        <svg
          className={`w-3 h-3 text-white/20 transition-transform ${expanded ? 'rotate-180' : ''}`}
          fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}
        >
          <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
        </svg>
      </button>

      {expanded && (
        <div className="border-t border-white/[0.04] max-h-60 overflow-y-auto divide-y divide-white/[0.03]">
          {errors.map((err, i) => (
            <div key={i} className="px-4 py-2 flex items-start gap-2">
              <span
                className={`text-[9px] font-medium px-1 py-0.5 rounded mt-0.5 shrink-0 ${
                  err.level === 'error'
                    ? 'bg-red-500/10 text-red-400/60'
                    : 'bg-amber-500/10 text-amber-400/60'
                }`}
              >
                {err.level === 'error' ? 'ERR' : 'WARN'}
              </span>
              <p className="text-[11px] text-white/40 break-words min-w-0 flex-1">{err.message}</p>
              <span className="text-[10px] text-white/15 shrink-0">{formatTime(err.timestamp)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
