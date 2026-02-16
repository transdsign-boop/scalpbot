"""
FastAPI application for Polymarket Arb Bot Web UI.

Serves React SPA and provides REST API + WebSocket for real-time updates.
"""

from pathlib import Path
from fastapi import FastAPI, WebSocket
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import logging

from .routes import api, websocket
from .state_manager import StateManager

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Initialize FastAPI app
app = FastAPI(
    title="Polymarket Arb Bot",
    description="Real-time dashboard for 15-minute crypto arbitrage bot",
    version="1.0.0"
)

# State manager instance (injected from run_web.py)
_state_manager: StateManager = None


def init_app(state_manager: StateManager, reset_fn=None, set_mode_fn=None,
             save_state_fn=None, stop_fn=None, start_fn=None, engine_fn=None):
    """
    Initialize the FastAPI app with state manager.

    Args:
        state_manager: StateManager instance shared with bot thread
        reset_fn: Callable to reset the bot (from run_web.py)
        set_mode_fn: Callable to switch operating mode (from run_web.py)
        save_state_fn: Callable to persist engine state to disk
        stop_fn: Callable to stop the bot gracefully
        start_fn: Callable to start the bot from persisted state
        engine_fn: Callable that returns the current engine (for latency testing)
    """
    global _state_manager
    _state_manager = state_manager

    # Inject state manager and functions into routes
    api.init_api(state_manager, reset_fn, set_mode_fn,
                 save_state_fn=save_state_fn,
                 stop_fn=stop_fn, start_fn=start_fn,
                 engine=engine_fn)
    websocket.init_websocket(state_manager)

    logger.info("FastAPI app initialized with state manager")


# Determine paths
PROJECT_ROOT = Path(__file__).parent.parent.parent
WEB_ROOT = PROJECT_ROOT / "web"
DIST_DIR = WEB_ROOT / "static" / "dist"

# Create directories if they don't exist
DIST_DIR.mkdir(parents=True, exist_ok=True)

# Mount Vite build output for static assets
if DIST_DIR.exists():
    app.mount("/static/dist", StaticFiles(directory=str(DIST_DIR)), name="static-dist")


# =================================================================
# ROUTES
# =================================================================

@app.get("/", response_class=FileResponse)
async def dashboard():
    """Serve the React SPA."""
    index_path = DIST_DIR / "index.html"
    if index_path.exists():
        return FileResponse(str(index_path))
    return FileResponse(str(DIST_DIR / "index.html"))


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "active_connections": websocket.get_active_connection_count()
    }


# Include REST API routes
app.include_router(api.router)


# WebSocket endpoint
@app.websocket("/ws")
async def websocket_route(ws: WebSocket):
    """WebSocket endpoint for real-time updates."""
    await websocket.websocket_endpoint(ws)


# =================================================================
# LIFECYCLE
# =================================================================

@app.on_event("startup")
async def startup_event():
    """Run on application startup."""
    logger.info("Polymarket Arb Bot Web UI starting...")
    logger.info(f"Web root: {WEB_ROOT}")
    logger.info(f"Dist dir: {DIST_DIR}")


@app.on_event("shutdown")
async def shutdown_event():
    """Run on application shutdown."""
    logger.info("Polymarket Arb Bot Web UI shutting down...")
