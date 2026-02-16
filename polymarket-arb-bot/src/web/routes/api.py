"""REST API endpoints for bot data."""

import time
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Dict, List, Any, Optional, Literal

router = APIRouter()

# State manager and functions will be injected by app.py
state_manager = None
_reset_fn = None
_set_mode_fn = None
_save_state_fn = None
_stop_fn = None
_start_fn = None
_engine = None


class ResetRequest(BaseModel):
    starting_balance: Optional[float] = None


class SetModeRequest(BaseModel):
    mode: Literal["sandbox", "live"]


class SetAsymRequest(BaseModel):
    enabled: bool


class SetThresholdsRequest(BaseModel):
    arb_threshold: Optional[float] = None
    asym_threshold: Optional[float] = None


class SetOrderSizeRequest(BaseModel):
    order_size: int


def init_api(manager, reset_fn=None, set_mode_fn=None,
             save_state_fn=None, stop_fn=None, start_fn=None, engine=None):
    """Initialize API routes with state manager."""
    global state_manager, _reset_fn, _set_mode_fn, _save_state_fn, _stop_fn, _start_fn, _engine
    state_manager = manager
    _reset_fn = reset_fn
    _set_mode_fn = set_mode_fn
    _save_state_fn = save_state_fn
    _stop_fn = stop_fn
    _start_fn = start_fn
    _engine = engine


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


@router.post("/api/set-mode")
async def set_mode(req: SetModeRequest) -> Dict[str, Any]:
    """Switch bot operating mode (sandbox / live)."""
    if not _set_mode_fn:
        raise HTTPException(status_code=503, detail="Mode switching not available")

    from src import config
    if req.mode == "live" and not config.PRIVATE_KEY:
        raise HTTPException(
            status_code=400,
            detail="PRIVATE_KEY not configured — cannot switch to live mode",
        )

    _set_mode_fn(req.mode)
    return {"status": "ok", "mode": req.mode}


@router.post("/api/set-asym")
async def set_asym(req: SetAsymRequest) -> Dict[str, Any]:
    """Toggle asymmetric strategy on/off at runtime."""
    if not state_manager:
        raise HTTPException(status_code=503, detail="State manager not initialized")

    from src import config
    config.ASYM_ENABLED = req.enabled
    state_manager.set_asym_enabled(req.enabled)
    # Persist to disk so the toggle survives restarts
    if _save_state_fn:
        _save_state_fn()
    return {"status": "ok", "asym_enabled": req.enabled}


@router.post("/api/set-thresholds")
async def set_thresholds(req: SetThresholdsRequest) -> Dict[str, Any]:
    """Adjust entry thresholds for pure arb and/or asymmetric strategy."""
    if not state_manager:
        raise HTTPException(status_code=503, detail="State manager not initialized")

    from src import config

    if req.arb_threshold is not None:
        if not (0.90 <= req.arb_threshold <= 1.00):
            raise HTTPException(status_code=400, detail="arb_threshold must be between 0.90 and 1.00")
        config.TARGET_PAIR_COST = req.arb_threshold

    if req.asym_threshold is not None:
        if not (0.90 <= req.asym_threshold <= 1.00):
            raise HTTPException(status_code=400, detail="asym_threshold must be between 0.90 and 1.00")
        config.ASYM_TARGET_COST = req.asym_threshold

    # Update config snapshot for frontend
    with state_manager._lock:
        state_manager._state.config["threshold"] = config.TARGET_PAIR_COST
        state_manager._state.config["asym_threshold"] = config.ASYM_TARGET_COST

    # Persist to disk
    if _save_state_fn:
        _save_state_fn()

    return {
        "status": "ok",
        "arb_threshold": config.TARGET_PAIR_COST,
        "asym_threshold": config.ASYM_TARGET_COST,
    }


@router.post("/api/set-order-size")
async def set_order_size(req: SetOrderSizeRequest) -> Dict[str, Any]:
    """Adjust order size at runtime."""
    if not state_manager:
        raise HTTPException(status_code=503, detail="State manager not initialized")

    if not (5 <= req.order_size <= 1000):
        raise HTTPException(status_code=400, detail="order_size must be between 5 and 1000")

    from src import config
    config.ORDER_SIZE = req.order_size

    with state_manager._lock:
        state_manager._state.config["order_size"] = config.ORDER_SIZE

    if _save_state_fn:
        _save_state_fn()

    return {"status": "ok", "order_size": config.ORDER_SIZE}


@router.post("/api/stop")
async def stop_bot() -> Dict[str, Any]:
    """Stop the bot gracefully."""
    if not _stop_fn:
        raise HTTPException(status_code=503, detail="Stop not available")
    _stop_fn()
    return {"status": "ok", "bot_running": False}


@router.post("/api/start")
async def start_bot() -> Dict[str, Any]:
    """Start the bot (from persisted state)."""
    if not _start_fn:
        raise HTTPException(status_code=503, detail="Start not available")
    _start_fn()
    return {"status": "ok", "bot_running": True}


