"""
Polymarket 5-Min Crypto Arb Bot
=================================
Pure structural arb + asymmetric leg-in strategy on Polymarket.

Strategy:
  PURE STRUCTURAL ARB: Buy YES + NO simultaneously when combined ask < $1.00.
  Guaranteed $1.00 payout regardless of outcome. Profit = $1.00 - combined cost.

  ASYMMETRIC LEG-IN: Buy cheap side, wait for other side to dip, pair up.

Uses REAL orderbook data from Polymarket CLOB API.
Supports sandbox (simulated fills) and live (real CLOB orders) modes.

Usage:
  python -m src.bot
"""

import time
import json
import signal
import requests
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Optional

from . import config
from .market_lookup import find_active_markets, CryptoMarket
from .orderbook import fetch_market_books, MarketBooks, compute_taker_fee
from .sandbox import SandboxEngine
from .ws_orderbook import LiveBookManager


# ============================================================================
# ASYMMETRIC STATE
# ============================================================================

@dataclass
class AsymState:
    """Tracks one asymmetric leg-in position."""
    status: str              # "seeking_entry", "one_leg_held", "abandoning", "paired"
    first_leg_side: str = "" # "yes" or "no"
    first_leg_time: float = 0.0
    first_leg_price: float = 0.0
    first_leg_size: float = 0
    first_leg_cost: float = 0.0
    target_combined: float = 0.0
    second_leg_price: float = 0.0
    abandon_reason: str = ""

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "first_leg_side": self.first_leg_side,
            "first_leg_time": self.first_leg_time,
            "first_leg_price": self.first_leg_price,
            "first_leg_size": self.first_leg_size,
            "first_leg_cost": self.first_leg_cost,
            "target_combined": self.target_combined,
            "second_leg_price": self.second_leg_price,
            "abandon_reason": self.abandon_reason,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "AsymState":
        return cls(
            status=d.get("status", "seeking_entry"),
            first_leg_side=d.get("first_leg_side", ""),
            first_leg_time=d.get("first_leg_time", 0.0),
            first_leg_price=d.get("first_leg_price", 0.0),
            first_leg_size=d.get("first_leg_size", 0),
            first_leg_cost=d.get("first_leg_cost", 0.0),
            target_combined=d.get("target_combined", 0.0),
            second_leg_price=d.get("second_leg_price", 0.0),
            abandon_reason=d.get("abandon_reason", ""),
        )


# ============================================================================
# MAIN BOT
# ============================================================================

