import React, { useState, useEffect, useRef } from 'react'
import Header from './components/Header'
import TopBar from './components/TopBar'
import MarketsGrid from './components/MarketsGrid'
import OpenPositions from './components/OpenPositions'
import Opportunities from './components/Opportunities'
import ActivityLog from './components/ActivityLog'
import FilledPairs from './components/FilledPairs'
import LatencyPanel from './components/LatencyPanel'
import ResetModal from './components/ResetModal'

const EMPTY_STATE = {
  scan_count: 0,
  arb_detections: 0,
  balance: 0,
  starting_balance: 0,
  total_pnl: 0,
  total_fees: 0,
  markets: {},
  positions: {},
  recent_fills: [],
  recent_results: [],
  asymmetric_states: {},
  recent_errors: [],
  recent_activity: [],
  recent_opportunities: [],
  last_trade_latency: {},
  config: {},
  bot_running: true,
  bot_started_at: 0,
  last_update: 0,
}

function computeAccountValue(state) {
  let positionValue = 0
  const positions = state.positions || {}
  for (const slug in positions) {
    const pos = positions[slug]
    const pairs = Math.min(pos.yes_shares || 0, pos.no_shares || 0)
    positionValue += pairs * 1.0
    const excessYes = (pos.yes_shares || 0) - pairs
    const excessNo = (pos.no_shares || 0) - pairs
    if (excessYes > 0) positionValue += excessYes * (pos.yes_avg_cost || 0)
    if (excessNo > 0) positionValue += excessNo * (pos.no_avg_cost || 0)
  }
  return (state.balance || 0) + positionValue
}

export default function App() {
  const [state, setState] = useState(EMPTY_STATE)
  const [connected, setConnected] = useState(false)
  const [showSettings, setShowSettings] = useState(false)
  const pollRef = useRef(null)

  const accountValue = computeAccountValue(state)
  const totalPnl = accountValue - (state.starting_balance || 0)

  // Primary poll: snapshot every 1s
  useEffect(() => {
    async function poll() {
      try {
        const res = await fetch('/api/snapshot')
        if (!res.ok) { setConnected(false); return }
        const data = await res.json()
        setState(data)
        setConnected(true)
      } catch { setConnected(false) }
    }
    poll()
    pollRef.current = setInterval(poll, 1000)
    return () => clearInterval(pollRef.current)
  }, [])

  return (
    <div className="min-h-screen bg-[#0a0a0f]">
      <Header
        connected={connected}
        onOpenSettings={() => setShowSettings(true)}
        mode={state.mode || 'sandbox'}
      />

      <main className="max-w-6xl mx-auto px-4 py-5 space-y-4">
        {/* Top Bar: Start/Stop, Balance, Config, Uptime */}
        <TopBar state={state} accountValue={accountValue} totalPnl={totalPnl} />

        {/* Markets Grid */}
        <MarketsGrid markets={state.markets} positions={state.positions} />

        {/* Open Positions (only shows if any) */}
        <OpenPositions positions={state.positions} />

        {/* Two-column: Opportunities + Activity Log */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <Opportunities opportunities={state.recent_opportunities} />
          <ActivityLog activity={state.recent_activity} errors={state.recent_errors} />
        </div>

        {/* Two-column: Filled Pairs + Latency */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <FilledPairs results={state.recent_results} />
          <LatencyPanel fills={state.recent_fills} lastTradeLatency={state.last_trade_latency} />
        </div>
      </main>

      <ResetModal
        open={showSettings}
        onClose={() => setShowSettings(false)}
        currentBalance={state.starting_balance}
        currentMode={state.mode || 'sandbox'}
        asymEnabled={state.asym_enabled !== false}
        arbThreshold={state.config?.threshold}
        asymThreshold={state.config?.asym_threshold}
        orderSize={state.config?.order_size}
      />
    </div>
  )
}
