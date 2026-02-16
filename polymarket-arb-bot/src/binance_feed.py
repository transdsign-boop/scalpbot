"""
Multi-Venue Price Feed
========================
Tracks real-time crypto prices from multiple exchanges for latency measurement.
Supports: Binance Spot, Binance Futures, Bybit Perps.

Perps typically lead spot which leads prediction markets.
Measuring the lag chain: perps → spot → Polymarket MM repricing.
"""

import json
import time
import threading
import logging
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Optional
from websocket import WebSocketApp

logger = logging.getLogger(__name__)

# Map our asset names to exchange symbol pairs
SYMBOL_MAP = {
    "btc": "btcusdt",
    "eth": "ethusdt",
    "sol": "solusdt",
    "xrp": "xrpusdt",
    "doge": "dogeusdt",
}
ASSET_MAP = {v: k for k, v in SYMBOL_MAP.items()}


@dataclass
class PriceMove:
    """A significant price move detected on an exchange."""
    source: str             # "binance_spot", "binance_futures", "bybit_perp"
    asset: str
    price: float
    prev_price: float
    change_pct: float       # absolute % change
    direction: int          # +1 up, -1 down
    timestamp: float        # time.time() when detected locally
    exchange_trade_ts: int  # exchange trade timestamp (ms)


@dataclass
class PriceTick:
    """A single price sample."""
    price: float
    timestamp: float
    exchange_ts: int


@dataclass
class AssetPriceState:
    """Rolling price state for one asset."""
    current: float = 0.0
    current_ts: float = 0.0
    current_exchange_ts: int = 0
    history: deque = field(default_factory=lambda: deque(maxlen=100))
    last_sample_ts: float = 0.0


class BaseFeed:
    """Base class for exchange price feeds."""

    MOVE_THRESHOLD_PCT = 0.015  # 0.015%

    def __init__(self, source: str, assets: list[str],
                 on_move: Callable[[PriceMove], None] = None):
        self.source = source
        self.assets = assets
        self.on_move = on_move
        self._state: dict[str, AssetPriceState] = {a: AssetPriceState() for a in self.assets}
        self._recent_moves: dict[str, deque] = {a: deque(maxlen=200) for a in self.assets}
        self._lock = threading.Lock()
        self._ws: Optional[WebSocketApp] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._connected = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    def start(self):
        self._running = True
        self._thread = threading.Thread(
            target=self._run, daemon=True, name=f"Feed-{self.source}")
        self._thread.start()

    def stop(self):
        self._running = False
        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass

    def get_price(self, asset: str) -> tuple[float, float]:
        with self._lock:
            s = self._state.get(asset)
            if s and s.current > 0:
                return s.current, s.current_ts
        return 0.0, 0.0

    def get_recent_moves(self, asset: str, within_seconds: float = 2.0) -> list[PriceMove]:
        cutoff = time.time() - within_seconds
        with self._lock:
            moves = self._recent_moves.get(asset, deque())
            return [m for m in moves if m.timestamp >= cutoff]

    def get_price_change(self, asset: str, lookback_seconds: float = 1.0) -> tuple[float, float]:
        cutoff = time.time() - lookback_seconds
        with self._lock:
            s = self._state.get(asset)
            if not s or s.current <= 0:
                return 0.0, 0
            oldest_price = s.current
            for tick in s.history:
                if tick.timestamp >= cutoff:
                    oldest_price = tick.price
                    break
            if oldest_price <= 0:
                return 0.0, 0
            change = (s.current - oldest_price) / oldest_price * 100
            direction = 1 if change > 0 else (-1 if change < 0 else 0)
            return abs(change), direction

    def _record_price(self, asset: str, price: float, exchange_ts: int):
        """Common price recording + move detection logic."""
        now = time.time()
        with self._lock:
            s = self._state.get(asset)
            if not s:
                return
            old_price = s.current
            s.current = price
            s.current_ts = now
            s.current_exchange_ts = exchange_ts

            if now - s.last_sample_ts >= 0.1:
                s.history.append(PriceTick(
                    price=price, timestamp=now, exchange_ts=exchange_ts))
                s.last_sample_ts = now

            if old_price > 0:
                ref_price = old_price
                cutoff_1s = now - 1.0
                for tick in s.history:
                    if tick.timestamp >= cutoff_1s:
                        ref_price = tick.price
                        break

                if ref_price > 0:
                    change_pct = (price - ref_price) / ref_price * 100
                    if abs(change_pct) >= self.MOVE_THRESHOLD_PCT:
                        move = PriceMove(
                            source=self.source,
                            asset=asset,
                            price=price,
                            prev_price=ref_price,
                            change_pct=abs(change_pct),
                            direction=1 if change_pct > 0 else -1,
                            timestamp=now,
                            exchange_trade_ts=exchange_ts,
                        )
                        self._recent_moves[asset].append(move)
                        if self.on_move:
                            try:
                                self.on_move(move)
                            except Exception:
                                pass

    def _run(self):
        raise NotImplementedError

    def _on_error(self, ws, error):
        logger.warning(f"[{self.source.upper()}] WS error: {error}")

    def _on_close(self, ws, close_status, close_msg):
        self._connected = False
        if self._running:
            logger.info(f"[{self.source.upper()}] Disconnected: {close_status} {close_msg}")


