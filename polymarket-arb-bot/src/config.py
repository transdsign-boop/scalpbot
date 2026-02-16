"""Configuration loader from .env file."""
import os
from dotenv import load_dotenv

load_dotenv()

# CLOB API (public, no auth needed for orderbook reads)
CLOB_HOST = "https://clob.polymarket.com"
GAMMA_HOST = "https://gamma-api.polymarket.com"
CHAIN_ID = 137  # Polygon

# Trading params
TARGET_PAIR_COST = float(os.getenv("TARGET_PAIR_COST", "0.99"))
ORDER_SIZE = int(os.getenv("ORDER_SIZE", "500"))
SIM_BALANCE = float(os.getenv("SIM_BALANCE", "1000"))
ASSETS = [a.strip().lower() for a in os.getenv("ASSETS", "btc").split(",")]
POLL_INTERVAL = float(os.getenv("POLL_INTERVAL", "0.3"))
MIN_TIME_REMAINING = int(os.getenv("MIN_TIME_REMAINING", "60"))
TAKER_FEE_RATE = float(os.getenv("TAKER_FEE_RATE", "0.02"))
VERBOSE = os.getenv("VERBOSE", "false").lower() == "true"

# Web UI settings
WEB_ENABLED = os.getenv("WEB_ENABLED", "true").lower() == "true"
WEB_HOST = os.getenv("WEB_HOST", "0.0.0.0")
WEB_PORT = int(os.getenv("WEB_PORT", "8000"))
WEB_RELOAD = os.getenv("WEB_RELOAD", "false").lower() == "true"

# Asymmetric leg-in strategy
ASYM_ENABLED = os.getenv("ASYM_ENABLED", "false").lower() == "true"
ASYM_CAPITAL_RESERVE_PCT = float(os.getenv("ASYM_CAPITAL_RESERVE_PCT", "0.50"))
ASYM_LEG_CEILING = float(os.getenv("ASYM_LEG_CEILING", "0.48"))
ASYM_TARGET_COST = float(os.getenv("ASYM_TARGET_COST", "0.97"))
ASYM_MAX_ONESIDED = int(os.getenv("ASYM_MAX_ONESIDED", "2"))
ASYM_MAX_EXPOSURE_PCT = float(os.getenv("ASYM_MAX_EXPOSURE_PCT", "0.15"))
ASYM_ABANDON_TIMEOUT = int(os.getenv("ASYM_ABANDON_TIMEOUT", "300"))
ASYM_MIN_TIME_FOR_ENTRY = int(os.getenv("ASYM_MIN_TIME_FOR_ENTRY", "420"))
ASYM_STOPLOSS_PCT = float(os.getenv("ASYM_STOPLOSS_PCT", "0.85"))

# Live trading
LIVE_MODE = os.getenv("LIVE_MODE", "false").lower() == "true"
PRIVATE_KEY = os.getenv("PRIVATE_KEY", "")
POLYGON_RPC = os.getenv("POLYGON_RPC", "https://polygon-rpc.com")
LIVE_PRICE_BUFFER = float(os.getenv("LIVE_PRICE_BUFFER", "0.01"))
LIVE_BALANCE_REFRESH = int(os.getenv("LIVE_BALANCE_REFRESH", "30"))
LIVE_MAX_ORDER_VALUE = float(os.getenv("LIVE_MAX_ORDER_VALUE", "250.0"))
LIVE_DRY_RUN = False  # No dry-run mode — only sandbox or live
LIVE_ORDER_TIMEOUT = float(os.getenv("LIVE_ORDER_TIMEOUT", "5.0"))

# Proxy (residential proxy for bypassing Cloudflare on CLOB API)
PROXY_URL = os.getenv("PROXY_URL", "")

# Persistence
PERSIST_PATH = os.getenv("PERSIST_PATH", "/data/bot_state.json")
