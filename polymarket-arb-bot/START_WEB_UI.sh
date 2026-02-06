#!/bin/bash

echo "╔═══════════════════════════════════════════════════════════════╗"
echo "║  Starting Polymarket Arb Bot Web UI...                       ║"
echo "╚═══════════════════════════════════════════════════════════════╝"
echo ""
echo "📍 Server will start on port 8000"
echo ""
echo "🌐 TO ACCESS THE DASHBOARD:"
echo ""
echo "   1. Look at the bottom panel in VS Code"
echo "   2. Click the 'PORTS' tab"
echo "   3. Find port 8000"
echo "   4. Click the globe icon 🌐 to open in browser"
echo ""
echo "   OR use this URL: http://localhost:8000"
echo ""
echo "Press Ctrl+C to stop the server"
echo ""
echo "═══════════════════════════════════════════════════════════════"
echo ""

cd /workspaces/scalpbot/polymarket-arb-bot
python run_web.py