class ArbBot:
    def __init__(self, state_manager=None, starting_balance=None, engine=None):
        if engine is not None:
            self.engine = engine
        else:
            self.engine = SandboxEngine(starting_balance=starting_balance, state_manager=state_manager)
        self.scan_count = 0
        self.arb_detections = 0
        self.running = True
        self.active_markets: dict[str, CryptoMarket] = {}  # slug -> market
        self.state_manager = state_manager

        # Token ID -> market slug mapping for WebSocket callbacks
        self._token_to_slug: dict[str, str] = {}

        # WebSocket orderbook manager
        self.book_manager = LiveBookManager(on_update=self._on_book_update)

        # Executor for parallel leg execution
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="arb-exec")

        # Lock to prevent concurrent arb execution on same market
        self._arb_locks: dict[str, threading.Lock] = {}

        # Settlement retry tracking: slug -> next_retry_time
        self._settle_retry_after: dict[str, float] = {}

        # Asymmetric leg-in state: slug -> AsymState
        self._asym_states: dict[str, AsymState] = {}
        # Restore from persisted engine state
        for slug, d in self.engine.asym_states.items():
            self._asym_states[slug] = AsymState.from_dict(d)

        # Graceful shutdown (only works in main thread)
        try:
            signal.signal(signal.SIGINT, self._shutdown)
        except ValueError:
            pass

    def _compute_order_size(self) -> int:
        """
        Compute order size based on available balance and number of active markets.
        Ensures we reserve capital for completing pairs across all markets.
        """
        num_markets = max(len(config.ASSETS), 1)
        slots = num_markets * 2
        budget_per_slot = self.engine.balance / slots if slots > 0 else 0
        avg_price = 0.50
        affordable = int(budget_per_slot / avg_price) if avg_price > 0 else 0
        size = max(5, min(affordable, config.ORDER_SIZE))
        return size

    def _shutdown(self, *args):
        self.running = False
        self.book_manager.stop()
        self._executor.shutdown(wait=False)
        print("\n\n  Shutting down...")

    def run(self):
        """Main bot loop -- WebSocket-driven with REST fallback."""
        self._print_banner()

        # Start WebSocket connection
        self.book_manager.start()
        print("  [WS] Starting WebSocket orderbook feed...")

        # Give WS a moment to connect
        time.sleep(2)

        while self.running:
            try:
                self._maintenance_cycle()
                time.sleep(config.POLL_INTERVAL)
            except KeyboardInterrupt:
                break
            except Exception as e:
                print(f"  [ERROR] {e}")
                time.sleep(5)

        self.book_manager.stop()
        self._print_final_summary()

    def _on_book_update(self, token_id: str):
        """Called by WebSocket on every orderbook change -- this is the hot path."""
        slug = self._token_to_slug.get(token_id)
        if not slug:
            return

        market = self.active_markets.get(slug)
        if not market or not market.is_active:
            return

        # Get local books
        books = self.book_manager.get_books(market.yes_token_id, market.no_token_id)
        if not books or (not books.yes_book.asks and not books.no_book.asks):
            return

        # Publish to web UI
        if self.state_manager:
            self._publish_market_data(market, books)

        # Skip pure arb on markets with active asym state (one_leg_held / abandoning)
        asym = self._asym_states.get(slug)
        asym_active = asym and asym.status in ("one_leg_held", "abandoning")

        # Check pure arb strategy (non-blocking -- arb lock prevents double-entry)
        arb_fired = False
        if not asym_active:
            arb_fired = self._check_pure_arb(market, books)

        # Check asymmetric strategy only if pure arb didn't fire
        if not arb_fired and config.ASYM_ENABLED:
            self._check_asymmetric(market, books)

    def _maintenance_cycle(self):
        """Periodic maintenance -- discovery, expiry, status updates. Runs every POLL_INTERVAL."""
        self.scan_count += 1

        # --- Check for expired markets ---
        expired_slugs = [
            slug for slug, market in self.active_markets.items()
            if market.time_remaining <= 0
        ]
        for slug in expired_slugs:
            self._settle_expired_market(slug)

        # --- Discover new markets and subscribe ---
        for asset in config.ASSETS:
            markets = find_active_markets(asset)
            for market in markets:
                if market.slug not in self.active_markets:
                    self.active_markets[market.slug] = market
                    self._token_to_slug[market.yes_token_id] = market.slug
                    self._token_to_slug[market.no_token_id] = market.slug
                    self._arb_locks[market.slug] = threading.Lock()

                    # Subscribe to WebSocket feed
                    self.book_manager.subscribe([
                        market.yes_token_id, market.no_token_id
                    ])
                    print(f"\n  New market: {market}")

        # --- REST fallback: poll REST when WS has no data for active markets ---
        ws_connected = self.book_manager.is_connected
        for slug, market in list(self.active_markets.items()):
            if not market.is_active:
                continue
            # Skip REST if WS has book data for this market
            if ws_connected:
                ws_books = self.book_manager.get_books(
                    market.yes_token_id, market.no_token_id
                )
                if ws_books is not None:
                    continue  # WS has data, no need for REST
            books = fetch_market_books(market.yes_token_id, market.no_token_id)
            if not books.yes_book.asks and not books.no_book.asks:
                continue
            if self.state_manager:
                self._publish_market_data(market, books)
            asym = self._asym_states.get(slug)
            asym_active = asym and asym.status in ("one_leg_held", "abandoning")
            arb_fired = False
            if not asym_active:
                arb_fired = self._check_pure_arb(market, books)
            if not arb_fired and config.ASYM_ENABLED:
                self._check_asymmetric(market, books)

        # --- Backstop: check asym abandon timers ---
        if config.ASYM_ENABLED:
            for slug, asym in list(self._asym_states.items()):
                if asym.status == "one_leg_held":
                    elapsed = time.time() - asym.first_leg_time
                    if elapsed >= config.ASYM_ABANDON_TIMEOUT:
                        asym.status = "abandoning"
                        asym.abandon_reason = "timeout"
                        self._persist_asym_state(slug, asym)
                        # Try to get books for abandon sell
                        market = self.active_markets.get(slug)
                        if market:
                            ws_books = self.book_manager.get_books(
                                market.yes_token_id, market.no_token_id
                            )
                            if ws_books:
                                self._asym_try_abandon(market, ws_books, asym)

        # --- Publish status ---
        if self.state_manager:
            self.state_manager.update_scan_status(
                self.scan_count,
                self.arb_detections,
                self.engine.balance,
                self.engine.total_pnl,
                self.engine.total_fees
            )

        if self.scan_count % 30 == 0:
            ws_books = len(self.book_manager.books)
            active = len(self.active_markets)
            if not self.book_manager.is_connected:
                mode = "REST fallback"
            elif ws_books < active * 2:
                mode = f"MIXED (WS:{ws_books} REST:{active*2 - ws_books})"
            else:
                mode = "LIVE"
            print(f"  [MODE] {mode} | "
                  f"Books tracked: {ws_books}/{active*2} | "
                  f"Markets: {active}")
            self.engine.print_status()
            self._print_scan_summary()

    def _check_pure_arb(self, market: CryptoMarket, books: MarketBooks) -> bool:
        """
        Strategy 1: Buy YES + NO when combined ask < TARGET_PAIR_COST.
        Returns True if an arb was executed.
        """
        cost = books.combined_ask_cost
        if cost is None:
            return False

        if cost >= config.TARGET_PAIR_COST:
            return False

        # Check depth - can we actually fill?
        order_size = self._compute_order_size()
        yes_avg, no_avg, yes_fill, no_fill = books.depth_aware_cost(order_size)
        actual_combined = yes_avg + no_avg

        if actual_combined >= config.TARGET_PAIR_COST:
            return False  # Depth-aware cost is too high

        fillable = min(yes_fill, no_fill)
        if fillable < 5:
            return False  # Not enough liquidity

        # Calculate profit after fees
        yes_fee = compute_taker_fee(yes_avg, fillable)
        no_fee = compute_taker_fee(no_avg, fillable)
        total_cost_with_fees = (yes_avg * fillable + yes_fee +
                                no_avg * fillable + no_fee)
        payout = fillable * 1.0  # winner pays $1 per share
        net_profit = payout - total_cost_with_fees

        if net_profit <= 0:
            return False  # Fees eat the profit

        # Prevent concurrent arb on same market
        lock = self._arb_locks.get(market.slug)
        if lock and not lock.acquire(blocking=False):
            return False  # Another thread is already executing on this market

        try:
            self.arb_detections += 1
            spread = 1.0 - actual_combined
            profit_pct = spread / actual_combined * 100
            t_start = time.monotonic()

            print(f"\n  {'='*60}")
            print(f"  PURE ARB: {market.asset.upper()} | {market.slug}")
            print(f"  YES@${yes_avg:.4f} + NO@${no_avg:.4f} = "
                  f"${actual_combined:.4f}")
            print(f"  Profit: ${net_profit:.4f} ({profit_pct:.2f}%) "
                  f"on {fillable} shares")
            print(f"  Fees: ${yes_fee + no_fee:.4f} | "
                  f"Time left: {market.time_remaining}s")
            print(f"  {'='*60}")

            # --- LEG 1: Buy YES ---
            yes_fill_result = self.engine.sim_buy(
                market.slug, market.asset, "yes", books, fillable)

            if not yes_fill_result:
                print(f"  [REJECT] YES leg rejected")
                return True  # Signal was real, execution failed

            # --- LEG 2: Buy NO ---
            no_fill_result = self.engine.sim_buy(
                market.slug, market.asset, "no", books, fillable)

            elapsed_ms = (time.monotonic() - t_start) * 1000

            if yes_fill_result and no_fill_result:
                real_combined = yes_fill_result.price + no_fill_result.price
                print(f"  EXECUTED: {yes_fill_result.size} YES "
                      f"@ ${yes_fill_result.price:.4f} + "
                      f"{no_fill_result.size} NO @ ${no_fill_result.price:.4f}")
                print(f"  Fill in {elapsed_ms:.0f}ms | "
                      f"Combined: ${real_combined:.4f}")
            else:
                # Second leg failed — sell back the first leg to avoid naked position
                print(f"  [WARN] Second leg FAILED — selling back first leg")
                sellback = self.engine.sim_sell(
                    market.slug, market.asset, "yes", books,
                    yes_fill_result.size)
                if sellback:
                    print(f"  [SELLBACK] Sold {sellback.size} YES "
                          f"@ ${sellback.price:.4f} "
                          f"(bought @ ${yes_fill_result.price:.4f})")
                else:
                    print(f"  [CRITICAL] Sellback FAILED — naked YES position!")
        finally:
            if lock:
                lock.release()

        return True

    # ================================================================
    # ASYMMETRIC LEG-IN STRATEGY
    # ================================================================

    def _persist_asym_state(self, slug: str, state: AsymState):
        """Persist asym state via engine and push to web UI."""
        self.engine.asym_states[slug] = state.to_dict()
        self.engine._save_state()
        if self.state_manager:
            self.state_manager.update_asymmetric_state(slug, state.to_dict())

    def _remove_asym_state(self, slug: str):
        """Remove asym state from everywhere."""
        self._asym_states.pop(slug, None)
        self.engine.asym_states.pop(slug, None)
        self.engine._save_state()
        if self.state_manager:
            with self.state_manager._lock:
                self.state_manager._state.asymmetric_states.pop(slug, None)

    def _compute_asym_order_size(self) -> int:
        """Compute order size for asymmetric trades."""
        base = config.ORDER_SIZE // 2
        max_exposure = self.engine.balance * config.ASYM_MAX_EXPOSURE_PCT
        affordable = int(max_exposure / config.ASYM_LEG_CEILING) if config.ASYM_LEG_CEILING > 0 else 0
        return max(5, min(base, affordable))

    def _check_asymmetric(self, market: CryptoMarket, books: MarketBooks):
        """
        Strategy 2: Asymmetric leg-in.
        Dispatches to the appropriate handler based on current state.
        """
        slug = market.slug
        asym = self._asym_states.get(slug)

        if asym is None:
            self._asym_seek_entry(market, books)
        elif asym.status == "one_leg_held":
            self._asym_seek_completion(market, books, asym)
        elif asym.status == "abandoning":
            self._asym_try_abandon(market, books, asym)

    def _asym_seek_entry(self, market: CryptoMarket, books: MarketBooks):
        """Guard checks + buy the cheapest side if it's cheap enough."""
        slug = market.slug

        # --- Guard: capital reserve ---
        reserved = self.engine.starting_balance * config.ASYM_CAPITAL_RESERVE_PCT
        if self.engine.balance <= reserved:
            return

        # --- Guard: time fence ---
        if market.time_remaining < config.ASYM_MIN_TIME_FOR_ENTRY:
            return

        # --- Guard: max one-sided positions ---
        active_onesided = sum(
            1 for s in self._asym_states.values()
            if s.status in ("one_leg_held", "abandoning")
        )
        if active_onesided >= config.ASYM_MAX_ONESIDED:
            return

        # --- Find cheapest side ---
        yes_ask = books.yes_ask
        no_ask = books.no_ask
        if yes_ask is None and no_ask is None:
            return

        if yes_ask is not None and no_ask is not None:
            if yes_ask <= no_ask:
                cheap_side, cheap_price = "yes", yes_ask
            else:
                cheap_side, cheap_price = "no", no_ask
        elif yes_ask is not None:
            cheap_side, cheap_price = "yes", yes_ask
        else:
            cheap_side, cheap_price = "no", no_ask

        # --- Guard: price ceiling ---
        if cheap_price > config.ASYM_LEG_CEILING:
            return

        # --- Guard: exposure cap ---
        order_size = self._compute_asym_order_size()

        # Acquire lock
        lock = self._arb_locks.get(slug)
        if lock and not lock.acquire(blocking=False):
            return
        try:
            fill = self.engine.sim_buy(slug, market.asset, cheap_side, books, order_size)
            if not fill:
                return

            target_combined = config.ASYM_TARGET_COST
            state = AsymState(
                status="one_leg_held",
                first_leg_side=cheap_side,
                first_leg_time=time.time(),
                first_leg_price=fill.price,
                first_leg_size=fill.size,
                first_leg_cost=fill.cost + fill.fee,
                target_combined=target_combined,
            )
            self._asym_states[slug] = state
            self._persist_asym_state(slug, state)

            print(f"\n  {'='*60}")
            print(f"  ASYM ENTRY: {market.asset.upper()} | {slug}")
            print(f"  Bought {fill.size} {cheap_side.upper()} @ ${fill.price:.4f} "
                  f"(cost ${fill.cost + fill.fee:.4f})")
            print(f"  Target combined: ${target_combined:.4f} | "
                  f"Timeout: {config.ASYM_ABANDON_TIMEOUT}s")
            print(f"  {'='*60}")
        finally:
            if lock:
                lock.release()

    def _asym_seek_completion(self, market: CryptoMarket, books: MarketBooks, asym: AsymState):
        """Check if second leg is cheap enough, or if we should start abandoning."""
        slug = market.slug
        elapsed = time.time() - asym.first_leg_time

        # --- Timeout check ---
        if elapsed >= config.ASYM_ABANDON_TIMEOUT:
            asym.status = "abandoning"
            asym.abandon_reason = "timeout"
            self._asym_states[slug] = asym
            self._persist_asym_state(slug, asym)
            print(f"  ASYM TIMEOUT: {market.asset.upper()} {slug} -- "
                  f"switching to abandon after {elapsed:.0f}s")
            self._asym_try_abandon(market, books, asym)
            return

        # --- Check second leg price ---
        other_side = "no" if asym.first_leg_side == "yes" else "yes"
        other_book = books.yes_book if other_side == "yes" else books.no_book
        other_ask = other_book.best_ask
        if other_ask is None:
            return

        combined = asym.first_leg_price + other_ask
        if combined >= asym.target_combined:
            return  # Not cheap enough yet

        # --- Execute second leg ---
        lock = self._arb_locks.get(slug)
        if lock and not lock.acquire(blocking=False):
            return
        try:
            fill = self.engine.sim_buy(slug, market.asset, other_side, books, asym.first_leg_size)
            if not fill:
                return

            asym.status = "paired"
            asym.second_leg_price = fill.price
            self._asym_states[slug] = asym
            self._persist_asym_state(slug, asym)

            real_combined = asym.first_leg_price + fill.price
            profit = 1.0 - real_combined
            print(f"\n  {'='*60}")
            print(f"  ASYM PAIRED: {market.asset.upper()} | {slug}")
            print(f"  {asym.first_leg_side.upper()} @ ${asym.first_leg_price:.4f} + "
                  f"{other_side.upper()} @ ${fill.price:.4f} = ${real_combined:.4f}")
            print(f"  Expected profit: ${profit:.4f}/share on {fill.size} shares "
                  f"(waited {elapsed:.0f}s)")
            print(f"  {'='*60}")

            self._remove_asym_state(slug)
        finally:
            if lock:
                lock.release()

    def _asym_try_abandon(self, market: CryptoMarket, books: MarketBooks, asym: AsymState):
        """Sell first leg if bid >= stoploss threshold."""
        slug = market.slug
        side = asym.first_leg_side
        book = books.yes_book if side == "yes" else books.no_book
        best_bid = book.best_bid

        if best_bid is None or best_bid <= 0:
            return

        min_sell_price = asym.first_leg_price * config.ASYM_STOPLOSS_PCT
        if best_bid < min_sell_price:
            if not asym.abandon_reason.startswith("timeout"):
                asym.abandon_reason = f"bid ${best_bid:.4f} < stoploss ${min_sell_price:.4f}"
                self._persist_asym_state(slug, asym)
            return

        lock = self._arb_locks.get(slug)
        if lock and not lock.acquire(blocking=False):
            return
        try:
            fill = self.engine.sim_sell(slug, market.asset, side, books, asym.first_leg_size)
            if not fill:
                return

            loss = asym.first_leg_cost - (fill.cost - fill.fee)
            print(f"\n  {'='*60}")
            print(f"  ASYM ABANDON: {market.asset.upper()} | {slug}")
            print(f"  Sold {fill.size} {side.upper()} @ ${fill.price:.4f} "
                  f"(bought @ ${asym.first_leg_price:.4f})")
            print(f"  Loss: ${loss:.4f} | Reason: {asym.abandon_reason}")
            print(f"  {'='*60}")

            self._remove_asym_state(slug)
        finally:
            if lock:
                lock.release()

    def _publish_market_data(self, market: CryptoMarket, books: MarketBooks):
        """Publish market data to state manager for web UI."""
        if not self.state_manager:
            return

        yes_bids = [[level.price, level.size] for level in books.yes_book.bids[:10]]
        yes_asks = [[level.price, level.size] for level in books.yes_book.asks[:10]]
        no_bids = [[level.price, level.size] for level in books.no_book.bids[:10]]
        no_asks = [[level.price, level.size] for level in books.no_book.asks[:10]]

        arb_opportunity = False
        if books.combined_ask_cost and books.combined_ask_cost < config.TARGET_PAIR_COST:
            arb_opportunity = True

        yes_ask_size = books.yes_book.asks[0].size if books.yes_book.asks else 0
        no_ask_size = books.no_book.asks[0].size if books.no_book.asks else 0

        market_data = {
            "slug": market.slug,
            "asset": market.asset,
            "question": market.question,
            "end_time": market.end_time,
            "time_remaining": market.time_remaining,
            "yes_token_id": market.yes_token_id,
            "no_token_id": market.no_token_id,
            "yes_ask": books.yes_ask,
            "no_ask": books.no_ask,
            "yes_ask_size": yes_ask_size,
            "no_ask_size": no_ask_size,
            "combined_cost": books.combined_ask_cost,
            "arb_opportunity": arb_opportunity,
            "yes_book": {"bids": yes_bids, "asks": yes_asks},
            "no_book": {"bids": no_bids, "asks": no_asks}
        }

        self.state_manager.update_market(market.slug, market_data)

    def _settle_expired_market(self, slug: str):
        """Settle an expired market by checking the actual outcome."""
        market = self.active_markets.get(slug)
        if not market:
            return

        # Cooldown: don't retry settlement too frequently for deferred markets
        retry_after = self._settle_retry_after.get(slug, 0)
        if time.time() < retry_after:
            return

        # Clean up any asymmetric state for this market
        self._remove_asym_state(slug)

        if slug not in self.engine.positions:
            # No position -- just clean up
            token_ids = [market.yes_token_id, market.no_token_id]
            self.book_manager.unsubscribe(token_ids)
            for tid in token_ids:
                self._token_to_slug.pop(tid, None)
            self._arb_locks.pop(slug, None)
            self._settle_retry_after.pop(slug, None)
            del self.active_markets[slug]
            if self.state_manager:
                self.state_manager.remove_market(slug)
            return

        # Try to get the actual result from the API (retry up to 3 times)
        outcome = None
        for attempt in range(3):
            outcome = self._fetch_outcome(slug)
            if outcome:
                break
            time.sleep(2)

        if not outcome:
            pos = self.engine.positions[slug]
            if pos.yes_shares > 0 and pos.no_shares > 0:
                outcome = "up"  # Doesn't matter for paired positions
                print(f"\n  Outcome unavailable for {slug}, settling arb (either side wins)")
            elif market.condition_id and hasattr(self.engine, 'get_oracle_outcome'):
                # Try on-chain oracle for one-sided positions
                outcome = self.engine.get_oracle_outcome(market.condition_id)
                if outcome:
                    print(f"\n  On-chain outcome for {slug}: {outcome.upper()}")
                else:
                    # Defer — retry in 30 seconds
                    self._settle_retry_after[slug] = time.time() + 30
                    print(f"\n  [WAIT] Outcome unavailable for {slug} — "
                          f"retrying in 30s")
                    return
            else:
                # Defer — retry in 30 seconds
                self._settle_retry_after[slug] = time.time() + 30
                print(f"\n  [WAIT] Outcome unavailable for {slug} — "
                      f"retrying in 30s")
                return

        result = self.engine.settle_market(slug, outcome)
        if result:
            emoji = "+" if result.profit > 0 else "-"
            print(f"\n  [{emoji}] SETTLED: {market.asset.upper()} {slug} "
                  f"-> {outcome.upper()} | "
                  f"Invested: ${result.invested:.2f} -> Payout: ${result.payout:.2f} | "
                  f"Profit: ${result.profit:+.4f}")

        # Clean up
        self._settle_retry_after.pop(slug, None)
        token_ids = [market.yes_token_id, market.no_token_id]
        self.book_manager.unsubscribe(token_ids)
        for tid in token_ids:
            self._token_to_slug.pop(tid, None)
        self._arb_locks.pop(slug, None)

        del self.active_markets[slug]

        if self.state_manager:
            self.state_manager.remove_market(slug)
            self.state_manager.remove_position(slug)

    def _fetch_outcome(self, slug: str) -> Optional[str]:
        """Try to fetch the actual market outcome from Polymarket."""
        try:
            url = f"{config.GAMMA_HOST}/markets"
            resp = requests.get(url, params={"slug": slug}, timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                items = data if isinstance(data, list) else [data]
                for m in items:
                    if not isinstance(m, dict):
                        continue
                    outcomes_raw = m.get("outcomes", "[]")
                    prices_raw = m.get("outcomePrices", "[]")
                    try:
                        outcomes = json.loads(outcomes_raw) if isinstance(outcomes_raw, str) else outcomes_raw
                        prices = json.loads(prices_raw) if isinstance(prices_raw, str) else prices_raw
                    except (json.JSONDecodeError, TypeError):
                        continue
                    if m.get("closed"):
                        for i, price in enumerate(prices):
                            if float(price) > 0.9 and i < len(outcomes):
                                outcome_str = outcomes[i].lower()
                                if outcome_str in ("up", "yes"):
                                    return "up"
                                elif outcome_str in ("down", "no"):
                                    return "down"
        except Exception:
            pass
        return None

    def _print_banner(self):
        mode = "LIVE" if config.LIVE_MODE else "SANDBOX"
        print(f"""
{'='*65}
  POLYMARKET 5-MIN CRYPTO ARB BOT -- {mode} MODE
{'='*65}
  Strategy:   Pure arb + Asymmetric leg-in (asym={'ON' if config.ASYM_ENABLED else 'OFF'})
  Mode:       {mode}
  Feed:       WebSocket (real-time push)
  Execution:  Parallel legs (ThreadPoolExecutor)
  Assets:     {', '.join(a.upper() for a in config.ASSETS)}
  Threshold:  Combined ask < ${config.TARGET_PAIR_COST:.3f}
  Order size: up to {config.ORDER_SIZE} shares/leg (dynamic)
  Taker fee:  {config.TAKER_FEE_RATE*100:.1f}% base rate
{'='*65}
  Starting WebSocket feed + market discovery...
""")

    def _print_scan_summary(self):
        now = datetime.now(timezone.utc).strftime("%H:%M:%S")
        active = len([s for s, m in self.active_markets.items() if m.is_active])
        print(f"  [{now}] Scan #{self.scan_count} | "
              f"Active markets: {active} | "
              f"Arbs detected: {self.arb_detections} | "
              f"P&L: ${self.engine.total_pnl:+.4f}")

    def _print_final_summary(self):
        print(f"""
{'='*65}
  FINAL SUMMARY
{'='*65}""")
        self.engine.print_status()
        self.engine.print_trade_log(last_n=20)

        try:
            self.engine.export_results("sandbox_results.json")
        except:
            pass

        print(f"""
{'='*65}
  Total scans:  {self.scan_count}
  Arb signals:  {self.arb_detections}
  Total P&L:    ${self.engine.total_pnl:+,.4f}
  Final balance: ${self.engine.balance:,.2f}
{'='*65}
""")


def main():
    bot = ArbBot()
    bot.run()


if __name__ == "__main__":
    main()
