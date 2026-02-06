"""REST API endpoints for bot data."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Dict, List, Any, Optional

router = APIRouter()

# State manager and reset function will be injected by app.py
state_manager = None
_reset_fn = None


class ResetRequest(BaseModel):
    starting_balance: Optional[float] = None


def init_api(manager, reset_fn=None):
    """Initialize API routes with state manager."""
    global state_manager, _reset_fn
    state_manager = manager
    _reset_fn = reset_fn


@router.get("/api/status")
async def get_status() -> Dict[str, Any]:
    """Get current bot status."""
    if not state_manager:
        raise HTTPException(status_code=503, detail="State manager not initialized")
    return state_manager.get_status()


@router.get("/api/markets")
async def get_markets() -> List[Dict[str, Any]]:
    """Get all active markets with orderbooks."""
    if not state_manager:
        raise HTTPException(status_code=503, detail="State manager not initialized")
    return state_manager.get_markets()


@router.get("/api/positions")
async def get_positions() -> List[Dict[str, Any]]:
    """Get all open positions."""
    if not state_manager:
        raise HTTPException(status_code=503, detail="State manager not initialized")
    return state_manager.get_positions()


@router.get("/api/trades")
async def get_trades() -> Dict[str, List]:
    """Get recent fills and settled results."""
    if not state_manager:
        raise HTTPException(status_code=503, detail="State manager not initialized")
    return state_manager.get_trades()


@router.get("/api/asymmetric")
async def get_asymmetric() -> Dict[str, Any]:
    """Get asymmetric strategy states."""
    if not state_manager:
        raise HTTPException(status_code=503, detail="State manager not initialized")
    return state_manager.get_asymmetric_states()


@router.get("/api/snapshot")
async def get_snapshot() -> Dict[str, Any]:
    """Get complete state snapshot."""
    if not state_manager:
        raise HTTPException(status_code=503, detail="State manager not initialized")
    snapshot = state_manager.get_snapshot()
    return snapshot.to_dict()


@router.post("/api/reset")
async def reset_bot(req: ResetRequest) -> Dict[str, Any]:
    """Reset bot with optional new starting balance."""
    if not _reset_fn:
        raise HTTPException(status_code=503, detail="Reset not available")
    balance = req.starting_balance
    if balance is not None and balance < 10:
        raise HTTPException(status_code=400, detail="Minimum balance is $10")
    _reset_fn(balance)
    return {"status": "ok", "starting_balance": balance or state_manager.get_status()["starting_balance"]}
