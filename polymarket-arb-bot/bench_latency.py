"""
Synthetic latency benchmark — measures each phase of order execution.
Run on fly.io: flyctl ssh console -C "python bench_latency.py"
"""
import time
import os
import sys
import json
from concurrent.futures import ThreadPoolExecutor

# Load env
from dotenv import load_dotenv
load_dotenv()

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType, BalanceAllowanceParams, AssetType
from py_clob_client.order_builder.constants import BUY

CLOB_HOST = os.getenv("CLOB_HOST", "https://clob.polymarket.com")
PRIVATE_KEY = os.getenv("PRIVATE_KEY", "")
CHAIN_ID = 137
PROXY_URL = os.getenv("PROXY_URL", "")

if not PRIVATE_KEY:
    print("ERROR: PRIVATE_KEY not set")
    sys.exit(1)

# --- Setup HTTP/2 client (same as live_engine) ---
import httpx
from py_clob_client.http_helpers import helpers
timeout = float(os.getenv("LIVE_ORDER_TIMEOUT", "5.0"))
if PROXY_URL:
    helpers._http_client = httpx.Client(http2=True, proxy=PROXY_URL, timeout=timeout)
    print(f"Proxy: {PROXY_URL.split('@')[-1] if '@' in PROXY_URL else 'configured'}")
else:
    helpers._http_client = httpx.Client(http2=True, timeout=timeout)
    print(f"Direct HTTP/2 (no proxy, timeout={timeout}s)")
# Pre-warm connection
helpers._http_client.get(f"{CLOB_HOST}/time")
print("HTTP/2 connection pre-warmed")

# --- Init client ---
client = ClobClient(CLOB_HOST, key=PRIVATE_KEY, chain_id=CHAIN_ID)
client.set_api_creds(client.create_or_derive_api_creds())

# Detect proxy wallet
proxy_balance_resp = client.get_balance_allowance(
    BalanceAllowanceParams(asset_type=AssetType.COLLATERAL, signature_type=1))
proxy_bal = float(proxy_balance_resp.get("balance", 0)) / 1e6

if proxy_bal > 0:
    # Re-init with POLY_PROXY
    from web3 import Web3
    PROXY_FACTORY = "0xaB45c5A4B0c941a2F231C04C3f49182e1A254052"
    PROXY_INIT_CODE_HASH = bytes.fromhex(
        "d21df8dc65880a8606f09fe0ce3df9b8869287ab0b058be05aa9e8af6330a00b")
    w3 = Web3()
    acct = w3.eth.account.from_key(PRIVATE_KEY)
    eoa_bytes = bytes.fromhex(acct.address[2:].lower())
    salt = w3.keccak(eoa_bytes)
    factory_bytes = bytes.fromhex(PROXY_FACTORY[2:])
    proxy_raw = w3.keccak(b'\xff' + factory_bytes + salt + PROXY_INIT_CODE_HASH)
    proxy_address = w3.to_checksum_address(proxy_raw[12:].hex())

    old_creds = client.creds
    client = ClobClient(CLOB_HOST, key=PRIVATE_KEY, chain_id=CHAIN_ID,
                        signature_type=1, funder=proxy_address)
    client.set_api_creds(old_creds)
    print(f"Proxy wallet: {proxy_address} (${proxy_bal:.2f})")

# --- Find a real token_id from active markets ---
import requests as req
GAMMA_HOST = "https://gamma-api.polymarket.com"
resp = req.get(f"{GAMMA_HOST}/markets", params={
    "tag": "crypto", "closed": "false", "limit": "5"}, timeout=10)
markets = resp.json()
# Find one with token IDs
yes_token = None
no_token = None
for m in markets:
    tokens = m.get("clobTokenIds")
    if tokens and len(tokens) >= 2:
        # Use JSON parse if string
        if isinstance(tokens, str):
            tokens = json.loads(tokens)
        yes_token = tokens[0]
        no_token = tokens[1]
        print(f"Market: {m.get('question', 'unknown')[:60]}")
        break

if not yes_token:
    print("ERROR: No market with token IDs found")
    sys.exit(1)

# Min order value is $1, so use size that exceeds it
BENCH_PRICE = 0.01
BENCH_SIZE = 150  # 150 * $0.01 = $1.50 (above $1 min, won't fill at $0.01)