@router.get("/api/ping-clob")
async def ping_clob() -> Dict[str, Any]:
    """
    Measure real order-path latency from this server to Polymarket CLOB.
    Tests: GET /time, order signing (CPU-only), FOK POST.
    Pre-warms metadata cache so sign timing reflects pure signing, not HTTP fetches.
    """
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    from src import config
    results = {}

    engine = _engine() if callable(_engine) else _engine
    has_client = (engine and hasattr(engine, 'client') and engine.client
                  and hasattr(engine, '_creds_available') and engine._creds_available)

    # Find a real token ID from the bot's known markets
    test_token = None
    if has_client:
        if hasattr(engine, 'position_metadata') and engine.position_metadata:
            meta = next(iter(engine.position_metadata.values()))
            test_token = meta.get("yes_token_id")
        if not test_token and hasattr(engine, '_presigned_orders') and engine._presigned_orders:
            test_token = next(iter(engine._presigned_orders))[0]
        if not test_token and state_manager:
            markets = state_manager.get_markets()
            for m in (markets or []):
                tid = m.get("yes_token_id")
                if tid:
                    test_token = tid
                    break

    loop = asyncio.get_running_loop()
    # Dedicated pool so ping never queues behind presigning on the hot path
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ping")

    # 1. GET /time — using bot's actual HTTP/2 connection
    try:
        from py_clob_client.http_helpers import helpers
        t0 = time.monotonic()
        await asyncio.wait_for(
            loop.run_in_executor(pool, lambda: helpers._http_client.get(f"{config.CLOB_HOST}/time")),
            timeout=5.0)
        get_ms = (time.monotonic() - t0) * 1000
        results["get_time"] = {"ms": round(get_ms, 1), "label": "GET /time"}
    except Exception as e:
        results["get_time"] = {"ms": -1, "error": str(e)[:60], "label": "GET /time"}

    if has_client and test_token:
        from py_clob_client.clob_types import OrderArgs, OrderType
        from py_clob_client.order_builder.constants import BUY

        # 2. Pre-warm metadata cache (tick_size, neg_risk, fee_rate_bps)
        #    so create_order() timing reflects pure CPU signing only
        try:
            def _warm():
                engine.client.get_tick_size(test_token)
                engine.client.get_neg_risk(test_token)
                engine.client.get_fee_rate_bps(test_token)

            t0 = time.monotonic()
            await asyncio.wait_for(
                loop.run_in_executor(pool, _warm), timeout=5.0)
            warm_ms = (time.monotonic() - t0) * 1000
            results["metadata"] = {"ms": round(warm_ms, 1), "label": "Metadata fetch"}
        except Exception as e:
            results["metadata"] = {"ms": -1, "error": str(e)[:60], "label": "Metadata fetch"}

        # 3. Sign (CPU-only — metadata already cached)
        def _sign():
            return engine.client.create_order(
                OrderArgs(token_id=test_token, price=0.01, size=1, side=BUY))

        signed = None
        try:
            t0 = time.monotonic()
            signed = await asyncio.wait_for(
                loop.run_in_executor(pool, _sign), timeout=8.0)
            sign_ms = (time.monotonic() - t0) * 1000
            results["sign"] = {"ms": round(sign_ms, 1), "label": "Sign order"}
        except asyncio.TimeoutError:
            results["sign"] = {"ms": -1, "error": "timeout (8s)", "label": "Sign order"}
        except Exception as e:
            results["sign"] = {"ms": -1, "error": str(e)[:80], "label": "Sign order"}

        # 4. POST — FOK at $0.01, will be rejected but measures real POST latency
        if signed:
            def _post():
                try:
                    return engine.client.post_order(signed, OrderType.FOK)
                except Exception as ex:
                    return {"error": str(ex)}

            try:
                t0 = time.monotonic()
                await asyncio.wait_for(
                    loop.run_in_executor(pool, _post), timeout=8.0)
                post_ms = (time.monotonic() - t0) * 1000
                results["post_order"] = {"ms": round(post_ms, 1), "label": "POST /order (FOK)"}
            except asyncio.TimeoutError:
                results["post_order"] = {"ms": -1, "error": "timeout (8s)", "label": "POST /order (FOK)"}
            except Exception as e:
                results["post_order"] = {"ms": -1, "error": str(e)[:80], "label": "POST /order (FOK)"}
        else:
            results["post_order"] = {"ms": -1, "error": "sign failed", "label": "POST /order (FOK)"}
    elif has_client:
        results["sign"] = {"ms": -1, "error": "no active markets", "label": "Sign order"}
        results["post_order"] = {"ms": -1, "error": "no active markets", "label": "POST /order (FOK)"}
    else:
        results["sign"] = {"ms": -1, "error": "no CLOB client", "label": "Sign order"}
        results["post_order"] = {"ms": -1, "error": "no CLOB client", "label": "POST /order (FOK)"}

    pool.shutdown(wait=False)

    # Summary — only avg the core steps (GET, sign, POST), not metadata warm
    core = [results.get(k, {}).get("ms", -1) for k in ("get_time", "sign", "post_order")]
    valid = [ms for ms in core if isinstance(ms, (int, float)) and ms > 0]
    results["avg_ms"] = round(sum(valid) / len(valid), 1) if valid else -1

    return results
