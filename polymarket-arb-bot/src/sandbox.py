"""
Trading Engine Base + Sandbox
==============================
BaseEngine: shared persistence, position tracking, settlement, state sync.
SandboxEngine: simulated order execution against real orderbook data.
"""

import time
import json
import os
import uuid
import random
import logging
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Optional
from .orderbook import MarketBooks, compute_taker_fee
from . import config

logger = logging.getLogger(__name__)


@dataclass
class SimulatedFill:
    """Record of a fill (simulated or real)."""
    timestamp: float
    market_slug: str
    asset: str
    side: str          # "yes" or "no"
    action: str        # "buy" or "sell"
    price: float       # avg fill price
    size: float        # shares filled
    cost: float        # total cost (price * size)
    fee: float         # taker fee
    sign_ms: float = 0.0   # order signing latency
    post_ms: float = 0.0   # HTTP POST latency
    total_ms: float = 0.0  # total order latency


@dataclass
class Position:
    """Open position in a market."""
    market_slug: str
    asset: str
    yes_shares: float = 0
    no_shares: float = 0
    yes_avg_cost: float = 0
    no_avg_cost: float = 0
    total_invested: float = 0
    last_fill_time: float = 0.0  # monotonic time of last fill (for settlement cooldown)


@dataclass
class TradeResult:
    """Result of a completed trade (after market settles)."""
    market_slug: str
    asset: str
    invested: float
    payout: float
    profit: float
    fees_paid: float
    yes_shares: int
    no_shares: int
    yes_cost: float
    no_cost: float
    outcome: str       # "up" or "down"
    trade_type: str    # "pure_arb" or "asymmetric"