class BinanceFeed(BaseFeed):
    """Binance Spot aggTrade stream."""

    def __init__(self, assets=None, on_move=None):
        super().__init__("binance_spot", assets or ["btc", "eth", "sol"], on_move)

    def _run(self):
        symbols = [SYMBOL_MAP[a] for a in self.assets if a in SYMBOL_MAP]
        streams = "/".join(f"{s}@aggTrade" for s in symbols)
        url = f"wss://stream.binance.com:9443/stream?streams={streams}"

        while self._running:
            try:
                self._ws = WebSocketApp(
                    url,
                    on_message=self._on_message,
                    on_error=self._on_error,
                    on_close=self._on_close,
                    on_open=self._on_open,
                )
                self._ws.run_forever(ping_interval=30, ping_timeout=10)
            except Exception as e:
                logger.warning(f"[BINANCE SPOT] Connection error: {e}")
            if self._running:
                self._connected = False
                time.sleep(2)

    def _on_open(self, ws):
        self._connected = True
        assets_str = ", ".join(a.upper() for a in self.assets)
        print(f"  [BINANCE SPOT] Connected — tracking {assets_str}")

    def _on_message(self, ws, raw_msg):
        try:
            msg = json.loads(raw_msg)
            data = msg.get("data")
            if not data:
                return
            symbol = data.get("s", "").lower()
            asset = ASSET_MAP.get(symbol)
            if not asset:
                return
            self._record_price(asset, float(data["p"]), data.get("T", 0))
        except (KeyError, ValueError, TypeError):
            pass


class BinanceFuturesFeed(BaseFeed):
    """Binance USDT-M Futures aggTrade stream."""

    def __init__(self, assets=None, on_move=None):
        super().__init__("binance_futures", assets or ["btc", "eth", "sol"], on_move)

    def _run(self):
        symbols = [SYMBOL_MAP[a] for a in self.assets if a in SYMBOL_MAP]
        streams = "/".join(f"{s}@aggTrade" for s in symbols)
        url = f"wss://fstream.binance.com/stream?streams={streams}"

        while self._running:
            try:
                self._ws = WebSocketApp(
                    url,
                    on_message=self._on_message,
                    on_error=self._on_error,
                    on_close=self._on_close,
                    on_open=self._on_open,
                )
                self._ws.run_forever(ping_interval=30, ping_timeout=10)
            except Exception as e:
                logger.warning(f"[BINANCE FUTURES] Connection error: {e}")
            if self._running:
                self._connected = False
                time.sleep(2)

    def _on_open(self, ws):
        self._connected = True
        assets_str = ", ".join(a.upper() for a in self.assets)
        print(f"  [BINANCE FUTURES] Connected — tracking {assets_str}")

    def _on_message(self, ws, raw_msg):
        try:
            msg = json.loads(raw_msg)
            data = msg.get("data")
            if not data:
                return
            symbol = data.get("s", "").lower()
            asset = ASSET_MAP.get(symbol)
            if not asset:
                return
            self._record_price(asset, float(data["p"]), data.get("T", 0))
        except (KeyError, ValueError, TypeError):
            pass


# Bybit symbol mapping (same names but uppercase format in messages)
BYBIT_SYMBOL_MAP = {
    "btc": "BTCUSDT",
    "eth": "ETHUSDT",
    "sol": "SOLUSDT",
    "xrp": "XRPUSDT",
    "doge": "DOGEUSDT",
}
BYBIT_ASSET_MAP = {v: k for k, v in BYBIT_SYMBOL_MAP.items()}