print(f"\n{'='*60}")
print(f"  LATENCY BENCHMARK")
print(f"{'='*60}\n")

results = {}
N = 3  # runs per test

# ==========================================================
# TEST 1: Cache warming (cold — 3 HTTP GETs per token)
# ==========================================================
# Force clear internal caches
client._ClobClient__tick_sizes = {}
client._ClobClient__neg_risk = {}
client._ClobClient__fee_rates = {}

times = []
for i in range(N):
    # Clear caches each run
    client._ClobClient__tick_sizes = {}
    client._ClobClient__neg_risk = {}
    client._ClobClient__fee_rates = {}
    t0 = time.monotonic()
    client.get_tick_size(yes_token)
    client.get_neg_risk(yes_token)
    client.get_fee_rate_bps(yes_token)
    elapsed = (time.monotonic() - t0) * 1000
    times.append(elapsed)

results["cache_warm_1token"] = times
avg = sum(times) / len(times)
print(f"1. Cache warm (1 token, 3 GETs):  {avg:.0f}ms avg  [{', '.join(f'{t:.0f}' for t in times)}]")

# Both tokens
times = []
for i in range(N):
    client._ClobClient__tick_sizes = {}
    client._ClobClient__neg_risk = {}
    client._ClobClient__fee_rates = {}
    t0 = time.monotonic()
    for tid in [yes_token, no_token]:
        client.get_tick_size(tid)
        client.get_neg_risk(tid)
        client.get_fee_rate_bps(tid)
    elapsed = (time.monotonic() - t0) * 1000
    times.append(elapsed)

results["cache_warm_2tokens"] = times
avg = sum(times) / len(times)
print(f"2. Cache warm (2 tokens, 6 GETs): {avg:.0f}ms avg  [{', '.join(f'{t:.0f}' for t in times)}]")

# ==========================================================
# TEST 2a: Verify cache is warm (individual lookups)
# ==========================================================
times_ts = []
times_nr = []
times_fr = []
for i in range(N):
    t0 = time.monotonic()
    client.get_tick_size(yes_token)
    times_ts.append((time.monotonic() - t0) * 1000)

    t0 = time.monotonic()
    client.get_neg_risk(yes_token)
    times_nr.append((time.monotonic() - t0) * 1000)

    t0 = time.monotonic()
    client.get_fee_rate_bps(yes_token)
    times_fr.append((time.monotonic() - t0) * 1000)

print(f"2a. Cache hit tick_size:           {sum(times_ts)/N:.3f}ms avg")
print(f"2b. Cache hit neg_risk:            {sum(times_nr)/N:.3f}ms avg")
print(f"2c. Cache hit fee_rate:            {sum(times_fr)/N:.3f}ms avg")

# ==========================================================
# TEST 2d: Pure EIP-712 signing (no HTTP)
# ==========================================================
from py_clob_client.clob_types import CreateOrderOptions
tick = client.get_tick_size(yes_token)
neg = client.get_neg_risk(yes_token)
fee = client.get_fee_rate_bps(yes_token)
times = []
for i in range(N):
    t0 = time.monotonic()
    # Call create_order with all values pre-provided to skip HTTP
    s = client.create_order(
        OrderArgs(token_id=yes_token, price=BENCH_PRICE, size=BENCH_SIZE, side=BUY),
        CreateOrderOptions(tick_size=tick, neg_risk=neg)
    )
    elapsed = (time.monotonic() - t0) * 1000
    times.append(elapsed)

results["sign_with_options"] = times
avg = sum(times) / len(times)
print(f"2d. Sign with pre-filled options:  {avg:.1f}ms avg  [{', '.join(f'{t:.1f}' for t in times)}]")

# ==========================================================
# TEST 3: Sequential signing (cache warm)
# ==========================================================
times = []
for i in range(N):
    t0 = time.monotonic()
    s1 = client.create_order(OrderArgs(token_id=yes_token, price=BENCH_PRICE, size=BENCH_SIZE, side=BUY))
    s2 = client.create_order(OrderArgs(token_id=no_token, price=BENCH_PRICE, size=BENCH_SIZE, side=BUY))
    elapsed = (time.monotonic() - t0) * 1000
    times.append(elapsed)

results["sign_sequential"] = times
avg = sum(times) / len(times)
print(f"3. Sequential sign (2 orders):    {avg:.0f}ms avg  [{', '.join(f'{t:.0f}' for t in times)}]")

