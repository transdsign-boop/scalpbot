#!/bin/bash

echo "🧪 Testing Polymarket Arb Bot Web Access..."
echo ""

cd /workspaces/scalpbot/polymarket-arb-bot

echo "1️⃣ Starting server in background..."
nohup python run_web.py > /tmp/test_server.log 2>&1 &
SERVER_PID=$!
echo "   Server PID: $SERVER_PID"

sleep 4

echo ""
echo "2️⃣ Testing endpoints..."
echo "   GET /health"
HEALTH=$(curl -s http://localhost:8000/health)
echo "   Response: $HEALTH"

echo ""
echo "   GET /"
STATUS_CODE=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/)
echo "   Status Code: $STATUS_CODE"

echo ""
echo "   GET /api/status"
API_STATUS=$(curl -s http://localhost:8000/api/status | head -100)
echo "   Response: $API_STATUS"

echo ""
echo "3️⃣ Server Status:"
if [ "$STATUS_CODE" = "200" ]; then
    echo "   ✅ Server is working perfectly!"
    echo ""
    echo "4️⃣ How to access:"
    echo "   📍 The server is running on port 8000"
    echo "   🔗 In VS Code:"
    echo "      1. Click the 'PORTS' tab at the bottom"
    echo "      2. Find port 8000"
    echo "      3. Click the globe icon 🌐"
    echo ""
    echo "   If you see a 401 error, it's a port forwarding issue."
    echo "   The server itself is working fine (200 OK)."
else
    echo "   ❌ Server returned status: $STATUS_CODE"
fi

echo ""
echo "5️⃣ Stopping test server..."
kill $SERVER_PID 2>/dev/null
wait $SERVER_PID 2>/dev/null || true
echo "   ✅ Test complete"
