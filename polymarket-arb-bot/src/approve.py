"""
Token Approval Script
=====================
Run once before live trading to approve USDC and CTF tokens
for Polymarket's exchange contracts on Polygon.

Usage:
    python -m src.approve
"""

import os
import sys
import logging
from web3 import Web3

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

# Contract addresses (Polygon mainnet)
USDC = "0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174"  # USDC.e on Polygon
CTF_EXCHANGE = "0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E"
NEG_RISK_CTF_EXCHANGE = "0xC5d563A36AE78145C45a50134d48A1215220f80a"
NEG_RISK_ADAPTER = "0xd91E80cF2E7be2e162c6513ceD06f1dD0dA35296"
CTF_TOKEN = "0x4D97DCd97eC945f40cF65F87097ACe5EA0476045"  # Conditional Token Framework

MAX_UINT256 = 2**256 - 1

# Minimal ERC20 ABI for approve
ERC20_ABI = [
    {
        "inputs": [
            {"name": "spender", "type": "address"},
            {"name": "amount", "type": "uint256"},
        ],
        "name": "approve",
        "outputs": [{"name": "", "type": "bool"}],
        "stateMutability": "nonpayable",
        "type": "function",
    },
    {
        "inputs": [
            {"name": "owner", "type": "address"},
            {"name": "spender", "type": "address"},
        ],
        "name": "allowance",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
]

# ERC1155 setApprovalForAll ABI
ERC1155_ABI = [
    {
        "inputs": [
            {"name": "operator", "type": "address"},
            {"name": "approved", "type": "bool"},
        ],
        "name": "setApprovalForAll",
        "outputs": [],
        "stateMutability": "nonpayable",
        "type": "function",
    },
    {
        "inputs": [
            {"name": "account", "type": "address"},
            {"name": "operator", "type": "address"},
        ],
        "name": "isApprovedForAll",
        "outputs": [{"name": "", "type": "bool"}],
        "stateMutability": "view",
        "type": "function",
    },
]


def approve_erc20(w3: Web3, account, token_addr: str, spender: str, label: str):
    """Approve ERC20 token spending."""
    contract = w3.eth.contract(address=Web3.to_checksum_address(token_addr), abi=ERC20_ABI)
    current = contract.functions.allowance(account.address, Web3.to_checksum_address(spender)).call()

    if current > 10**18:  # Already approved (> 1 token worth)
        logger.info(f"  [SKIP] {label}: already approved (allowance={current})")
        return

    logger.info(f"  [APPROVE] {label}: sending approval tx...")
    tx = contract.functions.approve(
        Web3.to_checksum_address(spender), MAX_UINT256
    ).build_transaction({
        "from": account.address,
        "nonce": w3.eth.get_transaction_count(account.address),
        "gas": 100_000,
        "gasPrice": w3.eth.gas_price,
        "chainId": 137,
    })
    signed = w3.eth.account.sign_transaction(tx, account.key)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
    status = "OK" if receipt["status"] == 1 else "FAILED"
    logger.info(f"  [{status}] {label}: tx={tx_hash.hex()}")


def approve_erc1155(w3: Web3, account, token_addr: str, operator: str, label: str):
    """Approve ERC1155 operator."""
    contract = w3.eth.contract(address=Web3.to_checksum_address(token_addr), abi=ERC1155_ABI)
    approved = contract.functions.isApprovedForAll(
        account.address, Web3.to_checksum_address(operator)
    ).call()

    if approved:
        logger.info(f"  [SKIP] {label}: already approved")
        return

    logger.info(f"  [APPROVE] {label}: sending setApprovalForAll tx...")
    tx = contract.functions.setApprovalForAll(
        Web3.to_checksum_address(operator), True
    ).build_transaction({
        "from": account.address,
        "nonce": w3.eth.get_transaction_count(account.address),
        "gas": 100_000,
        "gasPrice": w3.eth.gas_price,
        "chainId": 137,
    })
    signed = w3.eth.account.sign_transaction(tx, account.key)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
    status = "OK" if receipt["status"] == 1 else "FAILED"
    logger.info(f"  [{status}] {label}: tx={tx_hash.hex()}")


def main():
    private_key = os.getenv("PRIVATE_KEY", "")
    rpc_url = os.getenv("POLYGON_RPC", "https://polygon-rpc.com")

    if not private_key:
        logger.error("PRIVATE_KEY env var required")
        sys.exit(1)

    w3 = Web3(Web3.HTTPProvider(rpc_url))
    if not w3.is_connected():
        logger.error(f"Cannot connect to Polygon RPC: {rpc_url}")
        sys.exit(1)

    account = w3.eth.account.from_key(private_key)
    balance = w3.eth.get_balance(account.address)
    matic = w3.from_wei(balance, "ether")

    logger.info(f"Wallet: {account.address}")
    logger.info(f"MATIC balance: {matic:.4f} (needed for gas)")

    if matic < 0.01:
        logger.warning("Low MATIC balance — may not have enough for gas fees")

    spenders = [
        (CTF_EXCHANGE, "CTF Exchange"),
        (NEG_RISK_CTF_EXCHANGE, "Neg Risk CTF Exchange"),
        (NEG_RISK_ADAPTER, "Neg Risk Adapter"),
    ]

    logger.info("\n=== USDC Approvals ===")
    for spender, label in spenders:
        approve_erc20(w3, account, USDC, spender, f"USDC -> {label}")

    logger.info("\n=== CTF Token Approvals ===")
    for operator, label in spenders:
        approve_erc1155(w3, account, CTF_TOKEN, operator, f"CTF -> {label}")

    logger.info("\nAll approvals complete!")


if __name__ == "__main__":
    main()
