import React, { useState, useEffect, useRef } from 'react'
import Header from './components/Header'
import StatsCards from './components/StatsCards'
import MarketsTable from './components/MarketsTable'
import Orderbook from './components/Orderbook'
import Positions from './components/Positions'
import ContractHistory from './components/ContractHistory'
import TradeLog from './components/TradeLog'
import PnlChart from './components/PnlChart'
import AsymmetricPanel from './components/AsymmetricPanel'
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
  last_update: 0,
}

export default function App() {
  const [state, setState] = useState(EMPTY_STATE)
  const [connected, setConnected] = useState(false)
  const [showSettings, setShowSettings] = useState(false)
  const [selectedMarket, setSelectedMarket] = useState(null)
  const pollRef = useRef(null)

  // Compute total P&L for chart (same logic as StatsCards)
  const results = state.recent_results || []
  const realizedPnl = results.reduce((sum, r) => sum + (r.profit || 0), 0)
  let unrealized = 0
  const positions = state.positions || {}
  for (const slug in positions) {
    const pos = positions[slug]
    if (pos.yes_shares > 0 && pos.no_shares > 0) {
      unrealized += Math.min(pos.yes_shares, pos.no_shares) * 1.0 - pos.total_invested
    }
  }
  const totalPnl = realizedPnl + unrealized

  useEffect(() => {
    async function poll() {
      try {
        const res = await fetch('/api/snapshot')
        if (!res.ok) {
          setConnected(false)
          return
        }
        const data = await res.json()
        setState(data)
        setConnected(true)
      } catch {
        setConnected(false)
      }
    }

    poll()
    pollRef.current = setInterval(poll, 1000)
    return () => clearInterval(pollRef.current)
  }, [])

  return (
    <div className="min-h-screen bg-slate-900">
      <Header
        connected={connected}
        onOpenSettings={() => setShowSettings(true)}
      />

      <main className="max-w-7xl mx-auto px-4 py-4 space-y-4">
        {/* Stats Cards */}
        <StatsCards state={state} />

        {/* Main two-column layout */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          {/* Left column: Markets + Orderbook */}
          <div className="lg:col-span-2 space-y-4">
            <MarketsTable
              markets={state.markets}
              asymmetricStates={state.asymmetric_states}
              onSelectMarket={setSelectedMarket}
            />
            <Orderbook
              markets={state.markets}
              selectedSlug={selectedMarket}
            />
          </div>

          {/* Right column: Positions + Asym + History + Fills */}
          <div className="space-y-4">
            <Positions positions={state.positions} asymmetricStates={state.asymmetric_states} />
            <AsymmetricPanel asymmetricStates={state.asymmetric_states} positions={state.positions} />
            <ContractHistory results={state.recent_results} />
            <TradeLog fills={state.recent_fills} results={state.recent_results} />
          </div>
        </div>

        {/* P&L Chart */}
        <PnlChart totalPnl={totalPnl} />
      </main>

      {/* Reset Modal */}
      <ResetModal
        open={showSettings}
        onClose={() => setShowSettings(false)}
        currentBalance={state.starting_balance}
      />
    </div>
  )
}