# ==========================================================
# TEST 3: Parallel signing (cache warm)
# ==========================================================
times = []
for i in range(N):
    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(client.create_order, OrderArgs(token_id=yes_token, price=BENCH_PRICE, size=BENCH_SIZE, side=BUY))
        f2 = pool.submit(client.create_order, OrderArgs(token_id=no_token, price=BENCH_PRICE, size=BENCH_SIZE, side=BUY))
        s1 = f1.result(timeout=5)
        s2 = f2.result(timeout=5)
    elapsed = (time.monotonic() - t0) * 1000
    times.append(elapsed)

results["sign_parallel"] = times
avg = sum(times) / len(times)
print(f"4. Parallel sign (2 orders):      {avg:.0f}ms avg  [{', '.join(f'{t:.0f}' for t in times)}]")

# ==========================================================
# TEST 4: Pre-signed cache lookup
# ==========================================================
cache = {}
s1 = client.create_order(OrderArgs(token_id=yes_token, price=BENCH_PRICE, size=BENCH_SIZE, side=BUY))
s2 = client.create_order(OrderArgs(token_id=no_token, price=BENCH_PRICE, size=BENCH_SIZE, side=BUY))
cache[(yes_token, BENCH_PRICE, BENCH_SIZE, "BUY")] = s1
cache[(no_token, BENCH_PRICE, BENCH_SIZE, "BUY")] = s2

times = []
for i in range(N):
    t0 = time.monotonic()
    hit1 = cache.get((yes_token, BENCH_PRICE, BENCH_SIZE, "BUY"))
    hit2 = cache.get((no_token, BENCH_PRICE, BENCH_SIZE, "BUY"))
    elapsed = (time.monotonic() - t0) * 1000
    times.append(elapsed)

results["presign_lookup"] = times
avg = sum(times) / len(times)
print(f"5. Pre-signed cache lookup:       {avg:.4f}ms avg  [{', '.join(f'{t:.4f}' for t in times)}]")

# ==========================================================
# TEST 5: POST order (FOK at $0.01 — will be killed, not filled)
# ==========================================================
times = []
for i in range(N):
    signed = client.create_order(OrderArgs(token_id=yes_token, price=BENCH_PRICE, size=BENCH_SIZE, side=BUY))
    t0 = time.monotonic()
    try:
        resp = client.post_order(signed, OrderType.FOK)
    except Exception:
        pass  # FOK killed is expected — still measures round-trip
    elapsed = (time.monotonic() - t0) * 1000
    times.append(elapsed)

results["post_order"] = times
avg = sum(times) / len(times)
print(f"6. POST /order (FOK, killed):     {avg:.0f}ms avg  [{', '.join(f'{t:.0f}' for t in times)}]")

# ==========================================================
# TEST 6: Batch POST (2 orders, both killed)
# ==========================================================
from py_clob_client.clob_types import PostOrdersArgs
times = []
for i in range(N):
    s1 = client.create_order(OrderArgs(token_id=yes_token, price=BENCH_PRICE, size=BENCH_SIZE, side=BUY))
    s2 = client.create_order(OrderArgs(token_id=no_token, price=BENCH_PRICE, size=BENCH_SIZE, side=BUY))
    t0 = time.monotonic()
    try:
        resp = client.post_orders([
            PostOrdersArgs(order=s1, orderType=OrderType.FOK),
            PostOrdersArgs(order=s2, orderType=OrderType.FOK),
        ])
    except Exception:
        pass  # FOK killed is expected
    elapsed = (time.monotonic() - t0) * 1000
    times.append(elapsed)

results["post_batch"] = times
avg = sum(times) / len(times)
print(f"7. POST /orders batch (2, killed): {avg:.0f}ms avg  [{', '.join(f'{t:.0f}' for t in times)}]")

# ==========================================================
# TEST 7: Balance reconciliation
# ==========================================================
times = []
for i in range(N):
    t0 = time.monotonic()
    resp = client.get_balance_allowance(
        BalanceAllowanceParams(asset_type=AssetType.COLLATERAL, signature_type=1))
    elapsed = (time.monotonic() - t0) * 1000
    times.append(elapsed)

