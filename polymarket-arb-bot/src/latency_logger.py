"""
Latency Logger
================
Measures the repricing lag between exchange price moves and
Polymarket orderbook adjustments.

Tracks moves from multiple venues (Binance spot, Binance futures, Bybit perps)
to determine which venue leads Polymarket MM repricing.

Logs to /data/latency_log.jsonl for offline analysis.
"""

import json
import time
import threading
import logging
import os
from collections import deque, defaultdict
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

LOG_PATH = os.getenv("LATENCY_LOG_PATH", "/data/latency_log.jsonl")
MAX_LOG_SIZE = 10 * 1024 * 1024  # 10MB cap


@dataclass
class BookState:
    """Snapshot of a Polymarket market's book at a point in time."""
    yes_ask: Optional[float]
    no_ask: Optional[float]
    combined: Optional[float]
    timestamp: float


class LatencyLogger:
    """
    Correlates exchange price moves with Polymarket book changes.

    Tracks moves from multiple sources (binance_spot, binance_futures, bybit_perp)
    and measures which venue's moves correlate best with book adjustments.
    """

    def __init__(self, feed):
        """
        Args:
            feed: MultiVenueFeed or any feed with get_price/get_price_change methods
        """
        self.feed = feed
        self._prev_books: dict[str, BookState] = {}
        self._lock = threading.Lock()
        self._log_file = None
        self._log_lock = threading.Lock()

        # Pending moves per source per asset
        # source -> asset -> deque of move dicts
        self._pending_moves: dict[str, dict[str, deque]] = {}

        # Stats per source
        self.total_book_changes = 0
        self.total_correlated = 0
        self.lag_samples: deque = deque(maxlen=500)
        # Per-source lag samples
        self._source_lags: dict[str, deque] = defaultdict(lambda: deque(maxlen=500))
        self._source_correlated: dict[str, int] = defaultdict(int)

        self._open_log()

    def _open_log(self):
        try:
            os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
            self._log_file = open(LOG_PATH, "a", buffering=1)
            logger.info(f"[LATENCY] Logging to {LOG_PATH}")
        except Exception as e:
            logger.warning(f"[LATENCY] Could not open log file: {e}")

    def _write_log(self, entry: dict):
        if not self._log_file:
            return
        with self._log_lock:
            try:
                self._log_file.write(json.dumps(entry) + "\n")
                # Rotate if file exceeds size cap
                if self._log_file.tell() > MAX_LOG_SIZE:
                    self._log_file.close()
                    try:
                        os.remove(LOG_PATH)
                    except OSError:
                        pass
                    self._log_file = open(LOG_PATH, "a", buffering=1)
            except Exception:
                pass

    def on_exchange_move(self, move):
        """Called when any exchange detects a significant price move."""
        source = move.source
        asset = move.asset
        with self._lock:
            if source not in self._pending_moves:
                self._pending_moves[source] = {}
            if asset not in self._pending_moves[source]:
                self._pending_moves[source][asset] = deque(maxlen=50)
            self._pending_moves[source][asset].append({
                "timestamp": move.timestamp,
                "price": move.price,
                "prev_price": move.prev_price,
                "direction": move.direction,
                "change_pct": move.change_pct,
                "exchange_ts": move.exchange_trade_ts,
                "source": source,
            })

        self._write_log({
            "type": "exchange_move",
            "ts": time.time(),
            "source": source,
            "asset": asset,
            "price": move.price,
            "prev_price": move.prev_price,
            "change_pct": round(move.change_pct, 4),
            "direction": move.direction,
        })

    def on_book_update(self, slug: str, asset: str,
                       yes_ask: Optional[float], no_ask: Optional[float]):
        """Called on every Polymarket book update."""
        now = time.time()
        combined = None
        if yes_ask is not None and no_ask is not None:
            combined = round(yes_ask + no_ask, 4)

        new_state = BookState(
            yes_ask=yes_ask, no_ask=no_ask,
            combined=combined, timestamp=now)

        with self._lock:
            prev = self._prev_books.get(slug)
            self._prev_books[slug] = new_state

        if prev is None:
            return

        yes_changed = prev.yes_ask != yes_ask
        no_changed = prev.no_ask != no_ask
        if not yes_changed and not no_changed:
            return

        self.total_book_changes += 1

        # Get freshest price from all venues
        price, price_ts = self.feed.get_price(asset)
        change_1s, dir_1s = self.feed.get_price_change(asset, 1.0)
        change_2s, dir_2s = self.feed.get_price_change(asset, 2.0)

        # Find the EARLIEST matching move across ALL sources
        best_match = None
        best_lag = float('inf')
        with self._lock:
            for source, asset_moves in self._pending_moves.items():
                pending = asset_moves.get(asset, deque())
                for move_data in reversed(pending):
                    age = now - move_data["timestamp"]
                    if age > 5.0:
                        break
                    if age < best_lag:
                        best_lag = age
                        best_match = move_data
                        break

        if best_match:
            lag_ms = round(best_lag * 1000, 1)
            self.total_correlated += 1
            self.lag_samples.append(lag_ms)
            src = best_match["source"]
            self._source_lags[src].append(lag_ms)
            self._source_correlated[src] += 1

        entry = {
            "type": "book_change",
            "ts": now,
            "slug": slug,
            "asset": asset,
            "old_yes_ask": prev.yes_ask,
            "new_yes_ask": yes_ask,
            "old_no_ask": prev.no_ask,
            "new_no_ask": no_ask,
            "old_combined": prev.combined,
            "new_combined": combined,
            "exchange_price": price,
            "exchange_change_1s": round(change_1s, 4),
            "exchange_dir_1s": dir_1s,
            "exchange_change_2s": round(change_2s, 4),
        }

        if best_match:
            entry["correlated_move"] = {
                "source": best_match["source"],
                "lag_ms": lag_ms,
                "move_pct": best_match["change_pct"],
                "move_direction": best_match["direction"],
                "move_price": best_match["price"],
            }

        self._write_log(entry)

    def get_stats(self) -> dict:
        """Get summary statistics for the API, including per-source breakdown."""
        lags = list(self.lag_samples)
        overall = self._compute_lag_stats(lags)

        # Per-source stats
        per_source = {}
        for source in ["binance_spot", "binance_futures", "bybit_perp"]:
            src_lags = list(self._source_lags.get(source, []))
            stats = self._compute_lag_stats(src_lags)
            stats["correlated"] = self._source_correlated.get(source, 0)
            per_source[source] = stats

        # Connection status
        connections = {}
        if hasattr(self.feed, 'connection_status'):
            connections = self.feed.connection_status()
        else:
            connections = {"binance_spot": self.feed.is_connected}

        return {
            "total_book_changes": self.total_book_changes,
            "total_correlated": self.total_correlated,
            **overall,
            "per_source": per_source,
            "connections": connections,
        }

    def _compute_lag_stats(self, lags: list) -> dict:
        if lags:
            s = sorted(lags)
            return {
                "samples": len(s),
                "avg_lag_ms": round(sum(s) / len(s), 1),
                "p50_lag_ms": round(s[len(s) // 2], 1),
                "p90_lag_ms": round(s[int(len(s) * 0.9)], 1),
                "min_lag_ms": round(s[0], 1),
                "max_lag_ms": round(s[-1], 1),
            }
        return {"samples": 0, "avg_lag_ms": 0, "p50_lag_ms": 0,
                "p90_lag_ms": 0, "min_lag_ms": 0, "max_lag_ms": 0}

    def close(self):
        if self._log_file:
            self._log_file.close()
