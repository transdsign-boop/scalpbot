"""
Sandbox Trading Engine
======================
Simulates order execution against real Polymarket orderbook data.
Tracks P&L, positions, trade history — no real funds needed.
"""

import time
import json
import os
import logging
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Optional
from .orderbook import MarketBooks, compute_taker_fee
from . import config

logger = logging.getLogger(__name__)


@dataclass
class SimulatedFill:
    """Record of a simulated fill."""
    timestamp: float
    market_slug: str
    asset: str
    side: str          # "yes" or "no"
    action: str        # "buy" or "sell"
    price: float       # avg fill price
    size: int          # shares filled
    cost: float        # total cost (price * size)
    fee: float         # taker fee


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


class SandboxEngine:
    """Simulated trading engine using real orderbook data."""

    def __init__(self, starting_balance: float = None, state_manager=None):
        self.balance = starting_balance or config.SIM_BALANCE
        self.starting_balance = self.balance
        self.positions: dict[str, Position] = {}   # slug -> Position
        self.fills: list[SimulatedFill] = []
        self.results: list[TradeResult] = []
        self.total_fees = 0.0
        self.asym_states: dict[str, dict] = {}  # slug -> serialized AsymState
        self.state_manager = state_manager

        # Try to restore from persisted state
        self._load_state()

        # Set starting balance in state manager
        if self.state_manager:
            self.state_manager.set_starting_balance(self.starting_balance)

        # Sync loaded historical data to state manager for web UI
        self._sync_to_state_manager()

    @property
    def total_pnl(self) -> float:
        return self.balance - self.starting_balance

    @property
    def total_trades(self) -> int:
        return len(self.results)

    @property
    def win_rate(self) -> float:
        """All arb trades should be wins if executed correctly."""
        if not self.results:
            return 0
        wins = sum(1 for r in self.results if r.profit > 0)
        return wins / len(self.results) * 100

    @property
    def avg_profit_per_trade(self) -> float:
        if not self.results:
            return 0
        return sum(r.profit for r in self.results) / len(self.results)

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
        fee = compute_taker_fee(avg_price, actual_size)
        total_cost = cost + fee

        if total_cost > self.balance:
            # Can't afford — reduce size
            actual_size = int(self.balance / (avg_price * (1 + config.TAKER_FEE_RATE * min(avg_price, 1 - avg_price))))
            if actual_size < 1:
                return None
            cost = avg_price * actual_size
            fee = compute_taker_fee(avg_price, actual_size)
            total_cost = cost + fee

        # Execute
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
        )
        self.fills.append(fill)

        # Publish fill to web UI
        if self.state_manager:
            self.state_manager.add_fill({
                "timestamp": fill.timestamp,
                "market_slug": fill.market_slug,
                "asset": fill.asset,
                "side": fill.side,
                "action": fill.action,
                "price": fill.price,
                "size": fill.size,
                "cost": fill.cost,
                "fee": fill.fee
            })

            # Publish updated position
            self.state_manager.update_position(market_slug, {
                "asset": pos.asset,
                "yes_shares": pos.yes_shares,
                "no_shares": pos.no_shares,
                "yes_avg_cost": pos.yes_avg_cost,
                "no_avg_cost": pos.no_avg_cost,
                "total_invested": pos.total_invested
            })

        self._save_state()
        return fill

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
        fee = compute_taker_fee(avg_price, actual_size)
        net_proceeds = proceeds - fee

        # Execute
        self.balance += net_proceeds
        self.total_fees += fee

        # Update position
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

        pos.total_invested -= net_proceeds  # Reduce invested by what we recovered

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
        )
        self.fills.append(fill)

        # Publish fill to web UI
        if self.state_manager:
            self.state_manager.add_fill({
                "timestamp": fill.timestamp,
                "market_slug": fill.market_slug,
                "asset": fill.asset,
                "side": fill.side,
                "action": fill.action,
                "price": fill.price,
                "size": fill.size,
                "cost": fill.cost,
                "fee": fill.fee
            })

            self.state_manager.update_position(market_slug, {
                "asset": pos.asset,
                "yes_shares": pos.yes_shares,
                "no_shares": pos.no_shares,
                "yes_avg_cost": pos.yes_avg_cost,
                "no_avg_cost": pos.no_avg_cost,
                "total_invested": pos.total_invested
            })

        # If position is now empty, remove it
        if pos.yes_shares <= 0 and pos.no_shares <= 0:
            del self.positions[market_slug]
            if self.state_manager:
                self.state_manager.remove_position(market_slug)

        self._save_state()
        return fill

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
            trade_type="pure_arb" if abs(pos.yes_shares - pos.no_shares) < 5 else "asymmetric",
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

    def _save_state(self):
        """Persist current state to JSON file."""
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
            }
            with open(path, "w") as f:
                json.dump(data, f)
        except Exception as e:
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
            self.positions = {
                slug: Position(**p) for slug, p in data.get("positions", {}).items()
            }
            self.fills = [SimulatedFill(**f) for f in data.get("fills", [])]
            self.results = [TradeResult(**r) for r in data.get("results", [])]
            self.asym_states = data.get("asym_states", {})
            logger.info(
                f"Restored state: balance=${self.balance:.2f}, "
                f"{len(self.positions)} positions, "
                f"{len(self.results)} results"
            )
        except Exception as e:
            logger.warning(f"Failed to load state from {path}: {e}")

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
            })
        # Sync asymmetric states
        for slug, asym_data in self.asym_states.items():
            self.state_manager.update_asymmetric_state(slug, asym_data)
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

    @staticmethod
    def delete_state_file():
        """Delete the persisted state file (used on reset)."""
        try:
            if os.path.exists(config.PERSIST_PATH):
                os.remove(config.PERSIST_PATH)
                logger.info("Deleted persisted state file")
        except Exception as e:
            logger.warning(f"Failed to delete state file: {e}")

    def print_status(self):
        """Print current portfolio status."""
        now = datetime.now(timezone.utc).strftime("%H:%M:%S")
        print(f"\n  {'─'*60}")
        print(f"  📊 SANDBOX STATUS | {now} UTC")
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
        print(f"  📝 TRADE LOG (last {len(recent)})")
        print(f"  {'─'*70}")
        for r in recent:
            emoji = "✅" if r.profit > 0 else "❌"
            print(f"  {emoji} {r.asset.upper()} {r.trade_type} | "
                  f"invested=${r.invested:.2f} → payout=${r.payout:.2f} | "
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
