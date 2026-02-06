"""WebSocket handler for real-time updates."""

import asyncio
import json
from fastapi import WebSocket, WebSocketDisconnect
from typing import Set
import logging

logger = logging.getLogger(__name__)

# Active WebSocket connections
active_connections: Set[WebSocket] = set()

# State manager will be injected by app.py
state_manager = None


def init_websocket(manager):
    """Initialize WebSocket routes with state manager."""
    global state_manager
    state_manager = manager


async def websocket_endpoint(websocket: WebSocket):
    """
    Handle WebSocket connection for real-time updates.

    Accepts connection, sends initial state, then streams updates.
    """
    await websocket.accept()
    active_connections.add(websocket)

    try:
        # Send initial state snapshot
        if state_manager:
            snapshot = state_manager.get_snapshot()
            await websocket.send_json({
                "type": "initial_state",
                "timestamp": snapshot.last_update,
                "data": snapshot.to_dict()
            })

        # Keep connection alive and stream updates
        while True:
            # Check for updates from state manager
            if state_manager:
                update = state_manager.get_update(timeout=0.5)
                if update:
                    await websocket.send_json(update)
            else:
                # No state manager, just keep alive
                await asyncio.sleep(0.5)

            # Send heartbeat every 30 seconds
            # (Client can detect disconnect if heartbeat stops)

    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected")
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
    finally:
        active_connections.discard(websocket)


async def broadcast_update(update: dict):
    """
    Broadcast an update to all connected clients.

    Args:
        update: Update dictionary with type, timestamp, and data
    """
    if not active_connections:
        return

    disconnected = set()

    for connection in active_connections:
        try:
            await connection.send_json(update)
        except Exception as e:
            logger.error(f"Failed to send to client: {e}")
            disconnected.add(connection)

    # Remove disconnected clients
    for connection in disconnected:
        active_connections.discard(connection)


def get_active_connection_count() -> int:
    """Get number of active WebSocket connections."""
    return len(active_connections)