class BaseEngine:
    """
    Base trading engine with shared persistence, position tracking,
    settlement, and state manager sync. Subclasses implement sim_buy/sim_sell.
    """

    def __init__(self, starting_balance: float = None, state_manager=None):
        self.balance = starting_balance or config.SIM_BALANCE
        self.starting_balance = self.balance
        self.positions: dict[str, Position] = {}   # slug -> Position
        self.fills: list[SimulatedFill] = []
        self.results: list[TradeResult] = []
        self.total_fees = 0.0
        self.asym_states: dict[str, dict] = {}  # slug -> serialized AsymState
        self.maker_arb_states: dict[str, dict] = {}  # slug -> serialized MakerArbState
        self.mm_states: dict[str, dict] = {}  # slug -> serialized MMState
        self.position_metadata: dict[str, dict] = {}  # slug -> {condition_id, neg_risk, yes_token_id, no_token_id}
        self.pending_redemptions: list[dict] = []  # [{condition_id, neg_risk, retries, next_retry}]
        self.pnl_history: list[dict] = []  # [{"t": timestamp, "pnl": float, "bal": float}]
        self.state_manager = state_manager
        self._state_loaded = False  # set True by _load_state on success

        # Try to restore from persisted state
        self._load_state()

        # Reconstruct results for fills that lost their position (reconcile bug)
        self._reconstruct_missing_results()

        # Set starting balance in state manager
        if self.state_manager:
            self.state_manager.set_starting_balance(self.starting_balance)

        # Sync loaded historical data to state manager for web UI
        self._sync_to_state_manager()

    # =================================================================
    # PROPERTIES
    # =================================================================

    @property
    def total_pnl(self) -> float:
        return self.balance - self.starting_balance

    @property
    def total_trades(self) -> int:
        return len(self.results)

    @property
    def win_rate(self) -> float:
        if not self.results:
            return 0
        wins = sum(1 for r in self.results if r.profit > 0)
        return wins / len(self.results) * 100

    @property
    def avg_profit_per_trade(self) -> float:
        if not self.results:
            return 0
        return sum(r.profit for r in self.results) / len(self.results)

    # =================================================================
    # INTERFACE (subclasses must implement)
    # =================================================================

    def sim_buy(self, market_slug: str, asset: str, side: str,
                books: MarketBooks, size: int) -> Optional[SimulatedFill]:
        raise NotImplementedError

    def sim_sell(self, market_slug: str, asset: str, side: str,
                 books: MarketBooks, size: int) -> Optional[SimulatedFill]:
        raise NotImplementedError

    # =================================================================
    # POSITION METADATA (for redemption after restart)
    # =================================================================

    def set_position_metadata(self, slug: str, condition_id: str,
                              neg_risk: bool, yes_token_id: str, no_token_id: str):
        """Store market metadata alongside position for post-restart redemption."""
        self.position_metadata[slug] = {
            "condition_id": condition_id,
            "neg_risk": neg_risk,
            "yes_token_id": yes_token_id,
            "no_token_id": no_token_id,
        }

    # =================================================================
    # SHARED: POSITION UPDATES + FILL PUBLISHING
    # =================================================================

    def _append_pnl_point(self):
        """Append a PnL data point to history (capped at 500)."""
        point = {"t": time.time(), "pnl": self.balance - self.starting_balance, "bal": self.balance}
        self.pnl_history.append(point)
        if len(self.pnl_history) > 500:
            self.pnl_history = self.pnl_history[-500:]
        if self.state_manager:
            self.state_manager.append_pnl_point(point)

    def _recalculate_position(self, market_slug: str):
        """Recompute position avg_cost and total_invested from all fill records."""
        pos = self.positions.get(market_slug)
        if not pos:
            return

        yes_total_cost = 0.0
        yes_total_shares = 0.0
        no_total_cost = 0.0
        no_total_shares = 0.0
        total_invested = 0.0

        for f in self.fills:
            if f.market_slug != market_slug:
                continue
            if f.action == "buy":
                if f.side == "yes":
                    yes_total_cost += f.cost
                    yes_total_shares += f.size
                else:
                    no_total_cost += f.cost
                    no_total_shares += f.size
                total_invested += f.cost + f.fee
            elif f.action == "sell":
                if f.side == "yes":
                    # Reduce shares proportionally
                    if yes_total_shares > 0:
                        frac = f.size / yes_total_shares
                        yes_total_cost -= yes_total_cost * frac
                    yes_total_shares -= f.size
                else:
                    if no_total_shares > 0:
                        frac = f.size / no_total_shares
                        no_total_cost -= no_total_cost * frac
                    no_total_shares -= f.size
                total_invested -= (f.cost - f.fee)  # proceeds minus fee

        pos.yes_avg_cost = yes_total_cost / yes_total_shares if yes_total_shares > 0 else 0
        pos.no_avg_cost = no_total_cost / no_total_shares if no_total_shares > 0 else 0
        pos.total_invested = total_invested

        # Push updated position to state_manager
        if self.state_manager:
            self.state_manager.update_position(market_slug, {
                "asset": pos.asset,
                "yes_shares": pos.yes_shares,
                "no_shares": pos.no_shares,
                "yes_avg_cost": pos.yes_avg_cost,
                "no_avg_cost": pos.no_avg_cost,
                "total_invested": pos.total_invested,
            })

    def _record_buy(self, market_slug: str, asset: str, side: str,
                    avg_price: float, actual_size: int, cost: float,
                    fee: float, sign_ms: float = 0.0, post_ms: float = 0.0,
                    total_ms: float = 0.0) -> Optional[SimulatedFill]:
        """Update balance, position, create fill record, publish to state manager."""
        if actual_size <= 0:
            logger.warning(f"Rejecting 0-size buy: {side} on {market_slug}")
            return None
        total_cost = cost + fee
        self.balance -= total_cost
        self.total_fees += fee

        # Update position
        if market_slug not in self.positions:
            self.positions[market_slug] = Position(
                market_slug=market_slug, asset=asset
            )

        pos = self.positions[market_slug]
        if side == "yes":
            total_yes_cost = pos.yes_avg_cost * pos.yes_shares + cost
            pos.yes_shares += actual_size
            pos.yes_avg_cost = total_yes_cost / pos.yes_shares if pos.yes_shares else 0
        else:
            total_no_cost = pos.no_avg_cost * pos.no_shares + cost
            pos.no_shares += actual_size
            pos.no_avg_cost = total_no_cost / pos.no_shares if pos.no_shares else 0

        pos.total_invested += total_cost
        pos.last_fill_time = time.monotonic()

        fill = SimulatedFill(
            timestamp=time.time(),
            market_slug=market_slug,
            asset=asset,
            side=side,
            action="buy",
            price=avg_price,
            size=actual_size,
            cost=cost,
            fee=fee,
            sign_ms=sign_ms,
            post_ms=post_ms,
            total_ms=total_ms,
        )
        self.fills.append(fill)
        self._publish_fill(fill, pos, market_slug)
        self._append_pnl_point()
        # Expose latency data if present
        if total_ms > 0 and self.state_manager:
            self.state_manager.set_last_trade_latency({
                "sign_ms": sign_ms,
                "post_ms": post_ms,
                "total_ms": total_ms,
                "timestamp": fill.timestamp,
                "asset": asset,
                "side": side,
                "action": "buy",
            })
        self._save_state()
        return fill

    def _record_sell(self, market_slug: str, asset: str, side: str,
                     avg_price: float, actual_size: int, proceeds: float,
                     fee: float, sign_ms: float = 0.0, post_ms: float = 0.0,
                     total_ms: float = 0.0) -> Optional[SimulatedFill]:
        """Update balance, position, create fill record, publish to state manager."""
        if actual_size <= 0:
            logger.warning(f"Rejecting 0-size sell: {side} on {market_slug}")
            return None
        net_proceeds = proceeds - fee
        self.balance += net_proceeds
        self.total_fees += fee

        pos = self.positions[market_slug]
        if side == "yes":
            pos.yes_shares -= actual_size
            if pos.yes_shares <= 0:
                pos.yes_shares = 0
                pos.yes_avg_cost = 0
        else:
            pos.no_shares -= actual_size
            if pos.no_shares <= 0:
                pos.no_shares = 0
                pos.no_avg_cost = 0

        pos.total_invested -= net_proceeds
        pos.last_fill_time = time.monotonic()

        fill = SimulatedFill(
            timestamp=time.time(),
            market_slug=market_slug,
            asset=asset,
            side=side,
            action="sell",
            price=avg_price,
            size=actual_size,
            cost=proceeds,
            fee=fee,
            sign_ms=sign_ms,
            post_ms=post_ms,
            total_ms=total_ms,
        )
        self.fills.append(fill)
        self._publish_fill(fill, pos, market_slug)
        self._append_pnl_point()
        # Expose latency data if present
        if total_ms > 0 and self.state_manager:
            self.state_manager.set_last_trade_latency({
                "sign_ms": sign_ms,
                "post_ms": post_ms,
                "total_ms": total_ms,
                "timestamp": fill.timestamp,
                "asset": asset,
                "side": side,
                "action": "sell",
            })

        # If position is now empty, remove it
        if pos.yes_shares <= 0 and pos.no_shares <= 0:
            del self.positions[market_slug]
            if self.state_manager:
                self.state_manager.remove_position(market_slug)

        self._save_state()
        return fill

    def _publish_fill(self, fill: SimulatedFill, pos: Position, market_slug: str):
        """Publish fill and position update to web UI."""
        if not self.state_manager:
            return
        self.state_manager.add_fill({
            "timestamp": fill.timestamp,
            "market_slug": fill.market_slug,
            "asset": fill.asset,
            "side": fill.side,
            "action": fill.action,
            "price": fill.price,
            "size": fill.size,
            "cost": fill.cost,
            "fee": fill.fee,
            "sign_ms": fill.sign_ms,
            "post_ms": fill.post_ms,
            "total_ms": fill.total_ms,
        })
        self.state_manager.update_position(market_slug, {
            "asset": pos.asset,
            "yes_shares": pos.yes_shares,
            "no_shares": pos.no_shares,
            "yes_avg_cost": pos.yes_avg_cost,
            "no_avg_cost": pos.no_avg_cost,
            "total_invested": pos.total_invested
        })

    # =================================================================
    # SETTLEMENT
    # =================================================================

    def settle_market(self, market_slug: str, outcome: str) -> Optional[TradeResult]:
        """
        Settle a market. outcome = "up" (YES wins) or "down" (NO wins).
        Winning side pays $1.00 per share, losing side pays $0.
        """
        if market_slug not in self.positions:
            return None

        pos = self.positions[market_slug]

        if outcome == "up":
            payout = pos.yes_shares * 1.0  # YES pays $1
        else:
            payout = pos.no_shares * 1.0   # NO pays $1

        self.balance += payout

        result = TradeResult(
            market_slug=market_slug,
            asset=pos.asset,
            invested=pos.total_invested,
            payout=payout,
            profit=payout - pos.total_invested,
            fees_paid=sum(f.fee for f in self.fills if f.market_slug == market_slug),
            yes_shares=int(pos.yes_shares),
            no_shares=int(pos.no_shares),
            yes_cost=pos.yes_avg_cost * pos.yes_shares,
            no_cost=pos.no_avg_cost * pos.no_shares,
            outcome=outcome,
            trade_type="asymmetric" if market_slug in self.asym_states else "pure_arb",
        )

        self.results.append(result)
        del self.positions[market_slug]

        # Publish result to web UI
        if self.state_manager:
            self.state_manager.add_result({
                "market_slug": result.market_slug,
                "asset": result.asset,
                "invested": result.invested,
                "payout": result.payout,
                "profit": result.profit,
                "fees_paid": result.fees_paid,
                "yes_shares": result.yes_shares,
                "no_shares": result.no_shares,
                "yes_cost": result.yes_cost,
                "no_cost": result.no_cost,
                "outcome": result.outcome,
                "trade_type": result.trade_type
            })

        self._save_state()
        return result

    # =================================================================
    # PERSISTENCE
    # =================================================================

    def _get_persisted_errors(self) -> list:
        """Get errors from state_manager for persistence (max 50)."""
        if not self.state_manager:
            return []
        with self.state_manager._lock:
            return list(self.state_manager._state.recent_errors[:50])

    def _get_persisted_activity(self) -> list:
        """Get activity log from state_manager for persistence (max 200)."""
        if not self.state_manager:
            return []
        with self.state_manager._lock:
            return list(self.state_manager._state.recent_activity[:200])

    def _get_persisted_opportunities(self) -> list:
        """Get opportunities from state_manager for persistence (max 50)."""
        if not self.state_manager:
            return []
        with self.state_manager._lock:
            return list(self.state_manager._state.recent_opportunities[:50])

    def _get_persisted_latency(self) -> dict:
        """Get last trade latency from state_manager for persistence."""
        if not self.state_manager:
            return {}
        with self.state_manager._lock:
            return dict(self.state_manager._state.last_trade_latency)

    def _save_state(self):
        """Persist current state to JSON file (write to temp first to avoid truncation on disk-full)."""
        try:
            path = config.PERSIST_PATH
            os.makedirs(os.path.dirname(path), exist_ok=True)
            data = {
                "balance": self.balance,
                "starting_balance": self.starting_balance,
                "total_fees": self.total_fees,
                "positions": {
                    slug: {
                        "market_slug": p.market_slug,
                        "asset": p.asset,
                        "yes_shares": p.yes_shares,
                        "no_shares": p.no_shares,
                        "yes_avg_cost": p.yes_avg_cost,
                        "no_avg_cost": p.no_avg_cost,
                        "total_invested": p.total_invested,
                        "last_fill_time": p.last_fill_time,
                    }
                    for slug, p in self.positions.items()
                },
                "fills": [
                    {
                        "timestamp": f.timestamp,
                        "market_slug": f.market_slug,
                        "asset": f.asset,
                        "side": f.side,
                        "action": f.action,
                        "price": f.price,
                        "size": f.size,
                        "cost": f.cost,
                        "fee": f.fee,
                        "sign_ms": f.sign_ms,
                        "post_ms": f.post_ms,
                        "total_ms": f.total_ms,
                    }
                    for f in self.fills
                ],
                "results": [
                    {
                        "market_slug": r.market_slug,
                        "asset": r.asset,
                        "invested": r.invested,
                        "payout": r.payout,
                        "profit": r.profit,
                        "fees_paid": r.fees_paid,
                        "yes_shares": r.yes_shares,
                        "no_shares": r.no_shares,
                        "yes_cost": r.yes_cost,
                        "no_cost": r.no_cost,
                        "outcome": r.outcome,
                        "trade_type": r.trade_type,
                    }
                    for r in self.results
                ],
                "asym_states": self.asym_states,
                "maker_arb_states": self.maker_arb_states,
                "mm_states": self.mm_states,
                "mm_orders": getattr(self, '_mm_orders', {}),
                "asym_enabled": config.ASYM_ENABLED,
                "mm_enabled": config.MM_ENABLED,
                "target_pair_cost": config.TARGET_PAIR_COST,
                "asym_target_cost": config.ASYM_TARGET_COST,
                "order_size": config.ORDER_SIZE,
                "position_metadata": self.position_metadata,
                "pending_redemptions": self.pending_redemptions,
                "pnl_history": self.pnl_history[-500:],
                "errors": self._get_persisted_errors(),
                "activity": self._get_persisted_activity(),
                "opportunities": self._get_persisted_opportunities(),
                "last_trade_latency": self._get_persisted_latency(),
            }
            tmp_path = path + ".tmp"
            with open(tmp_path, "w") as f:
                json.dump(data, f)
            os.replace(tmp_path, path)
        except Exception as e:
            # Clean up temp file if it exists
            try:
                tmp_path = path + ".tmp"
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass
            logger.warning(f"Failed to save state: {e}")

    def _load_state(self):
        """Load persisted state from JSON file if it exists."""
        path = config.PERSIST_PATH
        if not os.path.exists(path):
            return
        try:
            with open(path, "r") as f:
                data = json.load(f)
            self.balance = data["balance"]
            self.starting_balance = data["starting_balance"]
            self.total_fees = data.get("total_fees", 0.0)
            # Filter position fields to only known Position dataclass fields
            _pos_fields = {f.name for f in Position.__dataclass_fields__.values()}
            self.positions = {
                slug: Position(**{k: v for k, v in p.items() if k in _pos_fields})
                for slug, p in data.get("positions", {}).items()
            }
            self.fills = [SimulatedFill(**f) for f in data.get("fills", [])]
            self.results = [TradeResult(**r) for r in data.get("results", [])]
            self.asym_states = data.get("asym_states", {})
            self.maker_arb_states = data.get("maker_arb_states", {})
            self.mm_states = data.get("mm_states", {})
            if hasattr(self, '_mm_orders'):
                self._mm_orders = data.get("mm_orders", {})
            self.position_metadata = data.get("position_metadata", {})
            self.pending_redemptions = data.get("pending_redemptions", [])
            self.pnl_history = data.get("pnl_history", [])
            # Restore asym_enabled toggle
            if "asym_enabled" in data:
                config.ASYM_ENABLED = data["asym_enabled"]
            # Restore mm_enabled toggle
            if "mm_enabled" in data:
                config.MM_ENABLED = data["mm_enabled"]
            # Restore thresholds
            if "target_pair_cost" in data:
                config.TARGET_PAIR_COST = data["target_pair_cost"]
            if "asym_target_cost" in data:
                config.ASYM_TARGET_COST = data["asym_target_cost"]
            if "order_size" in data:
                config.ORDER_SIZE = data["order_size"]
            self._persisted_errors = data.get("errors", [])
            self._persisted_activity = data.get("activity", [])
            self._persisted_opportunities = data.get("opportunities", [])
            self._persisted_latency = data.get("last_trade_latency", {})
            # Recalculate fees for historical fills that have fee=0.0
            fees_recalculated = 0
            for fill in self.fills:
                if fill.fee == 0.0 and fill.size > 0:
                    fill.fee = compute_taker_fee(fill.price, fill.size, fill.action)
                    fees_recalculated += 1

            if fees_recalculated > 0:
                self.total_fees = sum(f.fee for f in self.fills)
                # Recalculate results' fees_paid and profit
                for result in self.results:
                    result_fills = [f for f in self.fills if f.market_slug == result.market_slug]
                    result.fees_paid = sum(f.fee for f in result_fills)
                    buy_cost = sum(f.cost + f.fee for f in result_fills if f.action == "buy")
                    sell_net = sum(f.cost - f.fee for f in result_fills if f.action == "sell")
                    result.invested = buy_cost - sell_net
                    result.profit = result.payout - result.invested
                logger.info(f"Recalculated fees for {fees_recalculated} historical fills, "
                            f"total_fees=${self.total_fees:.4f}")

            self._state_loaded = True
            logger.info(
                f"Restored state: balance=${self.balance:.2f}, "
                f"{len(self.positions)} positions, "
                f"{len(self.results)} results, "
                f"{len(self.pending_redemptions)} pending redemptions, "
                f"{len(self._persisted_errors)} errors"
            )

            # Purge latency_log.jsonl if it exists (previously filled 1GB volume)
            log_path = os.path.join(os.path.dirname(path), "latency_log.jsonl")
            if os.path.exists(log_path):
                os.remove(log_path)
                logger.info("Purged latency_log.jsonl")
        except Exception as e:
            logger.warning(f"Failed to load state from {path}: {e}")

    def _reconstruct_missing_results(self):
        """
        Scan fills for markets that have fills but no result AND no position.
        These are positions that were lost (e.g. by reconcile deleting them
        before settlement). Reconstruct a TradeResult so Filled Pairs shows them.
        """
        if not self.fills:
            return

        from collections import defaultdict
        result_slugs = {r.market_slug for r in self.results}
        position_slugs = set(self.positions.keys())

        fills_by_slug = defaultdict(list)
        for f in self.fills:
            fills_by_slug[f.market_slug].append(f)

        reconstructed = 0
        for slug, market_fills in fills_by_slug.items():
            if slug in result_slugs or slug in position_slugs:
                continue  # Already has result or still has position

            buy_fills = [f for f in market_fills if f.action == "buy"]
            sell_fills = [f for f in market_fills if f.action == "sell"]
            yes_shares = sum(f.size for f in buy_fills if f.side == "yes") - sum(f.size for f in sell_fills if f.side == "yes")
            no_shares = sum(f.size for f in buy_fills if f.side == "no") - sum(f.size for f in sell_fills if f.side == "no")

            if yes_shares <= 0 and no_shares <= 0:
                continue  # Fully sold off, not a lost position

            total_cost = (sum(f.cost + f.fee for f in buy_fills)
                          - sum(f.cost - f.fee for f in sell_fills))
            total_fees = sum(f.fee for f in market_fills)
            payout = max(yes_shares, no_shares) * 1.0
            profit = payout - total_cost
            asset = market_fills[0].asset if market_fills else "unknown"

            result = TradeResult(
                market_slug=slug,
                asset=asset,
                invested=total_cost,
                payout=payout,
                profit=profit,
                fees_paid=total_fees,
                yes_shares=int(yes_shares),
                no_shares=int(no_shares),
                yes_cost=sum(f.cost for f in buy_fills if f.side == "yes"),
                no_cost=sum(f.cost for f in buy_fills if f.side == "no"),
                outcome="up",
                trade_type="pure_arb",
            )
            self.results.append(result)
            reconstructed += 1
            logger.info(f"Reconstructed result for {slug}: "
                        f"YES={int(yes_shares)} NO={int(no_shares)} "
                        f"profit=${profit:.4f}")

        if reconstructed > 0:
            logger.info(f"Reconstructed {reconstructed} missing results from orphaned fills")
            self._save_state()

    def _sync_to_state_manager(self):
        """Push loaded historical data to state_manager so the web UI shows it."""
        if not self.state_manager:
            return
        # Sync balance
        self.state_manager.update_scan_status(
            0, 0, self.balance, self.total_pnl, self.total_fees
        )
        # Sync positions
        for slug, pos in self.positions.items():
            self.state_manager.update_position(slug, {
                "asset": pos.asset,
                "yes_shares": pos.yes_shares,
                "no_shares": pos.no_shares,
                "yes_avg_cost": pos.yes_avg_cost,
                "no_avg_cost": pos.no_avg_cost,
                "total_invested": pos.total_invested,
            })
        # Sync fills (add in chronological order so newest are first)
        for fill in self.fills[-100:]:
            self.state_manager.add_fill({
                "timestamp": fill.timestamp,
                "market_slug": fill.market_slug,
                "asset": fill.asset,
                "side": fill.side,
                "action": fill.action,
                "price": fill.price,
                "size": fill.size,
                "cost": fill.cost,
                "fee": fill.fee,
                "sign_ms": fill.sign_ms,
                "post_ms": fill.post_ms,
                "total_ms": fill.total_ms,
            })
        # Sync asym_enabled toggle
        self.state_manager.set_asym_enabled(config.ASYM_ENABLED)
        # Sync mm_enabled toggle
        self.state_manager.set_mm_enabled(config.MM_ENABLED)
        # Sync thresholds + order_size into config snapshot
        with self.state_manager._lock:
            self.state_manager._state.config["threshold"] = config.TARGET_PAIR_COST
            self.state_manager._state.config["asym_threshold"] = config.ASYM_TARGET_COST
            self.state_manager._state.config["order_size"] = config.ORDER_SIZE
        # Sync asymmetric states
        for slug, asym_data in self.asym_states.items():
            self.state_manager.update_asymmetric_state(slug, asym_data)
        # Sync maker arb states
        for slug, maker_data in self.maker_arb_states.items():
            self.state_manager.update_asymmetric_state(f"maker_{slug}", maker_data)
        # Sync results
        for result in self.results[-50:]:
            self.state_manager.add_result({
                "market_slug": result.market_slug,
                "asset": result.asset,
                "invested": result.invested,
                "payout": result.payout,
                "profit": result.profit,
                "fees_paid": result.fees_paid,
                "yes_shares": result.yes_shares,
                "no_shares": result.no_shares,
                "yes_cost": result.yes_cost,
                "no_cost": result.no_cost,
                "outcome": result.outcome,
                "trade_type": result.trade_type,
            })
        # Sync PnL history
        if self.pnl_history:
            self.state_manager.set_pnl_history(self.pnl_history)
        # Sync persisted errors
        for err in reversed(getattr(self, '_persisted_errors', [])):
            self.state_manager.add_error(err)
        # Sync persisted activity log
        persisted_activity = getattr(self, '_persisted_activity', [])
        if persisted_activity:
            with self.state_manager._lock:
                self.state_manager._state.recent_activity = list(persisted_activity)
        # Sync persisted opportunities
        persisted_opps = getattr(self, '_persisted_opportunities', [])
        if persisted_opps:
            with self.state_manager._lock:
                self.state_manager._state.recent_opportunities = list(persisted_opps)
        # Sync persisted last trade latency
        persisted_latency = getattr(self, '_persisted_latency', {})
        if persisted_latency:
            self.state_manager.set_last_trade_latency(persisted_latency)

    def save_state(self):
        """Public method to trigger state persistence (e.g., from API toggle)."""
        self._save_state()

    @staticmethod
    def delete_state_file():
        """Delete the persisted state file (used on reset)."""
        try:
            if os.path.exists(config.PERSIST_PATH):
                os.remove(config.PERSIST_PATH)
                logger.info("Deleted persisted state file")
        except Exception as e:
            logger.warning(f"Failed to delete state file: {e}")

    # =================================================================
    # DISPLAY
    # =================================================================

    def print_status(self):
        """Print current portfolio status."""
        now = datetime.now(timezone.utc).strftime("%H:%M:%S")
        mode = self._mode_label()
        print(f"\n  {'─'*60}")
        print(f"  {mode} STATUS | {now} UTC")
        print(f"  {'─'*60}")
        print(f"  Balance:     ${self.balance:,.2f}  "
              f"(started: ${self.starting_balance:,.2f})")
        print(f"  Total P&L:   ${self.total_pnl:+,.2f}")
        print(f"  Trades:      {self.total_trades}  "
              f"| Win rate: {self.win_rate:.0f}%")
        print(f"  Avg profit:  ${self.avg_profit_per_trade:,.4f}/trade")
        print(f"  Total fees:  ${self.total_fees:,.4f}")

        if self.positions:
            print(f"\n  Open positions:")
            for slug, pos in self.positions.items():
                print(f"    {slug}: "
                      f"YES={pos.yes_shares:.0f}@${pos.yes_avg_cost:.4f} "
                      f"NO={pos.no_shares:.0f}@${pos.no_avg_cost:.4f} "
                      f"invested=${pos.total_invested:.2f}")

        print(f"  {'─'*60}")

    def print_trade_log(self, last_n: int = 10):
        """Print recent trade results."""
        recent = self.results[-last_n:]
        if not recent:
            print("  No completed trades yet.")
            return

        print(f"\n  {'─'*70}")
        print(f"  TRADE LOG (last {len(recent)})")
        print(f"  {'─'*70}")
        for r in recent:
            status = "WIN" if r.profit > 0 else "LOSS"
            print(f"  {status} {r.asset.upper()} {r.trade_type} | "
                  f"invested=${r.invested:.2f} -> payout=${r.payout:.2f} | "
                  f"profit=${r.profit:+.4f} | fees=${r.fees_paid:.4f} | "
                  f"outcome={r.outcome}")

    def export_results(self, filepath: str):
        """Export trade results to JSON."""
        data = {
            "starting_balance": self.starting_balance,
            "final_balance": self.balance,
            "total_pnl": self.total_pnl,
            "total_trades": self.total_trades,
            "win_rate": self.win_rate,
            "total_fees": self.total_fees,
            "trades": [
                {
                    "market": r.market_slug,
                    "asset": r.asset,
                    "type": r.trade_type,
                    "invested": r.invested,
                    "payout": r.payout,
                    "profit": r.profit,
                    "fees": r.fees_paid,
                    "yes_shares": r.yes_shares,
                    "no_shares": r.no_shares,
                    "outcome": r.outcome,
                }
                for r in self.results
            ],
        }
        with open(filepath, "w") as f:
            json.dump(data, f, indent=2)
        print(f"  Results exported to {filepath}")

    def _mode_label(self) -> str:
        """Return a label for the engine mode (overridden by subclasses)."""
        return "ENGINE"


