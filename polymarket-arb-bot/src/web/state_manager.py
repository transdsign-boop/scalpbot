"""
Thread-safe state management for bot data.
Bridges between bot execution thread and web server.
"""

import threading
import queue
import time
import copy
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Any


@dataclass
class StateSnapshot:
    """Complete snapshot of bot state at a point in time."""
    # Bot status
    scan_count: int = 0
    arb_detections: int = 0
    balance: float = 0.0
    starting_balance: float = 0.0
    total_pnl: float = 0.0
    total_fees: float = 0.0

    # Markets and orderbooks
    markets: Dict[str, Any] = field(default_factory=dict)

    # Positions
    positions: Dict[str, Any] = field(default_factory=dict)

    # Trade history
    recent_fills: List[Dict] = field(default_factory=list)
    recent_results: List[Dict] = field(default_factory=list)

    # Asymmetric strategy states
    asymmetric_states: Dict[str, Any] = field(default_factory=dict)

    # Error log
    recent_errors: List[Dict] = field(default_factory=list)

    # PnL history (server-side, survives page refresh)
    pnl_history: List[Dict] = field(default_factory=list)

    # Mode
    mode: str = "sandbox"  # "sandbox", "live", "live_dryrun"

    # Strategy toggles
    asym_enabled: bool = True
    mm_enabled: bool = False

    # Bot running state
    bot_running: bool = True
    bot_started_at: float = field(default_factory=time.time)

    # Activity log (unified event stream)
    recent_activity: List[Dict] = field(default_factory=list)

    # Detected opportunities
    recent_opportunities: List[Dict] = field(default_factory=list)

    # Last trade latency
    last_trade_latency: Dict[str, Any] = field(default_factory=dict)

    # Config summary
    config: Dict[str, Any] = field(default_factory=dict)

    # Metadata
    last_update: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return asdict(self)


