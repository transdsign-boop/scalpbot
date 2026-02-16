"""
Orderbook
=========
Fetches and analyzes orderbooks from Polymarket's CLOB API.
No authentication required for reading orderbooks.

Polymarket orderbooks have bids AND asks (unlike Kalshi which only shows bids).
Key property: YES price + NO price ≈ 1.00 in efficient markets.
When YES ask + NO ask < 1.00, there's an arb.
"""

import requests
from dataclasses import dataclass, field
from typing import Optional
from . import config


@dataclass
class BookLevel:
    price: float   # 0.00 - 1.00
    size: float    # number of shares


@dataclass
class OrderBook:
    """Parsed orderbook for one token (YES or NO)."""
    token_id: str
    bids: list[BookLevel] = field(default_factory=list)  # sorted low->high
    asks: list[BookLevel] = field(default_factory=list)  # sorted low->high

    @property
    def best_bid(self) -> Optional[float]:
        """Highest bid price."""
        return self.bids[-1].price if self.bids else None

    @property
    def best_ask(self) -> Optional[float]:
        """Lowest ask price."""
        return self.asks[0].price if self.asks else None

    @property
    def spread(self) -> Optional[float]:
        if self.best_bid and self.best_ask:
            return self.best_ask - self.best_bid
        return None

    @property
    def mid(self) -> Optional[float]:
        if self.best_bid and self.best_ask:
            return (self.best_bid + self.best_ask) / 2
        return None

    def depth_at_ask(self, max_shares: int) -> tuple[float, float]:
        """
        Walk the ask side to find avg fill price for buying `max_shares`.
        Returns: (avg_price, fillable_qty)
        """
        total_cost = 0.0
        total_qty = 0.0

        for level in self.asks:  # already sorted low->high
            can_fill = min(level.size, max_shares - total_qty)
            total_cost += level.price * can_fill
            total_qty += can_fill
            if total_qty >= max_shares:
                break

        avg_price = total_cost / total_qty if total_qty > 0 else 0
        return avg_price, total_qty

    def depth_at_bid(self, max_shares: int) -> tuple[float, float]:
        """Walk the bid side to find avg fill price for selling."""
        total_proceeds = 0.0
        total_qty = 0.0

        for level in reversed(self.bids):  # highest first
            can_fill = min(level.size, max_shares - total_qty)
            total_proceeds += level.price * can_fill
            total_qty += can_fill
            if total_qty >= max_shares:
                break

        avg_price = total_proceeds / total_qty if total_qty > 0 else 0
        return avg_price, total_qty


@dataclass
class MarketBooks:
    """Combined orderbooks for both sides of a binary market."""
    yes_book: OrderBook
    no_book: OrderBook

    @property
    def yes_ask(self) -> Optional[float]:
        return self.yes_book.best_ask

    @property
    def no_ask(self) -> Optional[float]:
        return self.no_book.best_ask

    @property
    def combined_ask_cost(self) -> Optional[float]:
        """Cost to buy 1 YES + 1 NO at best asks."""
        if self.yes_ask is not None and self.no_ask is not None:
            return self.yes_ask + self.no_ask
        return None

    @property
    def arb_profit(self) -> Optional[float]:
        """Profit per pair if combined cost < 1.00."""
        cost = self.combined_ask_cost
        if cost is not None and cost < 1.0:
            return 1.0 - cost
        return None

    def depth_aware_cost(self, size: int) -> tuple[float, float, int, int]:
        """
        Calculate actual fill cost accounting for orderbook depth.
        Returns: (yes_avg_price, no_avg_price, yes_fillable, no_fillable)
        """
        yes_avg, yes_fill = self.yes_book.depth_at_ask(size)
        no_avg, no_fill = self.no_book.depth_at_ask(size)
        return yes_avg, no_avg, int(yes_fill), int(no_fill)


def fetch_orderbook(token_id: str) -> OrderBook:
    """Fetch orderbook for a single token from CLOB API."""
    url = f"{config.CLOB_HOST}/book"
    params = {"token_id": token_id}

    try:
        resp = requests.get(url, params=params, timeout=5)
        resp.raise_for_status()
        data = resp.json()

        bids = []
        asks = []

        for b in data.get("bids", []):
            bids.append(BookLevel(
                price=float(b.get("price", 0)),
                size=float(b.get("size", 0)),
            ))

        for a in data.get("asks", []):
            asks.append(BookLevel(
                price=float(a.get("price", 0)),
                size=float(a.get("size", 0)),
            ))

        # Sort bids low->high, asks low->high
        bids.sort(key=lambda x: x.price)
        asks.sort(key=lambda x: x.price)

        return OrderBook(token_id=token_id, bids=bids, asks=asks)

    except Exception as e:
        print(f"  [BOOK ERROR] {token_id[:20]}...: {e}")
        return OrderBook(token_id=token_id)


def fetch_market_books(yes_token_id: str, no_token_id: str) -> MarketBooks:
    """Fetch both orderbooks for a binary market."""
    yes_book = fetch_orderbook(yes_token_id)
    no_book = fetch_orderbook(no_token_id)
    return MarketBooks(yes_book=yes_book, no_book=no_book)


def compute_taker_fee(price: float, size: float, action: str = "buy") -> float:
    """
    Compute Polymarket taker fee.
    Buy:  fee = base_rate * min(price, 1-price) * (size / price)
    Sell: fee = base_rate * min(price, 1-price) * size
    Rounded to 4dp, minimum 0.0001 USDC.
    """
    if price <= 0 or size <= 0:
        return 0.0
    complement = min(price, 1.0 - price)
    if action == "buy":
        raw = config.TAKER_FEE_RATE * complement * (size / price)
    else:
        raw = config.TAKER_FEE_RATE * complement * size
    fee = round(raw, 4)
    return fee if fee >= 0.0001 else 0.0


def format_book(book: OrderBook, label: str, depth: int = 5) -> str:
    """Pretty-print an orderbook."""
    lines = [f"  {label} Book (token: ...{book.token_id[-8:]})"]
    lines.append(f"  {'ASKS':>30}")

    # Show top asks (reversed so highest at top)
    top_asks = book.asks[:depth]
    for level in reversed(top_asks):
        bar = "█" * min(int(level.size / 10), 30)
        lines.append(f"    ${level.price:.4f}  {level.size:>10.1f}  {bar}")

    lines.append(f"  {'--- spread ---':>30}")

    # Show top bids
    top_bids = book.bids[-depth:] if book.bids else []
    for level in reversed(top_bids):
        bar = "█" * min(int(level.size / 10), 30)
        lines.append(f"    ${level.price:.4f}  {level.size:>10.1f}  {bar}")

    lines.append(f"  Best bid: {book.best_bid}  Best ask: {book.best_ask}  "
                 f"Spread: {book.spread}")

    return "\n".join(lines)
