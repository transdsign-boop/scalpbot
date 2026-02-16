import React, { useRef, useEffect } from 'react'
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

const MAX_POINTS = 100

function formatTime(ts) {
  return new Date(ts * 1000).toLocaleTimeString()
}

export default function PnlChart({ totalPnl, pnlHistory }) {
  const dataRef = useRef([])
  const chartRef = useRef(null)
  const seededRef = useRef(false)

  // Seed from server-side history once on first load
  useEffect(() => {
    if (seededRef.current) return
    if (!pnlHistory || pnlHistory.length === 0) return

    dataRef.current = pnlHistory.map(p => ({
      time: formatTime(p.t),
      value: p.pnl,
    }))
    if (dataRef.current.length > MAX_POINTS) {
      dataRef.current = dataRef.current.slice(-MAX_POINTS)
    }
    seededRef.current = true

    if (chartRef.current) {
      chartRef.current.update('none')
    }
  }, [pnlHistory])

  // Append new client-side points from polling
  useEffect(() => {
    if (totalPnl === undefined || totalPnl === null) return

    const now = new Date().toLocaleTimeString()
    const last = dataRef.current.length > 0
      ? dataRef.current[dataRef.current.length - 1].value
      : null

    // Only append if value changed (avoids flooding with identical points)
    if (last !== null && Math.abs(totalPnl - last) < 0.0001) return

    dataRef.current.push({ time: now, value: totalPnl })
    if (dataRef.current.length > MAX_POINTS) {
      dataRef.current.shift()
    }

    if (chartRef.current) {
      chartRef.current.update('none')
    }
  }, [totalPnl])

  const currentPnl = dataRef.current.length > 0 ? dataRef.current[dataRef.current.length - 1].value : 0
  const isPositive = currentPnl >= 0
  const borderColor = isPositive ? 'rgba(52, 211, 153, 0.6)' : 'rgba(248, 113, 113, 0.6)'
  const bgColor = isPositive ? 'rgba(52, 211, 153, 0.05)' : 'rgba(248, 113, 113, 0.05)'

  const data = {
    labels: dataRef.current.map(d => d.time),
    datasets: [
      {
        data: dataRef.current.map(d => d.value),
        borderColor,
        backgroundColor: bgColor,
        borderWidth: 1.5,
        fill: true,
        tension: 0.4,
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
          label: (ctx) => `$${ctx.parsed.y.toFixed(2)}`,
        },
      },
    },
    scales: {
      x: { display: false },
      y: {
        display: true,
        grid: {
          color: 'rgba(255, 255, 255, 0.03)',
          drawBorder: false,
        },
        ticks: {
          color: 'rgba(255, 255, 255, 0.15)',
          font: { size: 9 },
          callback: (value) => '$' + value.toFixed(2),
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

  return (
    <div className="bg-white/[0.03] border border-white/[0.04] rounded-lg">
      <div className="px-4 py-3 border-b border-white/[0.04]">
        <h2 className="text-[10px] font-medium text-white/30 uppercase tracking-widest">P&L</h2>
      </div>
      <div className="px-3 py-2" style={{ height: '120px' }}>
        <Line ref={chartRef} data={data} options={options} />
      </div>
    </div>
  )
}
