# Troubleshooting 401 Error

## Issue: 401 Unauthorized Error

If you're getting a 401 error, here's how to fix it:

### ✅ Solution 1: Use Port Forwarding (Codespaces/VS Code)

1. **Start the bot**:
   ```bash
   cd /workspaces/scalpbot/polymarket-arb-bot
   python run_web.py
   ```

2. **Find the PORTS tab**:
   - Bottom panel of VS Code
   - Next to TERMINAL tab
   - Look for port 8000

3. **Click the globe icon** 🌐 next to port 8000

4. **Dashboard opens in browser**

### ✅ Solution 2: Make Port Public

In Codespaces, the port might be private by default:

1. In the **PORTS** tab, right-click on port 8000
2. Select **"Port Visibility"**
3. Choose **"Public"**
4. Try accessing again

### ✅ Solution 3: Clear Browser Cache

1. Open browser DevTools (F12)
2. Right-click the refresh button
3. Select **"Empty Cache and Hard Reload"**
4. Try again

### ✅ Solution 4: Check the URL

Make sure you're using the CORRECT URL:

**❌ Wrong:**
- `http://0.0.0.0:8000` (won't work remotely)
- `http://localhost:8000` (only works if port forwarding is set up)

**✅ Correct (Codespaces):**
- Use the URL from the PORTS tab globe icon
- Format: `https://[codespace-name]-8000.app.github.dev`

### ✅ Solution 5: Test Locally

Verify the server is working:

```bash
cd /workspaces/scalpbot/polymarket-arb-bot
python run_web.py
```

In a **new terminal**, run:
```bash
curl http://localhost:8000/health
```

Should return:
```json
{"status":"healthy","active_connections":0}
```

If this works, the server is fine - you just need proper port forwarding.

### 🆘 Still Not Working?

1. **Check if server is running**:
   ```bash
   ps aux | grep run_web.py
   ```

2. **Check if port is listening**:
   ```bash
   netstat -tlnp | grep 8000
   ```

3. **View server logs**:
   ```bash
   cd /workspaces/scalpbot/polymarket-arb-bot
   python run_web.py
   # Look for any error messages
   ```

4. **Try different port** (edit `.env`):
   ```bash
   WEB_PORT=8080
   ```

### 💡 The Real Issue

The 401 error is NOT coming from the bot - it's a **Codespaces/browser** issue.

The bot server returns **200 OK** for all endpoints (we tested this).

The issue is accessing a **remote development environment** from your browser.

**Always use the PORTS tab in VS Code to get the correct forwarded URL!**
