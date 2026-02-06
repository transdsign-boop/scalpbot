# Polymarket 15-Min Crypto Arb Bot (Sandbox)

Replicates **distinct-baguette's** strategy on Polymarket's 15-minute crypto up/down markets.  
Uses **real orderbook data** from Polymarket's CLOB API with **simulated execution** — no real funds required.

## Strategy

This bot implements two arb strategies that distinct-baguette uses to generate $6K+/day:

### 1. Pure Arbitrage
Buy both YES (UP) and NO (DOWN) simultaneously when combined ask price < $1.00.  
One side always pays $1.00 at settlement → guaranteed profit.

```
YES ask: $0.48  +  NO ask: $0.51  =  $0.99 total
Settlement pays: $1.00
Profit: $0.01/pair (1.01%)
```

### 2. Asymmetric Timing (the real edge)
Instead of buying both sides at once, buy each side at **different moments** when it gets temporarily cheap:
- Buy YES when YES dips (sentiment shifts bearish)
- Buy NO when NO dips (sentiment shifts bullish)
- Combined cost ends up well below $1.00

This captures **larger spreads** because you're exploiting volatility within the 15-min window.

## Setup

```bash
# Clone and enter directory
cd polymarket-arb-bot

# Install dependencies
pip install -r requirements.txt

# Copy config
cp .env.example .env
# Edit .env to adjust parameters (optional)

# Run the bot
python run.py
# or: python -m src.bot
```

## How It Works

1. **Market Discovery**: Scans Polymarket's Gamma API for active 15-min BTC/ETH/SOL up/down markets
2. **Orderbook Monitoring**: Fetches real-time orderbooks from the CLOB API (no auth needed)
3. **Arb Detection**: Checks if YES ask + NO ask < threshold (accounting for depth and fees)
4. **Sandbox Execution**: Simulates fills against real orderbook depth
5. **Settlement**: When markets expire, settles positions against actual outcomes
6. **P&L Tracking**: Full trade log, win rate, fee tracking, JSON export

## Project Structure

```
polymarket-arb-bot/
├── src/
│   ├── bot.py             # Main bot loop + strategy logic
│   ├── config.py          # Configuration from .env
│   ├── market_lookup.py   # Market discovery (Gamma + CLOB APIs)
│   ├── orderbook.py       # Orderbook fetching + analysis
│   └── sandbox.py         # Simulated trading engine + P&L
├── .env.example           # Configuration template
├── requirements.txt       # Dependencies
├── run.py                 # Entry point
└── README.md
```

## Key Parameters (.env)

| Param | Default | Description |
|-------|---------|-------------|
| `TARGET_PAIR_COST` | 0.99 | Max combined cost for pure arb trigger |
| `ASYM_TARGET_COST` | 0.97 | Target for asymmetric entries |
| `ORDER_SIZE` | 100 | Shares per leg |
| `SIM_BALANCE` | 1000 | Starting simulated balance |
| `ASSETS` | btc,eth,sol | Which assets to scan |
| `POLL_INTERVAL` | 1.0 | Seconds between orderbook scans |
| `TAKER_FEE_RATE` | 0.02 | Polymarket taker fee base rate |

## API Endpoints Used

All public, no authentication required:

- **Gamma API**: `https://gamma-api.polymarket.com/markets` — market discovery
- **CLOB API**: `https://clob.polymarket.com/book?token_id=...` — orderbooks
- **Market slugs**: `{asset}-updown-15m-{unix_timestamp}`

## Going Live

To transition from sandbox to real trading, you would need:
1. A Polymarket account with USDC on Polygon
2. `py-clob-client` package for authenticated order placement
3. Wallet private key + API credentials (see gabagool222's bot for auth setup)
4. Change sandbox fills to real `ClobClient.post_order()` calls

## Credits

Strategy based on analysis of:
- **distinct-baguette** — $448K profit, 26K+ trades on Polymarket 15-min crypto markets
- **gabagool22** — open-source implementation of the pure arb variant
- Community analysis by @thejayden, Biteye, and others

## Disclaimer

Educational purposes only. Trading involves risk. Past performance of other traders does not guarantee results.
