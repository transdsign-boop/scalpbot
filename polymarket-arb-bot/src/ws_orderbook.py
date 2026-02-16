"""
WebSocket Orderbook Manager
============================
Maintains real-time local orderbook replicas via Polymarket's WebSocket feed.
Replaces REST polling for ~20x faster reaction time.

WebSocket endpoint: wss://ws-subscriptions-clob.polymarket.com/ws/market
No authentication required for market data.
"""

import json
import time
import threading
import logging
from typing import Callable, Optional
from websocket import WebSocketApp
from .orderbook import OrderBook, BookLevel, MarketBooks

logger = logging.getLogger(__name__)

WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
PING_INTERVAL = 10  # seconds
MAX_RECONNECT_DELAY = 30  # seconds


class LiveBookManager:
    """
    Maintains real-time orderbooks for subscribed tokens.
    On every book change, fires a callback so the bot can react instantly.
    """

    def __init__(self, on_update: Callable[[str], None]):
        """
        Args:
            on_update: Called with token_id whenever a book changes.
        """
        self.on_update = on_update
        self.books: dict[str, OrderBook] = {}  # token_id -> OrderBook
        self._ws: Optional[WebSocketApp] = None
        self._ws_thread: Optional[threading.Thread] = None
        self._ping_thread: Optional[threading.Thread] = None
        self._subscribed_ids: set[str] = set()
        self._lock = threading.Lock()
        self._connected = False
        self._running = False
        self._reconnect_count = 0

    def _make_ws(self) -> WebSocketApp:
        """Create a new WebSocketApp with proper headers."""
        return WebSocketApp(
            WS_URL,
            on_open=self._on_open,
            on_message=self._on_message,
            on_error=self._on_error,
            on_close=self._on_close,
            header={"Origin": "https://polymarket.com"},
        )

    def start(self):
        """Start WebSocket connection in background thread."""
        self._running = True
        self._ws = self._make_ws()
        self._ws_thread = threading.Thread(
            target=self._run_ws, daemon=True, name="ws-orderbook"
        )
        self._ws_thread.start()

    def _run_ws(self):
        """Run WebSocket with auto-reconnect and exponential backoff."""
        # Wait until we have something to subscribe to — connecting with
        # no subscriptions causes the server to immediately close the connection.
        while self._running and not self._subscribed_ids:
            time.sleep(0.5)

        while self._running:
            try:
                logger.info(f"[WS] Connecting to {WS_URL} "
                            f"(attempt #{self._reconnect_count + 1}, "
                            f"{len(self._subscribed_ids)} subs)")
                self._ws.run_forever(ping_interval=0)
            except Exception as e:
                logger.warning(f"[WS] run_forever exception: {type(e).__name__}: {e}")
            if self._running:
                self._connected = False
                self._reconnect_count += 1
                delay = min(2 ** self._reconnect_count, MAX_RECONNECT_DELAY)
                logger.info(f"[WS] Reconnecting in {delay}s (attempt #{self._reconnect_count})")
                time.sleep(delay)
                self._ws = self._make_ws()

    def stop(self):
        """Stop WebSocket connection."""
        self._running = False
        if self._ws:
            self._ws.close()

    def subscribe(self, token_ids: list[str]):
        """Subscribe to orderbook updates for given token IDs."""
        new_ids = [tid for tid in token_ids if tid not in self._subscribed_ids]
        if not new_ids:
            return

        self._subscribed_ids.update(new_ids)

        if self._connected and self._ws:
            # Subscribe to new tokens on existing connection
            msg = json.dumps({
                "assets_ids": new_ids,
                "type": "market",
            })
            try:
                self._ws.send(msg)
                print(f"  [WS] Subscribed to {len(new_ids)} new tokens")
            except Exception as e:
                print(f"  [WS] Subscribe error: {e}")

    def unsubscribe(self, token_ids: list[str]):
        """Unsubscribe from token IDs."""
        ids_to_remove = [tid for tid in token_ids if tid in self._subscribed_ids]
        if not ids_to_remove:
            return

        self._subscribed_ids -= set(ids_to_remove)
        with self._lock:
            for tid in ids_to_remove:
                self.books.pop(tid, None)

        if self._connected and self._ws:
            msg = json.dumps({
                "assets_ids": ids_to_remove,
                "operation": "unsubscribe",
            })
            try:
                self._ws.send(msg)
            except Exception:
                pass

    def get_books(self, yes_token_id: str, no_token_id: str) -> Optional[MarketBooks]:
        """Get current MarketBooks from local replica. Returns None if not ready."""
        with self._lock:
            yes_book = self.books.get(yes_token_id)
            no_book = self.books.get(no_token_id)
        if yes_book and no_book:
            return MarketBooks(yes_book=yes_book, no_book=no_book)
        return None

    @property
    def is_connected(self) -> bool:
        return self._connected

    # ── WebSocket callbacks ──────────────────────────────────

    def _on_open(self, ws):
        self._connected = True
        self._reconnect_count = 0
        logger.info(f"[WS] Connected to {WS_URL}")
        print(f"  [WS] Connected to {WS_URL}")

        # Subscribe to all tracked tokens
        if self._subscribed_ids:
            msg = json.dumps({
                "assets_ids": list(self._subscribed_ids),
                "type": "market",
            })
            ws.send(msg)
            logger.info(f"[WS] Subscribed to {len(self._subscribed_ids)} tokens")
            print(f"  [WS] Subscribed to {len(self._subscribed_ids)} tokens")

        # Start application-level PING keepalive (Polymarket expects text "PING")
        self._ping_thread = threading.Thread(
            target=self._keepalive, daemon=True, name="ws-ping"
        )
        self._ping_thread.start()

    def _on_message(self, ws, message):
        if message == "PONG":
            return

        try:
            data = json.loads(message)
        except json.JSONDecodeError:
            return

        # Handle both single messages and arrays of messages
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    self._dispatch(item)
        elif isinstance(data, dict):
            self._dispatch(data)

    def _dispatch(self, data: dict):
        event_type = data.get("event_type")
        if event_type == "book":
            self._handle_book_snapshot(data)
        elif event_type == "price_change":
            self._handle_price_change(data)

    def _on_error(self, ws, error):
        logger.warning(f"[WS] Error: {type(error).__name__}: {error}")
        print(f"  [WS] Error: {type(error).__name__}: {error}")

    def _on_close(self, ws, close_code, close_msg):
        self._connected = False
        if self._running:
            logger.info(f"[WS] Disconnected (code={close_code}, msg={close_msg})")
            print(f"  [WS] Disconnected (code={close_code}, msg={close_msg})")

    def _keepalive(self):
        """Send application-level PING text every 10s (Polymarket expects this)."""
        while self._running and self._connected:
            try:
                if self._ws and self._ws.sock and self._ws.sock.connected:
                    self._ws.send("PING")
            except Exception:
                break
            time.sleep(PING_INTERVAL)

    # ── Message handlers ─────────────────────────────────────

    def _handle_book_snapshot(self, data):
        """Full orderbook snapshot — replace entire book."""
        asset_id = data.get("asset_id")
        if not asset_id or asset_id not in self._subscribed_ids:
            return

        bids = []
        for b in data.get("buys", []):
            bids.append(BookLevel(
                price=float(b.get("price", 0)),
                size=float(b.get("size", 0)),
            ))

        asks = []
        for a in data.get("sells", []):
            asks.append(BookLevel(
                price=float(a.get("price", 0)),
                size=float(a.get("size", 0)),
            ))

        bids.sort(key=lambda x: x.price)
        asks.sort(key=lambda x: x.price)

        with self._lock:
            self.books[asset_id] = OrderBook(
                token_id=asset_id, bids=bids, asks=asks
            )

        # Notify bot
        self.on_update(asset_id)

    def _handle_price_change(self, data):
        """Incremental update — update specific price levels."""
        for change in data.get("price_changes", []):
            asset_id = change.get("asset_id")
            if not asset_id or asset_id not in self._subscribed_ids:
                continue

            price = float(change.get("price", 0))
            size = float(change.get("size", 0))
            side = change.get("side", "").upper()

            with self._lock:
                book = self.books.get(asset_id)
                if not book:
                    continue

                if side == "BUY":
                    self._update_level(book.bids, price, size)
                elif side == "SELL":
                    self._update_level(book.asks, price, size)

            # Notify bot
            self.on_update(asset_id)

    def _update_level(self, levels: list[BookLevel], price: float, new_size: float):
        """Update or insert a price level. Remove if size is 0."""
        for i, level in enumerate(levels):
            if abs(level.price - price) < 1e-10:
                if new_size <= 0:
                    levels.pop(i)
                else:
                    level.size = new_size
                return

        # Not found — insert in sorted order if size > 0
        if new_size > 0:
            new_level = BookLevel(price=price, size=new_size)
            # Binary insert to maintain sort
            lo, hi = 0, len(levels)
            while lo < hi:
                mid = (lo + hi) // 2
                if levels[mid].price < price:
                    lo = mid + 1
                else:
                    hi = mid
            levels.insert(lo, new_level)
