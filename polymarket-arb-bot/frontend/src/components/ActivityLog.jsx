import React, { useState } from 'react'
import { formatDatetime } from '../lib/utils'

const TYPE_COLORS = {
  arb_detected: 'text-emerald-400/70',
  fill: 'text-blue-400/70',
  settlement: 'text-amber-400/70',
  asym_entry: 'text-purple-400/70',
  asym_paired: 'text-purple-400/70',
  asym_abandon: 'text-red-400/70',
  error: 'text-red-400/70',
  bot_start: 'text-emerald-400/50',
  bot_stop: 'text-red-400/50',
}

const TYPE_DOT = {
  arb_detected: 'bg-emerald-400',
  fill: 'bg-blue-400',
  settlement: 'bg-amber-400',
  asym_entry: 'bg-purple-400',
  asym_paired: 'bg-purple-400',
  asym_abandon: 'bg-red-400',
  error: 'bg-red-400',
  bot_start: 'bg-emerald-400',
  bot_stop: 'bg-red-400',
}

export default function ActivityLog({ activity, errors }) {
  const [expanded, setExpanded] = useState({})

  // Merge activity + errors into one sorted stream
  const errorItems = (errors || []).map(e => ({
    timestamp: e.timestamp,
    type: 'error',
    message: `[${(e.level || 'error').toUpperCase()}] ${e.message}${e.context ? ` — ${e.context}` : ''}`,
  }))
  const merged = [...(activity || []), ...errorItems]
    .sort((a, b) => (b.timestamp || 0) - (a.timestamp || 0))
    .slice(0, 200)

  return (
    <div className="bg-[#0d0d14] rounded-xl border border-white/[0.04] flex flex-col h-full">
      <div className="px-4 py-2.5 border-b border-white/[0.04] flex items-center justify-between">
        <h3 className="text-xs font-semibold text-white/50">Activity &amp; Errors</h3>
        <span className="text-[10px] text-white/20 tabular-nums">{merged.length}</span>
      </div>
      <div className="flex-1 overflow-y-auto max-h-80 divide-y divide-white/[0.02]">
        {merged.length === 0 ? (
          <div className="px-4 py-6 text-center text-[11px] text-white/15">No activity yet</div>
        ) : (
          merged.map((evt, i) => (
            <div
              key={i}
              className="px-4 py-1.5 flex items-start gap-2 text-[11px] cursor-pointer hover:bg-white/[0.02]"
              onClick={() => setExpanded(prev => ({ ...prev, [i]: !prev[i] }))}
            >
              <span className={`w-1.5 h-1.5 rounded-full flex-shrink-0 mt-1 ${TYPE_DOT[evt.type] || 'bg-white/20'}`} />
              <span className="text-white/20 tabular-nums text-[10px] flex-shrink-0 w-[90px] mt-px">
                {formatDatetime(evt.timestamp)}
              </span>
              <span className={`flex-1 ${expanded[i] ? 'break-all' : 'truncate'} ${TYPE_COLORS[evt.type] || 'text-white/40'}`}>
                {evt.message}
              </span>
            </div>
          ))
        )}
      </div>
    </div>
  )
}