class SandboxEngine(BaseEngine):
    """Simulated trading engine using real orderbook data."""

    def __init__(self, **kwargs):
        self._mm_orders: dict = {}  # order_id → {"price", "size", "size_matched", "status", "placed_at", "last_check"}
        super().__init__(**kwargs)

    def sim_buy(self, market_slug: str, asset: str, side: str,
                books: MarketBooks, size: int) -> Optional[SimulatedFill]:
        """
        Simulate buying `size` shares of `side` (yes/no) at current ask prices.
        Walks the orderbook to get realistic fill price.
        """
        book = books.yes_book if side == "yes" else books.no_book
        avg_price, fillable = book.depth_at_ask(size)

        if fillable < 1:
            return None

        actual_size = min(size, int(fillable))
        cost = avg_price * actual_size
        fee = compute_taker_fee(avg_price, actual_size, "buy")
        total_cost = cost + fee

        if total_cost > self.balance:
            # Can't afford — reduce size
            # Buy total = size * price + fee = size * (price + rate * min(p,1-p) / price)
            rate = config.TAKER_FEE_RATE
            complement = min(avg_price, 1 - avg_price)
            actual_size = int(self.balance / (avg_price + rate * complement))
            if actual_size < 1:
                return None
            cost = avg_price * actual_size
            fee = compute_taker_fee(avg_price, actual_size, "buy")

        return self._record_buy(market_slug, asset, side, avg_price, actual_size, cost, fee)

    def sim_sell(self, market_slug: str, asset: str, side: str,
                 books: MarketBooks, size: int) -> Optional[SimulatedFill]:
        """
        Simulate selling `size` shares of `side` (yes/no) at current bid prices.
        Walks the bid side of the orderbook for realistic fill price.
        """
        if market_slug not in self.positions:
            return None

        pos = self.positions[market_slug]
        held = pos.yes_shares if side == "yes" else pos.no_shares
        if held < 1:
            return None

        actual_size = min(size, int(held))
        book = books.yes_book if side == "yes" else books.no_book
        avg_price, fillable = book.depth_at_bid(actual_size)

        if fillable < 1 or avg_price <= 0:
            return None

        actual_size = min(actual_size, int(fillable))
        proceeds = avg_price * actual_size
        fee = compute_taker_fee(avg_price, actual_size, "sell")

        return self._record_sell(market_slug, asset, side, avg_price, actual_size, proceeds, fee)

    # =================================================================
    # MAKER ORDER SIMULATION (for MM mode)
    # =================================================================

    def submit_maker_order(self, token_id: str, price: float, size: int) -> dict | None:
        """Simulate placing a GTC post_only maker order."""
        price = round(price, 2)
        size = int(size)
        if size < 1 or price <= 0 or price >= 1.0:
            return None
        order_id = f"sbx_{uuid.uuid4().hex[:12]}"
        now = time.time()
        self._mm_orders[order_id] = {
            "price": price,
            "size": size,
            "size_matched": 0,
            "status": "live",
            "placed_at": now,
            "last_check": now,
        }
        return {"order_id": order_id, "status": "live", "size": size}

    def get_order_status(self, order_id: str) -> dict | None:
        """Get status of a simulated maker order, with time-based fill simulation."""
        order = self._mm_orders.get(order_id)
        if order is None:
            return None
        if order["status"] != "live":
            return {
                "status": order["status"],
                "size_matched": order["size_matched"],
                "original_size": order["size"],
            }
        # Fill simulation: ~15% of remaining shares per second with randomness
        now = time.time()
        elapsed = now - order["last_check"]
        order["last_check"] = now
        unfilled = order["size"] - order["size_matched"]
        if unfilled > 0 and elapsed > 0:
            fill_rate = min(1.0, elapsed * 0.15)
            fill_amount = int(unfilled * fill_rate * random.uniform(0.3, 1.0))
            fill_amount = max(0, min(fill_amount, int(unfilled)))
            if fill_amount >= 1:
                order["size_matched"] += fill_amount
            if order["size_matched"] >= order["size"]:
                order["status"] = "matched"
        return {
            "status": order["status"],
            "size_matched": order["size_matched"],
            "original_size": order["size"],
        }

    def cancel_order(self, order_id: str) -> bool:
        """Cancel a simulated maker order."""
        order = self._mm_orders.get(order_id)
        if order is None:
            return False
        order["status"] = "cancelled"
        return True

    def _mode_label(self) -> str:
        return "SANDBOX"
