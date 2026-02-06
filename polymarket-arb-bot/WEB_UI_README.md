# Polymarket Arb Bot - Web UI Guide

## 🎉 Web Dashboard Complete!

Your Polymarket arbitrage bot now has a **real-time web dashboard** for monitoring all bot activity.

## 🚀 Quick Start

### 1. Run the Bot with Web UI

```bash
cd /workspaces/scalpbot/polymarket-arb-bot
python run_web.py
```

### 2. Open the Dashboard

Once started, open your browser and navigate to:

**→ http://localhost:8000**

You'll see a live dashboard showing:
- Real-time balance and P&L
- Active markets with arbitrage opportunities
- Interactive orderbook visualization
- Open positions tracking
- Live trade execution log
- P&L chart

## 📊 Dashboard Features

### Status Panel (Top Cards)
- **Balance**: Current simulated account balance
- **Total P&L**: Overall profit/loss (color-coded green/red)
- **Win Rate**: Percentage of profitable trades
- **Scans**: Number of market scans completed

### Active Markets Table
- Shows all currently active 15-minute crypto markets
- **Combined Cost**: YES ask + NO ask prices
- **Arb?**: Highlights arbitrage opportunities with green badge
- **Time Left**: Countdown to market expiration
- **View Button**: Click to see detailed orderbook

### Orderbook Visualization
- Click "View" on any market to see the orderbook
- Shows YES and NO sides with bid/ask depth
- Visual depth bars show liquidity
- Spread calculation between best bid/ask

### Open Positions Panel
- Displays all current positions
- Shows YES and NO shares held
- Calculates unrealized P&L
- Updates in real-time as positions change

### Recent Fills Log
- Scrollable list of recent trade executions
- Shows side (YES/NO), price, size, and fees
- Color-coded for easy identification
- Updates instantly when trades execute

### P&L Chart
- Live chart of profit/loss over time
- Green line for positive P&L, red for negative
- Automatically scrolls to show latest data

## 🔄 Real-Time Updates

The dashboard uses **WebSocket** for instant updates:
- ✅ Connected status shown in top-right
- 🔄 Auto-reconnects if connection drops
- ⚡ Sub-second latency on all updates
- 📡 No page refresh needed

## ⚙️ Configuration

Edit `.env` to customize web settings:

```bash
# Web UI settings
WEB_ENABLED=true
WEB_HOST=0.0.0.0
WEB_PORT=8000
```

## 🎨 Features

### Dark Mode Theme
- Professional dark theme optimized for trading
- Color-coded indicators:
  - 🟢 Green: Profits, YES side, success
  - 🔴 Red: Losses, NO side, danger
  - 🟡 Yellow: Arbitrage opportunities
  - 🔵 Blue: Information

### Responsive Design
- Works on desktop, tablet, and mobile
- Bootstrap 5 for clean, modern UI
- Smooth animations and transitions

### Performance
- Efficient WebSocket updates
- Chart rendering optimized for real-time data
- Minimal CPU/memory usage

## 📡 API Endpoints

The web server also exposes REST API endpoints:

```bash
GET /                  → Dashboard HTML
GET /health            → Health check
GET /api/status        → Bot status snapshot
GET /api/markets       → Active markets list
GET /api/positions     → Open positions
GET /api/trades        → Fill and result history
GET /api/asymmetric    → Asymmetric strategy states
WS  /ws                → WebSocket for real-time updates
```

## 🛠️ Tech Stack

**Backend:**
- FastAPI (HTTP + WebSocket server)
- Python threading (bot runs in background)
- Thread-safe state management

**Frontend:**
- Vanilla JavaScript (no build process)
- Bootstrap 5 (responsive UI)
- Chart.js (P&L visualization)
- Native WebSocket API

## 🔧 Running Both Modes

### With Web UI (Recommended)
```bash
python run_web.py
```

### Without Web UI (CLI Only)
```bash
python run.py
```

Both modes work identically - the web UI just adds visualization!

## 🐛 Troubleshooting

### Port Already in Use
If port 8000 is taken, change it in `.env`:
```bash
WEB_PORT=8001
```

### WebSocket Won't Connect
- Check firewall settings
- Ensure `WEB_HOST=0.0.0.0` in `.env`
- Try `localhost` instead of `127.0.0.1`

### Dashboard Not Loading
- Verify `web/` directory exists
- Check console for JavaScript errors
- Ensure all dependencies installed: `pip install -r requirements.txt`

## 📝 File Structure

```
polymarket-arb-bot/
├── run_web.py                    # Web UI entry point ⭐
├── run.py                        # CLI-only entry point
├── src/
│   ├── bot.py                    # Bot with state publishing
│   ├── sandbox.py                # Trading engine with state hooks
│   └── web/
│       ├── app.py                # FastAPI application
│       ├── state_manager.py      # Thread-safe state
│       └── routes/
│           ├── api.py            # REST endpoints
│           └── websocket.py      # WebSocket handler
└── web/
    ├── templates/
    │   └── index.html            # Dashboard HTML
    └── static/
        ├── css/
        │   └── dashboard.css     # Styles
        └── js/
            ├── app.js            # Main app logic
            ├── websocket.js      # WebSocket client
            └── components/       # UI components
                ├── status-panel.js
                ├── markets-table.js
                ├── orderbook-viz.js
                ├── positions-panel.js
                └── trade-log.js
```

## 🎯 Next Steps

1. **Start the bot**: `python run_web.py`
2. **Open dashboard**: http://localhost:8000
3. **Watch it trade**: Monitor real-time arbitrage opportunities
4. **Analyze results**: Use the P&L chart and trade log

## 🚨 Important Notes

- **Sandbox Mode**: This runs in simulation with fake money
- **Real Data**: Uses actual Polymarket orderbooks
- **No Risk**: No real funds involved
- **Educational**: Perfect for learning arbitrage strategies

## 💡 Tips

- Keep the dashboard open while the bot runs
- Watch the orderbook visualization to understand spreads
- Monitor the P&L chart to see strategy effectiveness
- Check the trade log to see execution details
- Use multiple browser tabs - WebSocket supports multiple clients!

---

**Enjoy your real-time trading dashboard!** 🎉