results["balance_check"] = times
avg = sum(times) / len(times)
print(f"8. Balance reconciliation:        {avg:.0f}ms avg  [{', '.join(f'{t:.0f}' for t in times)}]")

# ==========================================================
# TEST 8: Full pipeline — sign parallel + batch POST (no reconcile)
# ==========================================================
times_sign = []
times_post = []
times_total = []
for i in range(N):
    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(client.create_order, OrderArgs(token_id=yes_token, price=BENCH_PRICE, size=BENCH_SIZE, side=BUY))
        f2 = pool.submit(client.create_order, OrderArgs(token_id=no_token, price=BENCH_PRICE, size=BENCH_SIZE, side=BUY))
        s1 = f1.result(timeout=5)
        s2 = f2.result(timeout=5)
    t_sign = time.monotonic()
    try:
        resp = client.post_orders([
            PostOrdersArgs(order=s1, orderType=OrderType.FOK),
            PostOrdersArgs(order=s2, orderType=OrderType.FOK),
        ])
    except Exception:
        pass
    t_post = time.monotonic()
    times_sign.append((t_sign - t0) * 1000)
    times_post.append((t_post - t_sign) * 1000)
    times_total.append((t_post - t0) * 1000)

results["pipeline_sign"] = times_sign
results["pipeline_post"] = times_post
results["pipeline_total"] = times_total

print(f"\n{'='*60}")
print(f"  FULL PIPELINE (parallel sign + batch POST)")
print(f"{'='*60}")
print(f"  Sign:  {sum(times_sign)/len(times_sign):.0f}ms avg  [{', '.join(f'{t:.0f}' for t in times_sign)}]")
print(f"  POST:  {sum(times_post)/len(times_post):.0f}ms avg  [{', '.join(f'{t:.0f}' for t in times_post)}]")
print(f"  Total: {sum(times_total)/len(times_total):.0f}ms avg  [{', '.join(f'{t:.0f}' for t in times_total)}]")

# ==========================================================
# TEST 9: Full pipeline with pre-signed orders
# ==========================================================
times_total_presigned = []
for i in range(N):
    # Pre-sign ahead of time
    s1 = client.create_order(OrderArgs(token_id=yes_token, price=BENCH_PRICE, size=BENCH_SIZE, side=BUY))
    s2 = client.create_order(OrderArgs(token_id=no_token, price=BENCH_PRICE, size=BENCH_SIZE, side=BUY))
    # Now measure just the POST
    t0 = time.monotonic()
    try:
        resp = client.post_orders([
            PostOrdersArgs(order=s1, orderType=OrderType.FOK),
            PostOrdersArgs(order=s2, orderType=OrderType.FOK),
        ])
    except Exception:
        pass
    elapsed = (time.monotonic() - t0) * 1000
    times_total_presigned.append(elapsed)

results["pipeline_presigned"] = times_total_presigned
avg = sum(times_total_presigned) / len(times_total_presigned)
print(f"\n  Pre-signed pipeline (POST only): {avg:.0f}ms avg  [{', '.join(f'{t:.0f}' for t in times_total_presigned)}]")

print(f"\n{'='*60}")
print(f"  SUMMARY")
print(f"{'='*60}")
print(f"  Before optimizations (sequential sign + POST + reconcile):")
old_sign = sum(results['sign_sequential']) / len(results['sign_sequential'])
old_post = sum(results['post_batch']) / len(results['post_batch'])
old_recon = sum(results['balance_check']) / len(results['balance_check'])
print(f"    Sign:      {old_sign:.0f}ms")
print(f"    POST:      {old_post:.0f}ms")
print(f"    Reconcile: {old_recon:.0f}ms (blocking)")
print(f"    TOTAL:     {old_sign + old_post + old_recon:.0f}ms")

print(f"\n  After optimizations (pre-signed + POST + bg reconcile):")
new_post = sum(results['pipeline_presigned']) / len(results['pipeline_presigned'])
print(f"    Sign:      ~0ms (pre-signed)")
print(f"    POST:      {new_post:.0f}ms")
print(f"    Reconcile: 0ms (background)")
print(f"    TOTAL:     {new_post:.0f}ms")

print(f"\n  Speedup: {old_sign + old_post + old_recon:.0f}ms -> {new_post:.0f}ms "
      f"({(1 - new_post/(old_sign + old_post + old_recon))*100:.0f}% faster)")
print(f"{'='*60}")