class StateManager:
    """
    Thread-safe state storage and update queue.

    The bot thread writes state updates, web server reads them.
    Uses RLock for thread-safe access and a queue for real-time updates.
    """

    def __init__(self, max_fills: int = 100, max_results: int = 50):
        """
        Initialize state manager.

        Args:
            max_fills: Maximum number of recent fills to keep
            max_results: Maximum number of recent results to keep
        """
        self._lock = threading.RLock()
        self._state = StateSnapshot()
        self._update_queue = queue.Queue(maxsize=1000)
        self.max_fills = max_fills
        self.max_results = max_results

    # =================================================================
    # STATE UPDATES (called by bot thread)
    # =================================================================

    def update_scan_status(self, scan_count: int, arb_detections: int,
                          balance: float, total_pnl: float, total_fees: float):
        """Update overall bot status."""
        with self._lock:
            self._state.scan_count = scan_count
            self._state.arb_detections = arb_detections
            self._state.balance = balance
            self._state.total_pnl = total_pnl
            self._state.total_fees = total_fees
            self._state.last_update = time.time()

        self._enqueue_update("scan_update", {
            "scan_count": scan_count,
            "arb_detections": arb_detections,
            "balance": balance,
            "total_pnl": total_pnl,
            "total_fees": total_fees
        })

    def update_market(self, market_slug: str, market_data: Dict[str, Any]):
        """Update market information including orderbooks."""
        with self._lock:
            self._state.markets[market_slug] = {
                **market_data,
                "last_update": time.time()
            }
            self._state.last_update = time.time()

        self._enqueue_update("market_update", {
            "market_slug": market_slug,
            **market_data
        })

    def remove_market(self, market_slug: str):
        """Remove expired/inactive market."""
        with self._lock:
            if market_slug in self._state.markets:
                del self._state.markets[market_slug]
            if market_slug in self._state.asymmetric_states:
                del self._state.asymmetric_states[market_slug]
            self._state.last_update = time.time()

    def update_position(self, market_slug: str, position_data: Dict[str, Any]):
        """Update position for a market."""
        with self._lock:
            self._state.positions[market_slug] = {
                **position_data,
                "last_update": time.time()
            }
            self._state.last_update = time.time()

        self._enqueue_update("position_update", {
            "market_slug": market_slug,
            **position_data
        })

    def remove_position(self, market_slug: str):
        """Remove closed position."""
        with self._lock:
            if market_slug in self._state.positions:
                del self._state.positions[market_slug]
            self._state.last_update = time.time()

    def add_fill(self, fill_data: Dict[str, Any]):
        """Add a new trade fill."""
        with self._lock:
            self._state.recent_fills.insert(0, fill_data)
            # Keep only most recent fills
            if len(self._state.recent_fills) > self.max_fills:
                self._state.recent_fills = self._state.recent_fills[:self.max_fills]
            self._state.last_update = time.time()

        self._enqueue_update("fill_update", fill_data)

    def add_result(self, result_data: Dict[str, Any]):
        """Add a settled trade result."""
        with self._lock:
            self._state.recent_results.insert(0, result_data)
            # Keep only most recent results
            if len(self._state.recent_results) > self.max_results:
                self._state.recent_results = self._state.recent_results[:self.max_results]
            self._state.last_update = time.time()

        self._enqueue_update("result_update", result_data)

    def update_asymmetric_state(self, market_slug: str, asym_data: Dict[str, Any]):
        """Update asymmetric strategy state for a market."""
        with self._lock:
            self._state.asymmetric_states[market_slug] = {
                **asym_data,
                "last_update": time.time()
            }
            self._state.last_update = time.time()

        self._enqueue_update("asymmetric_update", {
            "market_slug": market_slug,
            **asym_data
        })

    def set_starting_balance(self, balance: float):
        """Set the starting balance (called once at init)."""
        with self._lock:
            self._state.starting_balance = balance

    def set_mode(self, mode: str):
        """Set the engine mode (sandbox/live/live_dryrun)."""
        with self._lock:
            self._state.mode = mode

    def set_asym_enabled(self, enabled: bool):
        """Toggle the asymmetric strategy on/off at runtime."""
        with self._lock:
            self._state.asym_enabled = enabled

    def set_mm_enabled(self, enabled: bool):
        """Toggle market maker mode on/off at runtime."""
        with self._lock:
            self._state.mm_enabled = enabled

    def set_pnl_history(self, history: list):
        """Set the full PnL history (called on startup sync)."""
        with self._lock:
            self._state.pnl_history = list(history)

    def append_pnl_point(self, point: dict):
        """Append a single PnL data point. Capped at 500."""
        with self._lock:
            self._state.pnl_history.append(point)
            if len(self._state.pnl_history) > 500:
                self._state.pnl_history = self._state.pnl_history[-500:]

    def add_error(self, error_data: dict):
        """Add an error entry to the log. Thread-safe, capped at 50."""
        entry = {
            "timestamp": time.time(),
            **error_data,
        }
        with self._lock:
            self._state.recent_errors.insert(0, entry)
            if len(self._state.recent_errors) > 50:
                self._state.recent_errors = self._state.recent_errors[:50]

        self._enqueue_update("error", entry)

    def set_bot_running(self, running: bool):
        """Update bot running state. Resets bot_started_at on start."""
        with self._lock:
            self._state.bot_running = running
            if running:
                self._state.bot_started_at = time.time()

    def add_activity(self, event_type: str, message: str, details: Dict = None):
        """Append to activity log. Thread-safe, capped at 200."""
        entry = {
            "timestamp": time.time(),
            "type": event_type,
            "message": message,
            "details": details or {},
        }
        with self._lock:
            self._state.recent_activity.insert(0, entry)
            if len(self._state.recent_activity) > 200:
                self._state.recent_activity = self._state.recent_activity[:200]

    def add_opportunity(self, opportunity: Dict):
        """Append to opportunities list. Thread-safe, capped at 50."""
        entry = {
            "timestamp": time.time(),
            **opportunity,
        }
        with self._lock:
            self._state.recent_opportunities.insert(0, entry)
            if len(self._state.recent_opportunities) > 50:
                self._state.recent_opportunities = self._state.recent_opportunities[:50]

    def set_last_trade_latency(self, data: Dict):
        """Store latest trade timing data."""
        with self._lock:
            self._state.last_trade_latency = data

    def set_config(self, data: Dict):
        """Store config summary for display."""
        with self._lock:
            self._state.config = data

    def reset(self, starting_balance: float = None):
        """Reset all state for a fresh start."""
        with self._lock:
            new_balance = starting_balance or self._state.starting_balance
            self._state = StateSnapshot()
            self._state.starting_balance = new_balance
            self._state.balance = new_balance
            self._state.recent_errors = []
            # Drain the update queue
            while not self._update_queue.empty():
                try:
                    self._update_queue.get_nowait()
                except:
                    break

    # =================================================================
    # STATE READS (called by web server)
    # =================================================================

    def get_snapshot(self) -> StateSnapshot:
        """Get a deep copy of current state."""
        with self._lock:
            return copy.deepcopy(self._state)

    def get_status(self) -> dict:
        """Get current bot status."""
        with self._lock:
            return {
                "scan_count": self._state.scan_count,
                "arb_detections": self._state.arb_detections,
                "balance": self._state.balance,
                "starting_balance": self._state.starting_balance,
                "total_pnl": self._state.total_pnl,
                "total_fees": self._state.total_fees,
                "active_markets": len(self._state.markets),
                "open_positions": len(self._state.positions),
                "mode": self._state.mode,
                "last_update": self._state.last_update
            }

    def get_markets(self) -> List[dict]:
        """Get all active markets."""
        with self._lock:
            return list(self._state.markets.values())

    def get_positions(self) -> List[dict]:
        """Get all open positions (includes market_slug in each entry)."""
        with self._lock:
            result = []
            for slug, pos_data in self._state.positions.items():
                result.append({"market_slug": slug, **pos_data})
            return result

    def get_trades(self) -> dict:
        """Get recent fills and results."""
        with self._lock:
            return {
                "fills": self._state.recent_fills.copy(),
                "results": self._state.recent_results.copy()
            }

    def get_asymmetric_states(self) -> dict:
        """Get all asymmetric strategy states."""
        with self._lock:
            return copy.deepcopy(self._state.asymmetric_states)

    # =================================================================
    # UPDATE QUEUE (for real-time WebSocket broadcasts)
    # =================================================================

    def _enqueue_update(self, update_type: str, data: dict):
        """Add update to queue for WebSocket broadcasting."""
        try:
            self._update_queue.put_nowait({
                "type": update_type,
                "timestamp": time.time(),
                "data": data
            })
        except queue.Full:
            # If queue is full, drop oldest update
            try:
                self._update_queue.get_nowait()
                self._update_queue.put_nowait({
                    "type": update_type,
                    "timestamp": time.time(),
                    "data": data
                })
            except:
                pass

    def get_update(self, timeout: float = 0.1) -> Optional[dict]:
        """
        Get next update from queue (blocking with timeout).

        Returns None if no update available within timeout.
        Used by WebSocket handler to get real-time updates.
        """
        try:
            return self._update_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def has_updates(self) -> bool:
        """Check if there are pending updates."""
        return not self._update_queue.empty()
