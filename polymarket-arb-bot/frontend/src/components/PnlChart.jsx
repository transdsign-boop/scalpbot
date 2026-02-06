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

export default function PnlChart({ totalPnl }) {
  const dataRef = useRef([])
  const chartRef = useRef(null)

  useEffect(() => {
    if (totalPnl === undefined || totalPnl === null) return

    const now = new Date().toLocaleTimeString()
    dataRef.current.push({ time: now, value: totalPnl })
    if (dataRef.current.length > MAX_POINTS) {
      dataRef.current.shift()
    }

    // Force chart update
    if (chartRef.current) {
      chartRef.current.update('none')
    }
  }, [totalPnl])

  const currentPnl = dataRef.current.length > 0 ? dataRef.current[dataRef.current.length - 1].value : 0
  const borderColor = currentPnl >= 0 ? 'rgb(74, 222, 128)' : 'rgb(248, 113, 113)'
  const bgColor = currentPnl >= 0 ? 'rgba(74, 222, 128, 0.1)' : 'rgba(248, 113, 113, 0.1)'

  const data = {
    labels: dataRef.current.map(d => d.time),
    datasets: [
      {
        label: 'P&L ($)',
        data: dataRef.current.map(d => d.value),
        borderColor,
        backgroundColor: bgColor,
        borderWidth: 2,
        fill: true,
        tension: 0.4,
        pointRadius: 0,
        pointHoverRadius: 4,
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
        backgroundColor: 'rgba(15, 23, 42, 0.9)',
        titleColor: '#f1f5f9',
        bodyColor: '#f1f5f9',
        borderColor: 'rgba(148, 163, 184, 0.3)',
        borderWidth: 1,
        callbacks: {
          label: (ctx) => `P&L: $${ctx.parsed.y.toFixed(2)}`,
        },
      },
    },
    scales: {
      x: {
        display: false,
      },
      y: {
        grid: {
          color: 'rgba(148, 163, 184, 0.1)',
        },
        ticks: {
          color: '#94a3b8',
          callback: (value) => '$' + value.toFixed(2),
        },
      },
    },
    interaction: {
      mode: 'nearest',
      axis: 'x',
      intersect: false,
    },
  }

  return (
    <div className="bg-slate-800 rounded-lg">
      <div className="px-4 py-3 border-b border-slate-700/50">
        <h2 className="text-sm font-semibold text-slate-300 uppercase tracking-wider">P&L Chart</h2>
      </div>
      <div className="p-4" style={{ height: '200px' }}>
        <Line ref={chartRef} data={data} options={options} />
      </div>
    </div>
  )
}
