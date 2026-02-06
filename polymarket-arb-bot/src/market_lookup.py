"""
Market Lookup
=============
Discovers active 15-minute crypto up/down markets on Polymarket.

Market slug format: {asset}-updown-15m-{unix_timestamp}
e.g. btc-updown-15m-1768502700

The timestamp is the FLOOR of the current time to the nearest 15-min boundary.
These are EVENT slugs queried via the Gamma API, not the CLOB API.

Each market has two tokens:
  - First clobTokenId (Up): pays $1 if price goes up
  - Second clobTokenId (Down): pays $1 if price goes down
"""

import requests
import time
import json
import re
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Optional, List
from . import config


@dataclass
class CryptoMarket:
    """Represents a single 15-min up/down market."""
    asset: str                  # btc, eth, sol
    slug: str                   # btc-updown-15m-1768502700
    condition_id: str           # 0x... (market condition ID)
    yes_token_id: str           # clobTokenId for Up side
    no_token_id: str            # clobTokenId for Down side
    end_time: int               # unix timestamp when market closes
    question: str               # "Bitcoin Up or Down - ..."
    neg_risk: bool              # negRisk flag for order signing

    @property
    def time_remaining(self) -> int:
        """Seconds remaining until market closes."""
        return max(0, self.end_time - int(time.time()))

    @property
    def is_active(self) -> bool:
        return self.time_remaining > config.MIN_TIME_REMAINING

    def __str__(self):
        return (f"{self.asset.upper()} | {self.slug} | "
                f"{self.time_remaining}s remaining")


def _get_current_15m_timestamp() -> int:
    """Get the unix timestamp for the current 15-minute window start.

    Slug timestamps use floor division (round DOWN to window start),
    NOT ceil (which would give the window end).
    """
    now = int(time.time())
    period = 15 * 60  # 900 seconds
    return (now // period) * period


def _get_upcoming_15m_timestamps(count: int = 1) -> list[int]:
    """Get timestamps for current + next few 15-min windows."""
    base = _get_current_15m_timestamp()
    period = 15 * 60
    return [base + (i * period) for i in range(count)]


def _parse_market_from_gamma(asset: str, m: dict) -> Optional[CryptoMarket]:
    """Parse a CryptoMarket from a Gamma API market response.

    Gamma API uses camelCase fields:
      - conditionId, clobTokenIds (JSON string), outcomes (JSON string),
        negRisk, endDate, acceptingOrders, slug, question
    """
    # Parse clobTokenIds — stored as a JSON-encoded string
    clob_ids_raw = m.get("clobTokenIds", "[]")
    try:
        clob_token_ids = json.loads(clob_ids_raw) if isinstance(clob_ids_raw, str) else clob_ids_raw
    except (json.JSONDecodeError, TypeError):
        clob_token_ids = []

    if len(clob_token_ids) < 2:
        return None

    # Parse outcomes — stored as a JSON-encoded string
    outcomes_raw = m.get("outcomes", "[]")
    try:
        outcomes = json.loads(outcomes_raw) if isinstance(outcomes_raw, str) else outcomes_raw
    except (json.JSONDecodeError, TypeError):
        outcomes = ["Up", "Down"]

    # Map token IDs to Up/Down based on outcomes order
    yes_token_id = clob_token_ids[0]  # First is Up
    no_token_id = clob_token_ids[1]   # Second is Down
    for i, outcome in enumerate(outcomes):
        if outcome.lower() in ("up", "yes"):
            yes_token_id = clob_token_ids[i]
        elif outcome.lower() in ("down", "no"):
            no_token_id = clob_token_ids[i]

    # Parse end time from endDate
    end_date = m.get("endDate", "")
    try:
        end_dt = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
        end_ts = int(end_dt.timestamp())
    except (ValueError, TypeError):
        end_ts = int(time.time()) + 900  # fallback 15 min

    slug = m.get("slug", m.get("market_slug", ""))

    market = CryptoMarket(
        asset=asset,
        slug=slug,
        condition_id=m.get("conditionId", m.get("condition_id", "")),
        yes_token_id=str(yes_token_id),
        no_token_id=str(no_token_id),
        end_time=end_ts,
        question=m.get("question", ""),
        neg_risk=m.get("negRisk", m.get("neg_risk", False)),
    )

    if market.time_remaining > 0 and market.condition_id:
        return market
    return None


def discover_markets_by_slug(asset: str) -> list[CryptoMarket]:
    """
    Discover markets by constructing expected slugs and querying Gamma API.

    This is the primary and most reliable discovery method.
    Slug format: {asset}-updown-15m-{unix_timestamp}
    Queried via: GET gamma-api.polymarket.com/markets?slug={slug}
    """
    markets = []
    timestamps = _get_upcoming_15m_timestamps()

    for ts in timestamps:
        slug = f"{asset}-updown-15m-{ts}"
        try:
            url = f"{config.GAMMA_HOST}/markets"
            resp = requests.get(url, params={"slug": slug}, timeout=5)
            if resp.status_code != 200:
                continue

            data = resp.json()
            # Response is a list of markets matching the slug
            items = data if isinstance(data, list) else [data]

            for m in items:
                if not isinstance(m, dict):
                    continue
                # Only include markets that are accepting orders
                if not m.get("acceptingOrders", m.get("accepting_orders", False)):
                    continue

                market = _parse_market_from_gamma(asset, m)
                if market:
                    markets.append(market)

        except Exception as e:
            print(f"  [SLUG LOOKUP ERROR] {slug}: {e}")
            continue

    return markets


def discover_markets_gamma(asset: str) -> list[CryptoMarket]:
    """
    Discover active 15-min markets via Gamma events API.
    Constructs the event slug and fetches markets from the event.
    """
    markets = []
    timestamps = _get_upcoming_15m_timestamps()

    for ts in timestamps:
        slug = f"{asset}-updown-15m-{ts}"
        try:
            url = f"{config.GAMMA_HOST}/events"
            resp = requests.get(url, params={"slug": slug}, timeout=5)
            if resp.status_code != 200:
                continue

            data = resp.json()
            events = data if isinstance(data, list) else [data]

            for event in events:
                if not isinstance(event, dict):
                    continue
                for m in event.get("markets", []):
                    if not isinstance(m, dict):
                        continue
                    market = _parse_market_from_gamma(asset, m)
                    if market:
                        markets.append(market)

        except Exception as e:
            print(f"  [GAMMA EVENT ERROR] {slug}: {e}")
            continue

    markets.sort(key=lambda m: m.end_time)
    return markets


def find_active_markets(asset: str) -> List[CryptoMarket]:
    """
    Try discovery methods and return active markets.
    Priority: Slug-based Gamma lookup > Gamma events API
    """
    # Primary: construct slugs and query Gamma /markets
    markets = discover_markets_by_slug(asset)
    if markets:
        return [m for m in markets if m.is_active]

    # Fallback: query Gamma events
    markets = discover_markets_gamma(asset)
    if markets:
        return [m for m in markets if m.is_active]

    return []
