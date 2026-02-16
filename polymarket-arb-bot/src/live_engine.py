"""
Live Trading Engine
====================
Submits real FOK orders to Polymarket's CLOB via py-clob-client.
Drop-in replacement for SandboxEngine — same interface, real money.
"""

import time
import logging
import threading
from typing import Optional
from concurrent.futures import ThreadPoolExecutor

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType
from py_clob_client.order_builder.constants import BUY, SELL
from web3 import Web3

from .sandbox import BaseEngine, SimulatedFill
from .orderbook import MarketBooks, compute_taker_fee
from .approve import (
    USDC, CTF_EXCHANGE, NEG_RISK_CTF_EXCHANGE, CTF_TOKEN,
    NEG_RISK_ADAPTER, ERC20_ABI, ERC1155_ABI,
)
from . import config

logger = logging.getLogger(__name__)

# Polymarket Proxy Wallet Factory (CREATE2 derivation)
PROXY_FACTORY = "0xaB45c5A4B0c941a2F231C04C3f49182e1A254052"
PROXY_INIT_CODE_HASH = bytes.fromhex(
    "d21df8dc65880a8606f09fe0ce3df9b8869287ab0b058be05aa9e8af6330a00b"
)

# Minimal ABI for balanceOf (read-only)
BALANCE_OF_ABI = [
    {
        "inputs": [{"name": "account", "type": "address"}],
        "name": "balanceOf",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
]

# --- Redemption ABIs ---

# ProxyWalletFactory.proxy(ProxyCall[] calls) — routes calls through proxy wallet
FACTORY_PROXY_ABI = [
    {
        "inputs": [
            {
                "components": [
                    {"name": "typeCode", "type": "uint8"},
                    {"name": "to", "type": "address"},
                    {"name": "value", "type": "uint256"},
                    {"name": "data", "type": "bytes"},
                ],
                "name": "calls",
                "type": "tuple[]",
            }
        ],
        "name": "proxy",
        "outputs": [{"name": "returnValues", "type": "bytes[]"}],
        "stateMutability": "payable",
        "type": "function",
    }
]

# CTF.redeemPositions — for standard (non-neg-risk) markets
CTF_REDEEM_ABI = [
    {
        "inputs": [
            {"name": "collateralToken", "type": "address"},
            {"name": "parentCollectionId", "type": "bytes32"},
            {"name": "conditionId", "type": "bytes32"},
            {"name": "indexSets", "type": "uint256[]"},
        ],
        "name": "redeemPositions",
        "outputs": [],
        "stateMutability": "nonpayable",
        "type": "function",
    },
    {
        "inputs": [{"name": "", "type": "bytes32"}],
        "name": "payoutDenominator",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "inputs": [{"name": "", "type": "bytes32"}, {"name": "", "type": "uint256"}],
        "name": "payoutNumerators",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
]

# NegRiskAdapter.redeemPositions — for neg-risk markets
NEG_RISK_REDEEM_ABI = [
    {
        "inputs": [
            {"name": "conditionId", "type": "bytes32"},
            {"name": "indexSets", "type": "uint256[]"},
        ],
        "name": "redeemPositions",
        "outputs": [],
        "stateMutability": "nonpayable",
        "type": "function",
    },
]

# ERC1155 balanceOf — check on-chain token holdings for position reconciliation
ERC1155_BALANCE_ABI = [
    {
        "inputs": [
            {"name": "account", "type": "address"},
            {"name": "id", "type": "uint256"},
        ],
        "name": "balanceOf",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
]

# CallType.CALL = 1 (from ProxyWalletLib.CallType enum: INVALID=0, CALL=1, DELEGATECALL=2)
PROXY_CALL_TYPE_CALL = 1


class LiveEngine(BaseEngine):
    """
    Real order execution engine using py-clob-client.
    Submits FOK (fill-or-kill) orders to Polymarket CLOB.

    Safety defaults:
    - LIVE_DRY_RUN=true (default): logs what it WOULD do, simulates locally
    - LIVE_MAX_ORDER_VALUE=$50: hard cap on single order value
    - FOK orders only: no partial fills, no hanging orders
    """

    def __init__(self, starting_balance: float = None, state_manager=None):
        # Validate requirements before anything else
        if not config.PRIVATE_KEY:
            raise RuntimeError("LIVE_MODE requires PRIVATE_KEY env var")

        # Store state_manager early so _publish_error works during init
        self.state_manager = state_manager
        self._creds_available = False
        self._w3 = None
        self._wallet_address = None
        self._usdc_contract = None
        self._last_balance_refresh = 0.0
        self.client = None

        # Initialize base FIRST so state_manager gets a balance immediately
        # (even if subsequent steps fail, the UI won't show $0)
        super().__init__(starting_balance=starting_balance, state_manager=state_manager)

        # --- HTTP/2 client setup: monkey-patch py-clob-client for connection pooling ---
        try:
            import httpx
            from py_clob_client.http_helpers import helpers
            if config.PROXY_URL:
                from urllib.parse import urlparse
                proxy_host = urlparse(config.PROXY_URL).hostname
                helpers._http_client = httpx.Client(
                    http2=True, proxy=config.PROXY_URL,
                    timeout=config.LIVE_ORDER_TIMEOUT,
                )
                logger.info(f"HTTP/2 client with proxy: {proxy_host} "
                            f"(timeout={config.LIVE_ORDER_TIMEOUT}s)")
            else:
                helpers._http_client = httpx.Client(
                    http2=True,
                    timeout=config.LIVE_ORDER_TIMEOUT,
                )
                logger.info(f"HTTP/2 client configured (direct, no proxy) "
                            f"(timeout={config.LIVE_ORDER_TIMEOUT}s)")
            # Pre-warm: establish TLS + HTTP/2 connection
            try:
                helpers._http_client.get(f"{config.CLOB_HOST}/time")
                logger.info("HTTP/2 connection pre-warmed")
            except Exception as warmup_err:
                logger.warning(f"Connection pre-warm failed (non-fatal): {warmup_err}")
            # Start keepalive thread to prevent HTTP/2 connection idle death
            self._keepalive_thread = threading.Thread(
                target=self._connection_keepalive, daemon=True, name="http-keepalive")
            self._keepalive_thread.start()
        except Exception as e:
            logger.error(f"Failed to configure HTTP client: {e}")
            self._publish_error(f"HTTP client setup failed: {e}", context="init")

        # Initialize CLOB client
        try:
            self.client = ClobClient(
                config.CLOB_HOST,
                key=config.PRIVATE_KEY,
                chain_id=config.CHAIN_ID,
            )
        except Exception as e:
            self._publish_error(f"CLOB client init failed: {e}", context="init")
            if not config.LIVE_DRY_RUN:
                raise
            logger.warning(f"CLOB client init failed (dry run continues): {e}")

        # --- Graceful credential derivation ---
        if self.client:
            try:
                self.client.set_api_creds(self.client.create_or_derive_api_creds())
                self._creds_available = True
                logger.info("CLOB API credentials derived successfully")
            except Exception as e:
                if config.LIVE_DRY_RUN:
                    logger.warning(f"API creds failed (dry run will use sandbox simulation): {e}")
                else:
                    self._publish_error(f"Failed to derive CLOB API credentials: {e}", context="init")
                    raise RuntimeError(f"Failed to derive CLOB API credentials: {e}")

        # --- Web3 setup for on-chain checks ---
        try:
            self._w3 = Web3(Web3.HTTPProvider(config.POLYGON_RPC))
            if self._w3.is_connected():
                account = self._w3.eth.account.from_key(config.PRIVATE_KEY)
                self._wallet_address = account.address
                self._usdc_contract = self._w3.eth.contract(
                    address=Web3.to_checksum_address(USDC),
                    abi=BALANCE_OF_ABI,
                )
                logger.info(f"Web3 connected — wallet: {self._wallet_address}")
                # Check MATIC balance for redemption gas
                matic_bal = self._w3.eth.get_balance(self._wallet_address)
                matic_amount = self._w3.from_wei(matic_bal, "ether")
                if matic_amount < 0.01:
                    logger.warning(f"Low MATIC balance: {matic_amount:.6f} — needed for on-chain redemption gas")
                    self._publish_error(
                        f"Low MATIC: {matic_amount:.6f} POL — deposit POL for redemption gas",
                        level="warn", context="init — need ~0.01 POL for redemptions",
                    )
                else:
                    logger.info(f"MATIC/POL balance: {matic_amount:.4f} (sufficient for gas)")
                self._check_allowances()
            else:
                raise ConnectionError("Web3 not connected")
        except Exception as e:
            if config.LIVE_DRY_RUN:
                logger.warning(f"Web3 setup failed (dry run continues without on-chain checks): {e}")
            else:
                logger.warning(f"Web3 setup failed (continuing without on-chain checks): {e}")
                self._publish_error(f"Web3 setup failed (non-fatal): {e}", level="warn", context="init — on-chain balance checks disabled")
            self._w3 = None
            self._wallet_address = None
            self._usdc_contract = None

        # Override persisted/default balance with real Polymarket balance
        self._fetch_and_set_balance()

        # Cache proxy address for reconciliation
        self._proxy_address = self._derive_proxy_address()

        # Background thread pool for non-blocking operations
        self._bg_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="live-bg")
        # Persistent thread pool for order signing (avoid per-call pool churn)
        self._sign_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="sign")
        # Lock for balance reconciliation (prevent concurrent reconciles)
        self._reconcile_lock = threading.Lock()

        # Pre-signed order cache: (token_id, price, size, side) -> SignedOrder
        self._presigned_orders: dict[tuple, object] = {}
        self._presign_lock = threading.Lock()

        # Log mode
        if config.LIVE_DRY_RUN:
            logger.warning("LIVE ENGINE started in DRY RUN mode — no real orders will be submitted")
        else:
            logger.warning("LIVE ENGINE started — REAL ORDERS will be submitted!")

        logger.info(f"Max order value: ${config.LIVE_MAX_ORDER_VALUE:.2f}")
        logger.info(f"Price buffer: {config.LIVE_PRICE_BUFFER}")
        logger.info(f"Balance: ${self.balance:.2f}")

    # =================================================================
    # BALANCE FETCHING
    # =================================================================

    def _fetch_and_set_balance(self):
        """
        Fetch real Polymarket balance and push to state_manager.
        Tries both EOA (sig_type=0) and POLY_PROXY (sig_type=1) wallets,
        since deposits via the Polymarket web UI go to the proxy wallet.
        """
        from py_clob_client.clob_types import BalanceAllowanceParams, AssetType

        SIG_EOA = 0
        SIG_POLY_PROXY = 1

        eoa_balance = None
        proxy_balance = None
        onchain_balance = None

        if self._creds_available:
            # Try EOA (signature_type=0)
            try:
                resp = self.client.get_balance_allowance(
                    BalanceAllowanceParams(asset_type=AssetType.COLLATERAL, signature_type=SIG_EOA),
                )
                logger.info(f"Balance API (EOA) raw: {resp}")
                eoa_balance = float(resp.get("balance", 0)) / 1e6
                logger.info(f"EOA balance: ${eoa_balance:.6f}")
            except Exception as e:
                logger.warning(f"EOA balance fetch failed: {e}")

            # Try POLY_PROXY (signature_type=1) — this is where Polymarket web deposits go
            try:
                resp = self.client.get_balance_allowance(
                    BalanceAllowanceParams(asset_type=AssetType.COLLATERAL, signature_type=SIG_POLY_PROXY),
                )
                logger.info(f"Balance API (PROXY) raw: {resp}")
                proxy_balance = float(resp.get("balance", 0)) / 1e6
                logger.info(f"Proxy wallet balance: ${proxy_balance:.6f}")
            except Exception as e:
                logger.warning(f"Proxy balance fetch failed: {e}")

        # Also check on-chain USDC balance
        if self._usdc_contract and self._wallet_address:
            try:
                raw = self._usdc_contract.functions.balanceOf(self._wallet_address).call()
                onchain_balance = raw / 1e6
                logger.info(f"On-chain USDC balance: ${onchain_balance:.6f}")
            except Exception as e:
                logger.warning(f"On-chain balance check failed: {e}")

        # Pick the best balance and configure signature type accordingly
        live_balance = None

        if proxy_balance is not None and proxy_balance > 0:
            live_balance = proxy_balance
            # Reinitialize CLOB client with POLY_PROXY signature type and correct funder
            proxy_address = self._derive_proxy_address()
            if proxy_address:
                try:
                    old_creds = self.client.creds if self.client else None
                    self.client = ClobClient(
                        config.CLOB_HOST,
                        key=config.PRIVATE_KEY,
                        chain_id=config.CHAIN_ID,
                        signature_type=SIG_POLY_PROXY,
                        funder=proxy_address,
                    )
                    if old_creds:
                        self.client.set_api_creds(old_creds)
                    else:
                        self.client.set_api_creds(self.client.create_or_derive_api_creds())
                    logger.info(f"Reinitialized CLOB client with POLY_PROXY — "
                                f"funder={proxy_address}, balance=${live_balance:.2f}")
                except Exception as e:
                    logger.error(f"Failed to reinitialize CLOB client for proxy: {e}")
                    self._publish_error(f"POLY_PROXY reinit failed: {e}", context="init")
            else:
                logger.warning(f"Could not derive proxy address — orders may fail with 'invalid signature'")

        elif eoa_balance is not None and eoa_balance > 0:
            live_balance = eoa_balance
            logger.info(f"Using EOA balance: ${live_balance:.2f}")

        elif onchain_balance is not None and onchain_balance > 0:
            live_balance = onchain_balance
            logger.info(f"Using on-chain USDC balance (not yet deposited to exchange): ${live_balance:.2f}")
            self._publish_error(
                f"Wallet has ${onchain_balance:.2f} USDC but exchange balance is $0. "
                f"Deposit USDC to Polymarket exchange to trade.",
                level="warn", context="init — funds in wallet, not exchange",
            )

        if live_balance is not None:
            logger.info(f"Setting balance: ${live_balance:.2f} (was ${self.balance:.2f})")
            self.balance = live_balance
            # Only set starting_balance from live balance on first run (no persisted state).
            # If state was loaded from disk, keep the persisted starting_balance so PnL
            # tracks correctly across restarts.
            if not self._state_loaded:
                self.starting_balance = live_balance
                if self.state_manager:
                    self.state_manager.set_starting_balance(live_balance)
            if self.state_manager:
                with self.state_manager._lock:
                    self.state_manager._state.balance = live_balance
                    self.state_manager._state.total_pnl = live_balance - self.starting_balance
        else:
            logger.warning(
                f"All balances are $0 (EOA={eoa_balance}, proxy={proxy_balance}, "
                f"on-chain={onchain_balance}) — keeping ${self.balance:.2f}"
            )
            self._publish_error(
                f"No funds detected. EOA: ${eoa_balance or 0:.2f}, "
                f"Proxy: ${proxy_balance or 0:.2f}, "
                f"On-chain: ${onchain_balance or 0:.2f}",
                level="warn", context="init — deposit USDC to Polymarket",
            )

        # Persist updated balance to disk
        self._save_state()

        # Startup balance check
        if not config.LIVE_DRY_RUN and self.balance < 1.0:
            self._publish_error(
                f"Polymarket balance low: ${self.balance:.2f}",
                level="warn", context="init — deposit USDC to trade",
            )

    # =================================================================
    # STARTUP CHECKS
    # =================================================================

    def _check_allowances(self):
        """Check USDC and CTF token allowances on startup (read-only)."""
        if not self._w3 or not self._wallet_address:
            return

        wallet = self._wallet_address
        issues = []

        # Check ERC20 USDC allowance for exchange contracts
        usdc_contract = self._w3.eth.contract(
            address=Web3.to_checksum_address(USDC), abi=ERC20_ABI,
        )
        for spender, label in [
            (CTF_EXCHANGE, "CTF Exchange"),
            (NEG_RISK_CTF_EXCHANGE, "Neg Risk CTF Exchange"),
        ]:
            try:
                allowance = usdc_contract.functions.allowance(
                    wallet, Web3.to_checksum_address(spender)
                ).call()
                if allowance < 10**9:  # Less than $1000 USDC (6 decimals)
                    issues.append(f"USDC allowance for {label} too low ({allowance})")
                else:
                    logger.info(f"USDC allowance OK for {label}")
            except Exception as e:
                logger.warning(f"Failed to check USDC allowance for {label}: {e}")

        # Check ERC1155 CTF Token approval
        ctf_contract = self._w3.eth.contract(
            address=Web3.to_checksum_address(CTF_TOKEN), abi=ERC1155_ABI,
        )
        for operator, label in [
            (CTF_EXCHANGE, "CTF Exchange"),
            (NEG_RISK_CTF_EXCHANGE, "Neg Risk CTF Exchange"),
        ]:
            try:
                approved = ctf_contract.functions.isApprovedForAll(
                    wallet, Web3.to_checksum_address(operator)
                ).call()
                if not approved:
                    issues.append(f"CTF Token not approved for {label}")
                else:
                    logger.info(f"CTF Token approval OK for {label}")
            except Exception as e:
                logger.warning(f"Failed to check CTF approval for {label}: {e}")

        if issues:
            msg = (
                "Contract allowances not set! Run: python -m src.approve\n"
                "Issues:\n" + "\n".join(f"  - {i}" for i in issues)
            )
            if config.LIVE_DRY_RUN:
                logger.warning(f"[DRY RUN] {msg}")
            else:
                self._publish_error(msg, level="error", context="allowance check")
                raise RuntimeError(msg)

    # =================================================================
    # PROXY ADDRESS DERIVATION
    # =================================================================

    def _derive_proxy_address(self) -> Optional[str]:
        """
        Derive the Polymarket proxy wallet address from the EOA using CREATE2.
        proxy = CREATE2(factory, keccak256(abi.encodePacked(eoa)), init_code_hash)
        """
        if not self._wallet_address:
            return None
        try:
            eoa_bytes = bytes.fromhex(self._wallet_address[2:].lower())
            # salt = keccak256(abi.encodePacked(address)) — encodePacked uses raw 20 bytes
            salt = Web3.keccak(eoa_bytes)
            # CREATE2: keccak256(0xff ++ factory ++ salt ++ init_code_hash)[12:]
            factory_bytes = bytes.fromhex(PROXY_FACTORY[2:])
            proxy_raw = Web3.keccak(
                b'\xff' + factory_bytes + salt + PROXY_INIT_CODE_HASH
            )
            proxy_address = Web3.to_checksum_address(proxy_raw[12:].hex())
            logger.info(f"Derived proxy address: {proxy_address} (from EOA {self._wallet_address})")
            return proxy_address
        except Exception as e:
            logger.error(f"Failed to derive proxy address: {e}")
            return None

    # =================================================================
    # CACHE WARMING
    # =================================================================

    def warm_order_cache(self, token_ids: list[str]):
        """
        Pre-fetch tick_size, neg_risk, fee_rate_bps for token IDs so
        create_order() won't need HTTP calls on the hot path.
        """
        if not self.client or not self._creds_available:
            return
        for tid in token_ids:
            try:
                self.client.get_tick_size(tid)
                self.client.get_neg_risk(tid)
                self.client.get_fee_rate_bps(tid)
            except Exception as e:
                logger.warning(f"Cache warm failed for {tid[-8:]}: {e}")
        logger.info(f"Order cache warmed for {len(token_ids)} tokens")

    # =================================================================
    # PRE-SIGNING
    # =================================================================

    def presign_orders(self, yes_token_id: str, no_token_id: str,
                       yes_price: float, no_price: float, size: int,
                       extra_offsets=(0.01,)):
        """
        Pre-sign buy orders at expected trade prices so arb execution
        can skip the signing step entirely. Called on every book update
        when an arb opportunity is near.

        Signs at base price AND base+offset for each offset in extra_offsets,
        giving multiple price levels per side for higher cache hit rates.
        """
        if not self.client or not self._creds_available or config.LIVE_DRY_RUN:
            return
        if size < 1:
            return

        yes_price = round(yes_price, 2)
        no_price = round(no_price, 2)
        size = int(size)

        # Build list of (token_id, price) pairs to sign
        sign_tasks = []
        for price in [yes_price] + [round(min(yes_price + off, 0.99), 2) for off in extra_offsets]:
            key = (yes_token_id, price, size, "BUY")
            with self._presign_lock:
                if key not in self._presigned_orders:
                    sign_tasks.append((yes_token_id, price, key))
        for price in [no_price] + [round(min(no_price + off, 0.99), 2) for off in extra_offsets]:
            key = (no_token_id, price, size, "BUY")
            with self._presign_lock:
                if key not in self._presigned_orders:
                    sign_tasks.append((no_token_id, price, key))

        if not sign_tasks:
            return  # All levels already cached

        def _sign(token_id, price):
            try:
                return self.client.create_order(
                    OrderArgs(token_id=token_id, price=price, size=size, side=BUY))
            except Exception as e:
                logger.debug(f"Pre-sign failed for {token_id[-8:]}@{price}: {e}")
                return None

        # Sign all levels in parallel using persistent pool
        futures = [(key, self._sign_pool.submit(_sign, tid, price))
                   for tid, price, key in sign_tasks]

        with self._presign_lock:
            # Clear stale entries for these token IDs (different price/size)
            stale = [k for k in self._presigned_orders
                     if k[0] in (yes_token_id, no_token_id) and k[2] != size]
            for k in stale:
                del self._presigned_orders[k]
            for key, fut in futures:
                try:
                    signed = fut.result(timeout=5)
                    if signed:
                        self._presigned_orders[key] = signed
                except Exception:
                    pass

        logger.debug(f"Pre-signed orders: YES@{yes_price} NO@{no_price} x{size} "
                     f"({len(sign_tasks)} levels signed, {len(self._presigned_orders)} cached)")

    # =================================================================
    # ON-CHAIN REDEMPTION
    # =================================================================

    def redeem_positions(self, condition_id: str, neg_risk: bool) -> Optional[str]:
        """
        Redeem resolved positions on-chain via the proxy wallet factory.

        Flow: EOA → factory.proxy([ProxyCall]) → proxyWallet → CTF.redeemPositions()

        Returns tx hash on success, None on failure.
        """
        if not self._w3 or not self._wallet_address:
            logger.warning("Cannot redeem: Web3 not connected")
            return None

        if config.LIVE_DRY_RUN:
            logger.info(f"[DRY RUN] Would redeem positions for condition {condition_id[:16]}...")
            return "dry_run"

        try:
            # Check if oracle has reported (payoutDenominator > 0)
            ctf_contract = self._w3.eth.contract(
                address=Web3.to_checksum_address(CTF_TOKEN),
                abi=CTF_REDEEM_ABI,
            )
            condition_bytes = bytes.fromhex(condition_id[2:] if condition_id.startswith("0x") else condition_id)
            payout_denom = ctf_contract.functions.payoutDenominator(condition_bytes).call()
            if payout_denom == 0:
                logger.info(f"Oracle not yet reported for {condition_id[:16]}... — will retry")
                return None

            # Build the redeemPositions calldata
            if neg_risk:
                adapter_contract = self._w3.eth.contract(
                    address=Web3.to_checksum_address(NEG_RISK_ADAPTER),
                    abi=NEG_RISK_REDEEM_ABI,
                )
                redeem_data = adapter_contract.encode_abi(
                    'redeemPositions', [condition_bytes, [1, 2]]
                )
                target = Web3.to_checksum_address(NEG_RISK_ADAPTER)
            else:
                redeem_data = ctf_contract.encode_abi(
                    'redeemPositions', [
                        Web3.to_checksum_address(USDC),
                        b'\x00' * 32,  # parentCollectionId = bytes32(0)
                        condition_bytes,
                        [1, 2],  # indexSets for binary YES/NO
                    ]
                )
                target = Web3.to_checksum_address(CTF_TOKEN)

            # Wrap in ProxyCall and send through factory
            factory_contract = self._w3.eth.contract(
                address=Web3.to_checksum_address(PROXY_FACTORY),
                abi=FACTORY_PROXY_ABI,
            )
            proxy_call = (PROXY_CALL_TYPE_CALL, target, 0, bytes.fromhex(redeem_data[2:]))

            account = self._w3.eth.account.from_key(config.PRIVATE_KEY)
            nonce = self._w3.eth.get_transaction_count(account.address)
            gas_price = self._w3.eth.gas_price

            tx = factory_contract.functions.proxy(
                [proxy_call]
            ).build_transaction({
                "from": account.address,
                "nonce": nonce,
                "gas": 300_000,
                "gasPrice": gas_price,
                "chainId": config.CHAIN_ID,
            })

            signed = self._w3.eth.account.sign_transaction(tx, config.PRIVATE_KEY)
            tx_hash = self._w3.eth.send_raw_transaction(signed.raw_transaction)
            logger.info(f"Redeem tx sent: {tx_hash.hex()} (condition: {condition_id[:16]}...)")

            # Wait for receipt
            receipt = self._w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
            if receipt["status"] == 1:
                gas_used = receipt["gasUsed"]
                gas_cost_matic = self._w3.from_wei(gas_used * gas_price, "ether")
                logger.info(f"Redeem SUCCESS: tx={tx_hash.hex()} gas={gas_used} "
                            f"cost={gas_cost_matic:.6f} MATIC")
                # Refresh balance to pick up the redeemed USDC
                self._fetch_and_set_balance()
                return tx_hash.hex()
            else:
                logger.error(f"Redeem REVERTED: tx={tx_hash.hex()}")
                self._publish_error(
                    f"Redeem tx reverted: {tx_hash.hex()}",
                    context=f"condition={condition_id[:16]}...",
                )
                return None

        except Exception as e:
            logger.error(f"Redeem failed: {e}", exc_info=True)
            self._publish_error(f"Redeem failed: {e}", context=f"condition={condition_id[:16]}...")
            return None

    def is_condition_resolved(self, condition_id: str) -> bool:
        """Check if the oracle has reported the outcome for a condition."""
        if not self._w3:
            return False
        try:
            ctf_contract = self._w3.eth.contract(
                address=Web3.to_checksum_address(CTF_TOKEN),
                abi=CTF_REDEEM_ABI,
            )
            condition_bytes = bytes.fromhex(condition_id[2:] if condition_id.startswith("0x") else condition_id)
            payout_denom = ctf_contract.functions.payoutDenominator(condition_bytes).call()
            return payout_denom > 0
        except Exception as e:
            logger.warning(f"Failed to check condition resolution: {e}")
            return False

    def get_oracle_outcome(self, condition_id: str) -> Optional[str]:
        """Read the oracle's payout numerators to determine which outcome won.
        Returns 'up' if index 0 won, 'down' if index 1 won, None if unresolved."""
        if not self._w3:
            return None
        try:
            ctf_contract = self._w3.eth.contract(
                address=Web3.to_checksum_address(CTF_TOKEN),
                abi=CTF_REDEEM_ABI,
            )
            cond = bytes.fromhex(condition_id[2:] if condition_id.startswith("0x") else condition_id)
            denom = ctf_contract.functions.payoutDenominator(cond).call()
            if denom == 0:
                return None  # Not yet resolved
            num0 = ctf_contract.functions.payoutNumerators(cond, 0).call()
            num1 = ctf_contract.functions.payoutNumerators(cond, 1).call()
            if num0 > num1:
                return "up"
            elif num1 > num0:
                return "down"
            return None  # Tie or unknown
        except Exception as e:
            logger.warning(f"Failed to read oracle outcome: {e}")
            return None

    # =================================================================
    # ERROR PUBLISHING
    # =================================================================

    def _publish_error(self, msg: str, level: str = "error", context: str = ""):
        """Push an error to the state_manager for the web UI error log."""
        if not self.state_manager:
            return
        self.state_manager.add_error({
            "message": msg,
            "level": level,
            "context": context,
        })

    # =================================================================
    # CONNECTION KEEPALIVE
    # =================================================================

    def _connection_keepalive(self):
        """Ping CLOB every 15s to keep HTTP/2 connection alive."""
        from py_clob_client.http_helpers import helpers
        while True:
            time.sleep(15)
            try:
                helpers._http_client.get(f"{config.CLOB_HOST}/time")
            except Exception:
                pass  # Non-fatal, next real request will reconnect

    # =================================================================
    # ORDER EXECUTION
    # =================================================================

    def sim_buy(self, market_slug: str, asset: str, side: str,
                books: MarketBooks, size: int) -> Optional[SimulatedFill]:
        """
        Buy shares via CLOB FOK order.
        In DRY_RUN mode, simulates locally using orderbook depth.
        """
        book = books.yes_book if side == "yes" else books.no_book
        best_ask = book.best_ask
        if best_ask is None:
            return None

        token_id = book.token_id
        price = round(min(best_ask + config.LIVE_PRICE_BUFFER, 0.99), 2)
        cost_estimate = price * size

        # Safety: max order value
        if cost_estimate > config.LIVE_MAX_ORDER_VALUE:
            size = int(config.LIVE_MAX_ORDER_VALUE / price)
            if size < 1:
                return None

        # Balance check
        fee_estimate = compute_taker_fee(price, size, "buy")
        if price * size + fee_estimate > self.balance:
            rate = config.TAKER_FEE_RATE
            complement = min(price, 1 - price)
            size = int(self.balance / (price + rate * complement))
            if size < 1:
                return None

        if config.LIVE_DRY_RUN:
            logger.info(f"[DRY RUN] Would BUY {size} {side} @ ${price:.4f} "
                        f"(token: ...{token_id[-8:]}) for {market_slug}")
            # Simulate using orderbook depth
            return self._simulate_buy(market_slug, asset, side, books, size)

        # Real order submission
        return self._submit_buy(market_slug, asset, side, token_id, price, size)

    def sim_sell(self, market_slug: str, asset: str, side: str,
                 books: MarketBooks, size: int) -> Optional[SimulatedFill]:
        """
        Sell shares via CLOB FOK order.
        In DRY_RUN mode, simulates locally using orderbook depth.
        """
        if market_slug not in self.positions:
            return None

        pos = self.positions[market_slug]
        held = pos.yes_shares if side == "yes" else pos.no_shares
        if held < 1:
            return None

        size = min(size, int(held))
        book = books.yes_book if side == "yes" else books.no_book
        best_bid = book.best_bid
        if best_bid is None or best_bid <= 0:
            return None

        token_id = book.token_id
        price = round(max(best_bid - config.LIVE_PRICE_BUFFER, 0.01), 2)

        if config.LIVE_DRY_RUN:
            logger.info(f"[DRY RUN] Would SELL {size} {side} @ ${price:.4f} "
                        f"(token: ...{token_id[-8:]}) for {market_slug}")
            return self._simulate_sell(market_slug, asset, side, books, size)

        # Real order submission
        return self._submit_sell(market_slug, asset, side, token_id, price, size)

    # =================================================================
    # BATCH ORDER SUBMISSION (pure arb: both legs in 1 HTTP call)
    # =================================================================

    def sim_buy_pair(self, market_slug: str, asset: str,
                     books: MarketBooks, size: int):
        """
        Buy YES + NO simultaneously via a single batch POST /orders.
        Returns (yes_fill, no_fill) tuple. Falls back to sequential on error.
        In DRY_RUN mode, simulates both legs locally.
        """
        from py_clob_client.clob_types import PostOrdersArgs

        yes_book = books.yes_book
        no_book = books.no_book
        yes_ask = yes_book.best_ask
        no_ask = no_book.best_ask
        if yes_ask is None or no_ask is None:
            return None, None

        yes_token = yes_book.token_id
        no_token = no_book.token_id
        # Add price buffer so FOK orders survive micro book movements
        yes_price = round(min(yes_ask + config.LIVE_PRICE_BUFFER, 0.99), 2)
        no_price = round(min(no_ask + config.LIVE_PRICE_BUFFER, 0.99), 2)

        # Enforce Polymarket $1 minimum order value for BOTH legs
        # Use the larger min_size so both legs are identical
        import math
        yes_min = math.ceil(1.0 / yes_price) if yes_price > 0 else 1
        no_min = math.ceil(1.0 / no_price) if no_price > 0 else 1
        pair_min_size = max(yes_min, no_min)
        if size < pair_min_size:
            size = pair_min_size

        # Safety: clamp size to max order value per leg
        for price in (yes_price, no_price):
            if price * size > config.LIVE_MAX_ORDER_VALUE:
                size = int(config.LIVE_MAX_ORDER_VALUE / price)
        if size < pair_min_size:
            return None, None  # Can't meet min order value within max order limit

        # Balance check (both legs + fees)
        yes_fee_est = compute_taker_fee(yes_price, size, "buy")
        no_fee_est = compute_taker_fee(no_price, size, "buy")
        total_cost = yes_price * size + yes_fee_est + no_price * size + no_fee_est
        if total_cost > self.balance:
            rate = config.TAKER_FEE_RATE
            yes_comp = min(yes_price, 1 - yes_price)
            no_comp = min(no_price, 1 - no_price)
            size = int(self.balance / (
                yes_price + rate * yes_comp +
                no_price + rate * no_comp
            ))
            if size < pair_min_size:
                return None, None

        # DRY RUN: simulate both legs locally
        if config.LIVE_DRY_RUN:
            logger.info(f"[DRY RUN] Would BATCH BUY {size} YES@${yes_price:.4f} + "
                        f"NO@${no_price:.4f} for {market_slug}")
            yes_fill = self._simulate_buy(market_slug, asset, "yes", books, size)
            no_fill = self._simulate_buy(market_slug, asset, "no", books, size)
            return yes_fill, no_fill

        # REAL: batch submit both orders in 1 HTTP call
        try:
            t0 = time.monotonic()
            size = int(size)

            yes_order_args = OrderArgs(
                token_id=yes_token, price=yes_price, size=size, side=BUY,
            )
            no_order_args = OrderArgs(
                token_id=no_token, price=no_price, size=size, side=BUY,
            )

            # Try pre-signed cache first, otherwise sign in parallel
            yes_key = (yes_token, yes_price, size, "BUY")
            no_key = (no_token, no_price, size, "BUY")
            with self._presign_lock:
                yes_cached = self._presigned_orders.pop(yes_key, None)
                no_cached = self._presigned_orders.pop(no_key, None)

            if yes_cached and no_cached:
                yes_signed, no_signed = yes_cached, no_cached
                logger.info("Batch: used pre-signed orders for both legs")
            else:
                # Sign both legs in parallel using persistent pool
                yes_fut = self._sign_pool.submit(self.client.create_order, yes_order_args)
                no_fut = self._sign_pool.submit(self.client.create_order, no_order_args)
                yes_signed = yes_cached or yes_fut.result(timeout=5)
                no_signed = no_cached or no_fut.result(timeout=5)

            t_sign = time.monotonic()

            resp = self.client.post_orders([
                PostOrdersArgs(order=yes_signed, orderType=OrderType.FOK),
                PostOrdersArgs(order=no_signed, orderType=OrderType.FOK),
            ])
            t_post = time.monotonic()

            sign_ms = (t_sign - t0) * 1000
            post_ms = (t_post - t_sign) * 1000
            total_ms = (t_post - t0) * 1000
            logger.info(f"Batch order: sign={sign_ms:.0f}ms POST={post_ms:.0f}ms "
                        f"total={total_ms:.0f}ms | resp: {resp}")

            # Parse response — expect list of 2 order results
            if not isinstance(resp, list) or len(resp) < 2:
                logger.error(f"Batch order unexpected response format: {resp}")
                self._publish_error(
                    f"Batch order response not a list of 2: {type(resp).__name__}",
                    level="error", context=f"{market_slug}: {str(resp)[:200]}",
                )
                # Fallback: try sequential
                return self._fallback_sequential(market_slug, asset, books, size,
                                                 yes_token, no_token, yes_price, no_price)

            yes_resp, no_resp = resp[0], resp[1]

            # Process YES leg
            yes_fill = self._parse_batch_leg(
                yes_resp, market_slug, asset, "yes", yes_price, size,
                sign_ms=sign_ms, post_ms=post_ms, total_ms=total_ms)
            # Process NO leg
            no_fill = self._parse_batch_leg(
                no_resp, market_slug, asset, "no", no_price, size,
                sign_ms=sign_ms, post_ms=post_ms, total_ms=total_ms)

            # Verify size match — critical for arb correctness
            if yes_fill and no_fill and abs(yes_fill.size - no_fill.size) >= 1:
                logger.warning(f"SIZE MISMATCH: YES={yes_fill.size} NO={no_fill.size} "
                               f"on {market_slug} — arb position is unbalanced!")
                self._publish_error(
                    f"Size mismatch: YES={yes_fill.size:.0f} NO={no_fill.size:.0f}",
                    level="warn", context=f"{market_slug}: position unbalanced",
                )

            # Reconcile balance with exchange after batch fill
            if yes_fill or no_fill:
                self._reconcile_balance()

            return yes_fill, no_fill

        except Exception as e:
            logger.error(f"Batch order failed: {e}", exc_info=True)
            self._publish_error(f"Batch order failed: {e}", context=market_slug)
            # Fallback to sequential
            return self._fallback_sequential(market_slug, asset, books, size,
                                             yes_token, no_token, yes_price, no_price)

    def _parse_batch_leg(self, resp, market_slug: str, asset: str,
                         side: str, price: float, size: int,
                         sign_ms: float = 0.0, post_ms: float = 0.0,
                         total_ms: float = 0.0) -> Optional[SimulatedFill]:
        """Parse a single leg's response from a batch order."""
        if not self._is_order_matched(resp):
            logger.warning(f"Batch {side.upper()} leg not filled: {resp}")
            self._publish_error(
                f"Batch {side.upper()} not filled", level="warn",
                context=f"{market_slug}: {resp}",
            )
            return None

        # Extract actual fill data from exchange response
        taking = resp.get("takingAmount")
        making = resp.get("makingAmount")
        token_id = resp.get("asset_id", "")
        if taking is not None and making is not None:
            # BUY: takingAmount=shares received, makingAmount=USDC spent (includes fee)
            fill_size = float(taking)
            fill_cost = float(making)
            # Heuristic: if values are >> expected, they're in raw 1e6 decimals
            if fill_size > size * 100:
                fill_size /= 1e6
                logger.info(f"Batch {side}: applied 1e6 conversion to takingAmount")
            if fill_cost > size * 100:
                fill_cost /= 1e6
                logger.info(f"Batch {side}: applied 1e6 conversion to makingAmount")
            fee = compute_taker_fee(price, fill_size, "buy")
            cost = fill_cost - fee  # making includes fee, subtract to get pure cost
            fill_price = cost / fill_size if fill_size > 0 else price
        else:
            fill_price = float(resp.get("avg_price", price))
            fill_size = float(resp.get("size_matched", size))
            cost = fill_price * fill_size
            fee = compute_taker_fee(fill_price, fill_size, "buy")

        logger.info(f"Batch {side.upper()} FILLED: {fill_size:.4f} @ ${fill_price:.6f} "
                    f"cost=${cost:.6f} fee=${fee:.4f} "
                    f"[sign={sign_ms:.0f}ms post={post_ms:.0f}ms total={total_ms:.0f}ms]")

        fill = self._record_buy(market_slug, asset, side, fill_price, fill_size, cost, fee,
                                sign_ms=sign_ms, post_ms=post_ms, total_ms=total_ms)

        return fill

    def _fallback_sequential(self, market_slug, asset, books, size,
                             yes_token, no_token, yes_price, no_price):
        """Fallback: submit legs sequentially if batch fails."""
        logger.warning(f"Falling back to sequential order submission for {market_slug}")
        yes_fill = self._submit_buy(market_slug, asset, "yes", yes_token, yes_price, size)
        if yes_fill:
            # Use the actual filled size for the second leg to ensure matching
            no_fill = self._submit_buy(market_slug, asset, "no", no_token, no_price, int(yes_fill.size))
        else:
            no_fill = self._submit_buy(market_slug, asset, "no", no_token, no_price, size)
        return yes_fill, no_fill

    # =================================================================
    # REAL ORDER SUBMISSION
    # =================================================================

    def _submit_buy(self, market_slug: str, asset: str, side: str,
                    token_id: str, price: float, size: int) -> Optional[SimulatedFill]:
        """Submit a real FOK buy order to the CLOB."""
        try:
            price = round(price, 2)
            size = int(size)
            if size < 1:
                return None
            # Polymarket minimum order value is $1
            import math
            min_size = math.ceil(1.0 / price) if price > 0 else 1
            if size < min_size:
                size = min_size
                # Re-check balance after bump
                if price * size > self.balance:
                    logger.info(f"BUY skipped: bumped size {size} @ ${price:.2f} = "
                                f"${size*price:.2f} exceeds balance ${self.balance:.2f}")
                    return None
            order_args = OrderArgs(
                token_id=token_id,
                price=price,
                size=size,
                side=BUY,
            )
            t0 = time.monotonic()
            signed = self.client.create_order(order_args)
            t_sign = time.monotonic()
            resp = self.client.post_order(signed, OrderType.FOK)
            t_post = time.monotonic()

            sign_ms = (t_sign - t0) * 1000
            post_ms = (t_post - t_sign) * 1000
            logger.info(f"BUY order: sign={sign_ms:.0f}ms POST={post_ms:.0f}ms | resp: {resp}")

            if not self._is_order_matched(resp):
                logger.warning(f"BUY order not filled: {resp}")
                self._publish_error(f"BUY {side} not filled", level="warn", context=f"{market_slug}: {resp}")
                return None

            # Extract actual fill data from exchange response
            taking = resp.get("takingAmount")
            making = resp.get("makingAmount")
            if taking is not None and making is not None:
                # BUY: takingAmount=shares received, makingAmount=USDC spent (includes fee)
                fill_size = float(taking)
                fill_cost = float(making)
                # Heuristic: if values are >> expected, they're in raw 1e6 decimals
                if fill_size > size * 100:
                    fill_size /= 1e6
                    logger.info(f"BUY {side}: applied 1e6 conversion to takingAmount")
                if fill_cost > size * 100:
                    fill_cost /= 1e6
                    logger.info(f"BUY {side}: applied 1e6 conversion to makingAmount")
                fee = compute_taker_fee(price, fill_size, "buy")
                cost = fill_cost - fee  # making includes fee, subtract to get pure cost
                fill_price = cost / fill_size if fill_size > 0 else price
            else:
                fill_price = float(resp.get("avg_price", price))
                fill_size = float(resp.get("size_matched", size))
                cost = fill_price * fill_size
                fee = compute_taker_fee(fill_price, fill_size, "buy")

            total_ms = (t_post - t0) * 1000
            logger.info(f"BUY FILLED: {fill_size:.4f} {side} @ ${fill_price:.6f} "
                        f"cost=${cost:.6f} fee=${fee:.4f} "
                        f"[sign={sign_ms:.0f}ms post={post_ms:.0f}ms total={total_ms:.0f}ms]")

            fill = self._record_buy(market_slug, asset, side, fill_price, fill_size, cost, fee,
                                    sign_ms=sign_ms, post_ms=post_ms, total_ms=total_ms)
            self._reconcile_balance()

            return fill

        except Exception as e:
            logger.error(f"BUY order failed: {e}", exc_info=True)
            self._publish_error(f"BUY {side} failed: {e}", context=market_slug)
            return None

    def _submit_sell(self, market_slug: str, asset: str, side: str,
                     token_id: str, price: float, size: int) -> Optional[SimulatedFill]:
        """Submit a real FOK sell order to the CLOB."""
        try:
            price = round(price, 2)
            size = int(size)
            if size < 1:
                return None
            # Polymarket minimum order value is $1 — skip if we can't meet it
            import math
            min_size = math.ceil(1.0 / price) if price > 0 else 1
            if size < min_size:
                logger.info(f"SELL skipped: {size} shares @ ${price:.2f} = ${size*price:.2f} < $1 min")
                return None
            order_args = OrderArgs(
                token_id=token_id,
                price=price,
                size=size,
                side=SELL,
            )
            t0 = time.monotonic()
            signed = self.client.create_order(order_args)
            t_sign = time.monotonic()
            resp = self.client.post_order(signed, OrderType.FOK)
            t_post = time.monotonic()

            sign_ms = (t_sign - t0) * 1000
            post_ms = (t_post - t_sign) * 1000
            logger.info(f"SELL order: sign={sign_ms:.0f}ms POST={post_ms:.0f}ms | resp: {resp}")

            if not self._is_order_matched(resp):
                logger.warning(f"SELL order not filled: {resp}")
                self._publish_error(f"SELL {side} not filled", level="warn", context=f"{market_slug}: {resp}")
                return None

            # Extract actual fill data from exchange response
            taking = resp.get("takingAmount")
            making = resp.get("makingAmount")
            if taking is not None and making is not None:
                # SELL: makingAmount=shares sold, takingAmount=USDC received (after fee)
                fill_size = float(making)
                fill_proceeds = float(taking)
                # Heuristic: if values are >> expected, they're in raw 1e6 decimals
                if fill_size > size * 100:
                    fill_size /= 1e6
                    logger.info(f"SELL {side}: applied 1e6 conversion to makingAmount")
                if fill_proceeds > size * 100:
                    fill_proceeds /= 1e6
                    logger.info(f"SELL {side}: applied 1e6 conversion to takingAmount")
                fee = compute_taker_fee(price, fill_size, "sell")
                proceeds = fill_proceeds + fee  # taking is net of fee, add back to get gross
                fill_price = proceeds / fill_size if fill_size > 0 else price
            else:
                fill_price = float(resp.get("avg_price", price))
                fill_size = float(resp.get("size_matched", size))
                proceeds = fill_price * fill_size
                fee = compute_taker_fee(fill_price, fill_size, "sell")

            total_ms = (t_post - t0) * 1000
            logger.info(f"SELL FILLED: {fill_size:.4f} {side} @ ${fill_price:.6f} "
                        f"proceeds=${proceeds:.6f} fee=${fee:.4f} "
                        f"[sign={sign_ms:.0f}ms post={post_ms:.0f}ms total={total_ms:.0f}ms]")

            fill = self._record_sell(market_slug, asset, side, fill_price, fill_size, proceeds, fee,
                                     sign_ms=sign_ms, post_ms=post_ms, total_ms=total_ms)
            self._reconcile_balance()

            return fill

        except Exception as e:
            logger.error(f"SELL order failed: {e}", exc_info=True)
            self._publish_error(f"SELL {side} failed: {e}", context=market_slug)
            return None

    def _is_order_matched(self, resp) -> bool:
        """Check if order response indicates a fill."""
        if not isinstance(resp, dict):
            logger.warning(f"Order response is not a dict: {type(resp)} — {resp}")
            self._publish_error(f"Unexpected order response type: {type(resp).__name__}", level="warn", context=str(resp)[:200])
            return False

        logger.debug(f"Full order response: {resp}")

        success = resp.get("success", False)
        status = resp.get("status", "").upper()

        if success and status in ("MATCHED", "FILLED"):
            return True

        # Some API versions only set status without explicit success field
        if status in ("MATCHED", "FILLED") and "success" not in resp:
            return True

        return False

    # =================================================================
    # DRY RUN SIMULATION (uses sandbox logic)
    # =================================================================

    def _simulate_buy(self, market_slug: str, asset: str, side: str,
                      books: MarketBooks, size: int) -> Optional[SimulatedFill]:
        """Simulate a buy using orderbook depth (for dry run mode)."""
        book = books.yes_book if side == "yes" else books.no_book
        avg_price, fillable = book.depth_at_ask(size)
        if fillable < 1:
            return None

        actual_size = min(size, int(fillable))
        cost = avg_price * actual_size
        fee = compute_taker_fee(avg_price, actual_size, "buy")
        total_cost = cost + fee

        if total_cost > self.balance:
            rate = config.TAKER_FEE_RATE
            complement = min(avg_price, 1 - avg_price)
            actual_size = int(self.balance / (avg_price + rate * complement))
            if actual_size < 1:
                return None
            cost = avg_price * actual_size
            fee = compute_taker_fee(avg_price, actual_size, "buy")

        return self._record_buy(market_slug, asset, side, avg_price, actual_size, cost, fee)

    def _simulate_sell(self, market_slug: str, asset: str, side: str,
                       books: MarketBooks, size: int) -> Optional[SimulatedFill]:
        """Simulate a sell using orderbook depth (for dry run mode)."""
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
    # BALANCE
    # =================================================================

    def _refresh_balance_if_needed(self):
        """Periodically check on-chain USDC balance as a sanity check."""
        now = time.time()
        if now - self._last_balance_refresh < config.LIVE_BALANCE_REFRESH:
            return
        self._last_balance_refresh = now

        if not self._usdc_contract or not self._wallet_address:
            return

        try:
            raw_balance = self._usdc_contract.functions.balanceOf(
                self._wallet_address
            ).call()
            on_chain_usdc = raw_balance / 1e6  # USDC.e has 6 decimals

            drift = abs(on_chain_usdc - self.balance)
            if drift > 1.0:
                logger.warning(
                    f"Balance drift detected: on-chain=${on_chain_usdc:.2f} "
                    f"vs local=${self.balance:.2f} (diff=${drift:.2f})"
                )
            else:
                logger.debug(
                    f"Balance check OK: on-chain=${on_chain_usdc:.2f}, "
                    f"local=${self.balance:.2f}"
                )
        except Exception as e:
            logger.warning(f"Balance refresh failed: {e}")
            self._publish_error(f"Balance refresh failed: {e}", level="warn", context="on-chain USDC check")

    # =================================================================
    # POST-TRADE RECONCILIATION
    # =================================================================

    def _reconcile_balance(self):
        """Schedule balance reconciliation in background (non-blocking)."""
        if config.LIVE_DRY_RUN or not self._creds_available:
            return
        self._bg_pool.submit(self._reconcile_balance_sync)

    def _reconcile_balance_sync(self):
        """Fetch real CLOB proxy balance and reconcile with local state (runs in bg thread)."""
        if not self._reconcile_lock.acquire(blocking=False):
            return  # Another reconcile already running
        try:
            from py_clob_client.clob_types import BalanceAllowanceParams, AssetType
            resp = self.client.get_balance_allowance(
                BalanceAllowanceParams(asset_type=AssetType.COLLATERAL, signature_type=1),
            )
            real_balance = float(resp.get("balance", 0)) / 1e6
            drift = real_balance - self.balance
            if abs(drift) > 0.001:
                logger.info(f"Balance reconciled: ${self.balance:.6f} -> "
                            f"${real_balance:.6f} (drift={drift:+.6f})")
            self.balance = real_balance
            if self.state_manager:
                with self.state_manager._lock:
                    self.state_manager._state.balance = real_balance
                    self.state_manager._state.total_pnl = real_balance - self.starting_balance
            # Append PnL data point after balance reconciliation
            self._append_pnl_point()
            self._save_state()
        except Exception as e:
            logger.warning(f"Balance reconciliation failed (non-fatal): {e}")
        finally:
            self._reconcile_lock.release()

    # Settlement cooldown: on-chain balances lag fills by 4-10s on Polygon.
    # During cooldown, only allow reconcile to INCREASE shares (never reduce/delete).
    RECONCILE_COOLDOWN = 15.0  # seconds after last fill

    def reconcile_position(self, market_slug: str,
                           yes_token_id: str, no_token_id: str):
        """Check on-chain token balances and reconcile position with actual state.

        During RECONCILE_COOLDOWN after the last fill, on-chain values can only
        INCREASE in-memory shares (never reduce or delete). This prevents stale
        on-chain reads from zeroing out positions before Polygon settlement lands.
        """
        if config.LIVE_DRY_RUN or not self._w3 or not self._proxy_address:
            return

        pos = self.positions.get(market_slug)
        if not pos:
            return

        # Determine if we're in the cooldown window
        in_cooldown = (pos.last_fill_time > 0
                       and (time.monotonic() - pos.last_fill_time) < self.RECONCILE_COOLDOWN)

        try:
            ctf = self._w3.eth.contract(
                address=Web3.to_checksum_address(CTF_TOKEN),
                abi=ERC1155_BALANCE_ABI,
            )
            proxy = Web3.to_checksum_address(self._proxy_address)
            changed = False

            if yes_token_id:
                raw_yes = ctf.functions.balanceOf(proxy, int(yes_token_id)).call()
                real_yes = raw_yes / 1e6
                if abs(real_yes - pos.yes_shares) > 0.01:
                    if in_cooldown and real_yes < pos.yes_shares:
                        logger.info(f"Reconcile SKIPPED {market_slug} YES: "
                                    f"on-chain {real_yes:.2f} < in-memory {pos.yes_shares:.2f} "
                                    f"(cooldown active)")
                    else:
                        logger.info(f"Position reconciled {market_slug} YES: "
                                    f"{pos.yes_shares:.2f} -> {real_yes:.2f}")
                        pos.yes_shares = real_yes
                        changed = True

            if no_token_id:
                raw_no = ctf.functions.balanceOf(proxy, int(no_token_id)).call()
                real_no = raw_no / 1e6
                if abs(real_no - pos.no_shares) > 0.01:
                    if in_cooldown and real_no < pos.no_shares:
                        logger.info(f"Reconcile SKIPPED {market_slug} NO: "
                                    f"on-chain {real_no:.2f} < in-memory {pos.no_shares:.2f} "
                                    f"(cooldown active)")
                    else:
                        logger.info(f"Position reconciled {market_slug} NO: "
                                    f"{pos.no_shares:.2f} -> {real_no:.2f}")
                        pos.no_shares = real_no
                        changed = True

            if changed:
                # Update state manager with corrected position
                if self.state_manager:
                    self.state_manager.update_position(market_slug, {
                        "asset": pos.asset,
                        "yes_shares": pos.yes_shares,
                        "no_shares": pos.no_shares,
                        "yes_avg_cost": pos.yes_avg_cost,
                        "no_avg_cost": pos.no_avg_cost,
                        "total_invested": pos.total_invested,
                    })
                # If position is now empty, only delete if NOT in cooldown
                if pos.yes_shares <= 0 and pos.no_shares <= 0:
                    if in_cooldown:
                        logger.info(f"Reconcile SKIPPED delete {market_slug}: "
                                    f"cooldown active, keeping position")
                    else:
                        del self.positions[market_slug]
                        if self.state_manager:
                            self.state_manager.remove_position(market_slug)
                self._save_state()
        except Exception as e:
            logger.warning(f"Position reconciliation failed for {market_slug} (non-fatal): {e}")

    # =================================================================
    # BLIND ORDER SUBMISSION (for retries — bypass WS book check)
    # =================================================================

    def buy_at_price(self, market_slug: str, asset: str, side: str,
                     token_id: str, price: float, size: int) -> Optional[SimulatedFill]:
        """
        Submit a FOK buy at a specific price without checking the WS book.
        Use for retries when WS book might be stale/empty but CLOB has liquidity.
        """
        if config.LIVE_DRY_RUN:
            return None  # Can't simulate without books

        # Safety checks
        price = round(price, 2)
        size = int(size)
        if size < 1 or price <= 0 or price > 0.99:
            return None

        cost_estimate = price * size
        if cost_estimate > config.LIVE_MAX_ORDER_VALUE:
            size = int(config.LIVE_MAX_ORDER_VALUE / price)
            if size < 1:
                return None

        fee_estimate = compute_taker_fee(price, size, "buy")
        if price * size + fee_estimate > self.balance:
            rate = config.TAKER_FEE_RATE
            complement = min(price, 1 - price)
            size = int(self.balance / (price + rate * complement))
            if size < 1:
                return None

        return self._submit_buy(market_slug, asset, side, token_id, price, size)

    def sell_at_price(self, market_slug: str, asset: str, side: str,
                      token_id: str, price: float, size: int) -> Optional[SimulatedFill]:
        """
        Submit a FOK sell at a specific price without checking the WS book.
        Use for sell-back retries when WS book might be stale/empty.
        """
        if config.LIVE_DRY_RUN:
            return None

        if market_slug not in self.positions:
            return None
        pos = self.positions[market_slug]
        held = pos.yes_shares if side == "yes" else pos.no_shares
        if held < 1:
            return None

        price = round(price, 2)
        size = min(int(size), int(held))
        if size < 1 or price <= 0:
            return None

        book_side = "yes" if side == "yes" else "no"
        token_id_resolved = token_id
        return self._submit_sell(market_slug, asset, side, token_id_resolved, price, size)

    # =================================================================
    # MAKER ORDER SUBMISSION (GTC post-only for maker-first arb)
    # =================================================================

    def submit_maker_order(self, token_id: str, price: float,
                           size: int) -> Optional[dict]:
        """
        Submit a GTC post-only buy order (maker fee = 0%).
        Returns {"order_id": str, "status": str, "size": int} on success, None on rejection.
        Does NOT touch self.balance — CLOB locks USDC on placement.
        """
        if config.LIVE_DRY_RUN:
            logger.info(f"[DRY RUN] Would place GTC post_only BUY {size} @ ${price:.4f} "
                        f"(token: ...{token_id[-8:]})")
            return None

        if not self.client or not self._creds_available:
            return None

        price = round(price, 2)
        size = int(size)
        if size < 1 or price <= 0 or price > 0.99:
            return None

        # Min $1 order value
        import math
        min_size = math.ceil(1.0 / price) if price > 0 else 1
        if size < min_size:
            size = min_size

        # Max order value
        if price * size > config.LIVE_MAX_ORDER_VALUE:
            size = int(config.LIVE_MAX_ORDER_VALUE / price)
            if size < min_size:
                return None

        try:
            order_args = OrderArgs(
                token_id=token_id,
                price=price,
                size=size,
                side=BUY,
            )
            t0 = time.monotonic()
            signed = self.client.create_order(order_args)
            t_sign = time.monotonic()
            resp = self.client.post_order(signed, OrderType.GTC)
            t_post = time.monotonic()

            sign_ms = (t_sign - t0) * 1000
            post_ms = (t_post - t_sign) * 1000
            logger.info(f"MAKER order: sign={sign_ms:.0f}ms POST={post_ms:.0f}ms | resp: {resp}")

            if not isinstance(resp, dict):
                logger.warning(f"Maker order unexpected response: {resp}")
                return None

            # Check for post-only rejection (crosses existing orders)
            error_msg = resp.get("errorMsg", "") or resp.get("error", "")
            if error_msg:
                lower_err = error_msg.lower()
                if "post-only" in lower_err or "crosses" in lower_err or "cross" in lower_err:
                    logger.info(f"Maker order rejected (would cross book): {error_msg}")
                    return None
                logger.warning(f"Maker order error: {error_msg}")
                return None

            order_id = resp.get("orderID") or resp.get("order_id") or resp.get("id")
            if not order_id:
                logger.warning(f"Maker order: no order ID in response: {resp}")
                return None

            status = resp.get("status", "live").lower()
            logger.info(f"MAKER placed: id={order_id} {size}@${price:.4f} status={status}")

            return {
                "order_id": order_id,
                "status": status,
                "size": size,
            }

        except Exception as e:
            logger.error(f"Maker order failed: {e}", exc_info=True)
            self._publish_error(f"Maker order failed: {e}", context=f"token={token_id[-8:]}")
            return None

    def get_order_status(self, order_id: str) -> Optional[dict]:
        """
        Get the current status of an order.
        Returns {"status": str, "size_matched": float, "original_size": float} or None.
        Status: "live", "matched", "cancelled"
        """
        if not self.client or not self._creds_available:
            return None

        try:
            resp = self.client.get_order(order_id)
            if not isinstance(resp, dict):
                logger.warning(f"Get order unexpected response: {resp}")
                return None

            status = (resp.get("status") or "").lower()
            size_matched = float(resp.get("size_matched", 0) or 0)
            original_size = float(resp.get("original_size", 0) or resp.get("size", 0) or 0)

            # Normalize status
            if status in ("matched", "filled"):
                status = "matched"
            elif status in ("cancelled", "canceled"):
                status = "cancelled"
            elif status in ("live", "open", "active"):
                status = "live"

            return {
                "status": status,
                "size_matched": size_matched,
                "original_size": original_size,
            }

        except Exception as e:
            logger.warning(f"Get order status failed for {order_id}: {e}")
            return None

    def cancel_order(self, order_id: str) -> bool:
        """Cancel an open order. Returns True on success."""
        if not self.client or not self._creds_available:
            return False

        try:
            resp = self.client.cancel(order_id)
            logger.info(f"Cancel order {order_id}: {resp}")
            return True
        except Exception as e:
            logger.error(f"Cancel order failed for {order_id}: {e}")
            return False

    def _mode_label(self) -> str:
        if config.LIVE_DRY_RUN:
            return "LIVE (DRY RUN)"
        return "LIVE"
