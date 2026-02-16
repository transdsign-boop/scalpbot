import React, { useRef, useEffect, useState } from 'react'
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Filler,
  Tooltip,
} from 'chart.js'
import { Line } from 'react-chartjs-2'

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Filler, Tooltip)

function formatTime(ts) {
  return new Date(ts * 1000).toLocaleTimeString()
}

export default function LatencyPanel({ fills, lastTradeLatency }) {
  const chartRef = useRef(null)
  const prevLenRef = useRef(0)
  const [pingResult, setPingResult] = useState(null)
  const [pinging, setPinging] = useState(false)

  // Filter fills that have latency data
  const latencyFills = (fills || []).filter(f => f.total_ms > 0)

  // Update chart when fills change
  useEffect(() => {
    if (latencyFills.length !== prevLenRef.current) {
      prevLenRef.current = latencyFills.length
      if (chartRef.current) chartRef.current.update('none')
    }
  }, [latencyFills.length])

  const trade = lastTradeLatency || {}
  const lastTotal = trade.total_ms || (latencyFills.length > 0 ? latencyFills[latencyFills.length - 1].total_ms : 0)

  async function runPing() {
    setPinging(true)
    setPingResult(null)
    try {
      const res = await fetch('/api/ping-clob')
      const data = await res.json()
      setPingResult(data)
    } catch (e) {
      setPingResult({ error: e.message })
    }
    setPinging(false)
  }

  const data = {
    labels: latencyFills.map(f => formatTime(f.timestamp)),
    datasets: [
      {
        label: 'Sign',
        data: latencyFills.map(f => f.sign_ms || 0),
        borderColor: 'rgba(56, 189, 248, 0.7)',
        backgroundColor: 'rgba(56, 189, 248, 0.08)',
        borderWidth: 1.5,
        fill: true,
        tension: 0.3,
        pointRadius: 0,
        pointHoverRadius: 3,
      },
      {
        label: 'POST',
        data: latencyFills.map(f => f.post_ms || 0),
        borderColor: 'rgba(251, 191, 36, 0.7)',
        backgroundColor: 'rgba(251, 191, 36, 0.08)',
        borderWidth: 1.5,
        fill: true,
        tension: 0.3,
        pointRadius: 0,
        pointHoverRadius: 3,
      },
    ],
  }

  const options = {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { display: false },
      tooltip: {
        mode: 'index',
        intersect: false,
        backgroundColor: 'rgba(10, 10, 15, 0.9)',
        titleColor: 'rgba(255,255,255,0.5)',
        bodyColor: 'rgba(255,255,255,0.7)',
        borderColor: 'rgba(255,255,255,0.05)',
        borderWidth: 1,
        titleFont: { size: 10 },
        bodyFont: { size: 11 },
        padding: 8,
        callbacks: {
          label: (ctx) => `${ctx.dataset.label}: ${ctx.parsed.y.toFixed(0)}ms`,
          afterBody: (items) => {
            if (items.length >= 2) {
              const total = items.reduce((s, i) => s + i.parsed.y, 0)
              return `Total: ${total.toFixed(0)}ms`
            }
            return ''
          },
        },
      },
    },
    scales: {
      x: { display: false },
      y: {
        display: true,
        stacked: true,
        grid: {
          color: 'rgba(255, 255, 255, 0.03)',
          drawBorder: false,
        },
        ticks: {
          color: 'rgba(255, 255, 255, 0.15)',
          font: { size: 9 },
          callback: (v) => v + 'ms',
          maxTicksLimit: 4,
        },
        border: { display: false },
      },
    },
    interaction: {
      mode: 'nearest',
      axis: 'x',
      intersect: false,
    },
  }

  function pingColor(ms) {
    if (ms < 0) return 'text-red-400/70'
    if (ms < 50) return 'text-emerald-400/80'
    if (ms < 150) return 'text-amber-400/80'
    return 'text-red-400/70'
  }

  return (
    <div className="bg-[#0d0d14] rounded-xl border border-white/[0.04] flex flex-col h-full">
      <div className="px-4 py-2.5 border-b border-white/[0.04] flex items-center justify-between">
        <h3 className="text-xs font-semibold text-white/50">Trade Latency</h3>
        <div className="flex items-center gap-3">
          {lastTotal > 0 && (
            <div className="flex items-center gap-2 text-[11px]">
              <span className="text-sky-400/60 tabular-nums">{(trade.sign_ms || 0).toFixed(0)}ms</span>
              <span className="text-white/10">+</span>
              <span className="text-amber-400/60 tabular-nums">{(trade.post_ms || 0).toFixed(0)}ms</span>
              <span className="text-white/10">=</span>
              <span className="text-white/70 font-medium tabular-nums">{lastTotal.toFixed(0)}ms</span>
            </div>
          )}
          <button
            onClick={runPing}
            disabled={pinging}
            className="px-2 py-0.5 rounded text-[10px] font-medium bg-white/[0.04] hover:bg-white/[0.08] text-white/40 hover:text-white/70 border border-white/[0.06] transition-all disabled:opacity-40"
          >
            {pinging ? 'Pinging...' : 'Test Ping'}
          </button>
        </div>
      </div>

      {/* Ping results */}
      {pingResult && (
        <div className="px-4 py-2 border-b border-white/[0.04] flex items-center gap-4 text-[11px]">
          {pingResult.error ? (
            <span className="text-red-400/70">Error: {pingResult.error}</span>
          ) : (
            <>
              {['get_time', 'sign', 'post_order'].map(key => {
                const item = pingResult[key]
                if (!item) return null
                return (
                  <div key={key} className="flex items-center gap-1.5">
                    <span className="text-white/30">{item.label || key}</span>
                    <span className={`tabular-nums font-medium ${pingColor(item.ms)}`}>
                      {item.ms > 0 ? `${item.ms}ms` : item.error ? 'err' : '--'}
                    </span>
                  </div>
                )
              })}
              <div className="flex items-center gap-1.5">
                <span className="text-white/20">avg</span>
                <span className={`tabular-nums font-semibold ${pingColor(pingResult.avg_ms)}`}>
                  {pingResult.avg_ms > 0 ? `${pingResult.avg_ms}ms` : '--'}
                </span>
              </div>
            </>
          )}
        </div>
      )}

      <div className="px-3 py-2 flex-1" style={{ minHeight: '120px' }}>
        {latencyFills.length > 0 ? (
          <Line ref={chartRef} data={data} options={options} />
        ) : (
          <div className="flex items-center justify-center h-full text-[11px] text-white/15">
            No trade latency data yet
          </div>
        )}
      </div>
    </div>
  )
}