class BybitFeed(BaseFeed):
    """Bybit USDT Perpetual public trade stream."""

    def __init__(self, assets=None, on_move=None):
        super().__init__("bybit_perp", assets or ["btc", "eth", "sol"], on_move)

    def _run(self):
        url = "wss://stream.bybit.com/v5/public/linear"

        while self._running:
            try:
                self._ws = WebSocketApp(
                    url,
                    on_message=self._on_message,
                    on_error=self._on_error,
                    on_close=self._on_close,
                    on_open=self._on_open,
                )
                self._ws.run_forever(ping_interval=20, ping_timeout=10)
            except Exception as e:
                logger.warning(f"[BYBIT] Connection error: {e}")
            if self._running:
                self._connected = False
                time.sleep(2)

    def _on_open(self, ws):
        self._connected = True
        # Subscribe to trade streams
        symbols = [BYBIT_SYMBOL_MAP[a] for a in self.assets if a in BYBIT_SYMBOL_MAP]
        args = [f"publicTrade.{s}" for s in symbols]
        sub_msg = json.dumps({"op": "subscribe", "args": args})
        ws.send(sub_msg)
        assets_str = ", ".join(a.upper() for a in self.assets)
        print(f"  [BYBIT PERP] Connected — tracking {assets_str}")

    def _on_message(self, ws, raw_msg):
        try:
            msg = json.loads(raw_msg)

            # Handle subscription confirmation
            if msg.get("op") == "subscribe":
                return

            # Handle pong
            if msg.get("op") == "pong":
                return

            topic = msg.get("topic", "")
            if not topic.startswith("publicTrade."):
                return

            trades = msg.get("data", [])
            for trade in trades:
                symbol = trade.get("s", "")
                asset = BYBIT_ASSET_MAP.get(symbol)
                if not asset:
                    continue
                price = float(trade["p"])
                ts = trade.get("T", 0)
                self._record_price(asset, price, ts)

        except (KeyError, ValueError, TypeError, json.JSONDecodeError):
            pass


class MultiVenueFeed:
    """
    Aggregates price feeds from multiple exchanges.
    Provides a unified interface for getting prices and recent moves.
    """

    def __init__(self, assets: list[str], on_move: Callable[[PriceMove], None] = None):
        self.assets = assets
        self._on_move = on_move

        self.spot = BinanceFeed(assets=assets, on_move=on_move)
        self.futures = BinanceFuturesFeed(assets=assets, on_move=on_move)
        self.bybit = BybitFeed(assets=assets, on_move=on_move)

        self._feeds = [self.spot, self.futures, self.bybit]

    @property
    def on_move(self):
        return self._on_move

    @on_move.setter
    def on_move(self, callback):
        """Propagate on_move callback to all sub-feeds."""
        self._on_move = callback
        for feed in self._feeds:
            feed.on_move = callback

    def start(self):
        for feed in self._feeds:
            feed.start()

    def stop(self):
        for feed in self._feeds:
            feed.stop()

    @property
    def is_connected(self) -> bool:
        return any(f.is_connected for f in self._feeds)

    def get_price(self, asset: str) -> tuple[float, float]:
        """Get freshest price across all venues."""
        best_price, best_ts = 0.0, 0.0
        for feed in self._feeds:
            price, ts = feed.get_price(asset)
            if ts > best_ts:
                best_price, best_ts = price, ts
        return best_price, best_ts

    def get_price_change(self, asset: str, lookback_seconds: float = 1.0) -> tuple[float, float]:
        """Get largest price change across all venues."""
        max_change, max_dir = 0.0, 0
        for feed in self._feeds:
            change, direction = feed.get_price_change(asset, lookback_seconds)
            if change > max_change:
                max_change, max_dir = change, direction
        return max_change, max_dir

    def get_recent_moves(self, asset: str, within_seconds: float = 2.0) -> list[PriceMove]:
        """Get all recent moves across all venues, sorted by timestamp."""
        all_moves = []
        for feed in self._feeds:
            all_moves.extend(feed.get_recent_moves(asset, within_seconds))
        all_moves.sort(key=lambda m: m.timestamp)
        return all_moves

    def connection_status(self) -> dict:
        return {f.source: f.is_connected for f in self._feeds}
