"""
Entry point for Polymarket Arb Bot with Web UI.

Starts the bot in a separate thread and runs FastAPI web server.
"""

import threading
import time
import signal
import sys
import uvicorn
import logging

from src.bot import ArbBot
from src.sandbox import SandboxEngine, BaseEngine
from src.web.state_manager import StateManager
from src.web.app import app, init_app
from src import config

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Global references
bot_thread = None
bot_instance = None
state_manager = None
shutdown_event = threading.Event()


def run_bot(sm: StateManager, starting_balance: float = None):
    """Run the bot in a separate thread."""
    global bot_instance
    try:
        logger.info("Starting bot thread...")

        engine = None
        if config.LIVE_MODE:
            from src.live_engine import LiveEngine
            logger.info("LIVE MODE enabled — initializing LiveEngine")
            engine = LiveEngine(starting_balance=starting_balance, state_manager=sm)

        bot_instance = ArbBot(state_manager=sm, starting_balance=starting_balance, engine=engine)
        bot_instance.run()
    except Exception as e:
        logger.error(f"Bot thread error: {e}", exc_info=True)
        sm.add_error({
            "message": f"Bot startup failed: {e}",
            "level": "error",
            "context": "run_bot",
        })
    finally:
        logger.info("Bot thread stopped")


def reset_bot(starting_balance: float = None):
    """Stop current bot, reset state, start fresh bot thread."""
    global bot_instance, bot_thread, state_manager

    logger.info(f"Resetting bot (balance={starting_balance})...")

    # Stop current bot
    if bot_instance:
        bot_instance.running = False
        bot_instance.book_manager.stop()

    # Wait for bot thread to finish
    if bot_thread and bot_thread.is_alive():
        bot_thread.join(timeout=5)

    bot_instance = None

    # Delete persisted state file and reset in-memory state
    BaseEngine.delete_state_file()
    state_manager.reset(starting_balance)

    # Start new bot thread with the requested balance
    bot_thread = threading.Thread(
        target=run_bot,
        args=(state_manager, starting_balance),
        daemon=True,
        name="BotThread"
    )
    bot_thread.start()
    logger.info("Bot reset complete, new thread started")


def save_bot_state():
    """Persist engine state to disk (called from API routes)."""
    global bot_instance
    if bot_instance and hasattr(bot_instance, 'engine') and bot_instance.engine:
        bot_instance.engine.save_state()


def stop_bot():
    """Graceful stop: sets bot_instance.running = False, stops feeds, joins thread, preserves state."""
    global bot_instance, bot_thread, state_manager

    logger.info("Stopping bot...")

    if bot_instance:
        bot_instance.running = False
        bot_instance.book_manager.stop()

    if bot_thread and bot_thread.is_alive():
        bot_thread.join(timeout=5)

    bot_instance = None

    if state_manager:
        state_manager.set_bot_running(False)
        state_manager.add_activity("bot_stop", "Bot stopped by user")

    logger.info("Bot stopped")


def start_bot():
    """Start a new bot thread from persisted state. Guard against double-start."""
    global bot_instance, bot_thread, state_manager

    # Guard: don't start if already running
    if bot_thread and bot_thread.is_alive():
        logger.warning("Bot already running — ignoring start request")
        return

    logger.info("Starting bot...")

    if state_manager:
        state_manager.set_bot_running(True)
        state_manager.add_activity("bot_start", "Bot started by user")

    bot_thread = threading.Thread(
        target=run_bot,
        args=(state_manager,),
        daemon=True,
        name="BotThread"
    )
    bot_thread.start()
    logger.info("Bot thread started")


def switch_mode(mode: str):
    """Switch operating mode: sandbox or live."""
    global bot_instance, bot_thread, state_manager

    logger.info(f"Switching mode to: {mode}")

    # Stop current bot
    if bot_instance:
        bot_instance.running = False
        bot_instance.book_manager.stop()

    if bot_thread and bot_thread.is_alive():
        bot_thread.join(timeout=5)

    bot_instance = None

    # Update config flags at runtime
    if mode == "sandbox":
        config.LIVE_MODE = False
    elif mode == "live":
        config.LIVE_MODE = True

    # Delete persisted state and reset state manager
    BaseEngine.delete_state_file()
    state_manager.reset()
    state_manager.set_mode(mode)

    # Start new bot thread
    bot_thread = threading.Thread(
        target=run_bot,
        args=(state_manager,),
        daemon=True,
        name="BotThread"
    )
    bot_thread.start()
    logger.info(f"Mode switched to {mode}, new bot thread started")


def signal_handler(signum, frame):
    """Handle shutdown signals."""
    logger.info("\nShutdown signal received...")
    shutdown_event.set()

    if bot_instance:
        bot_instance.running = False

    # Give bot thread time to finish
    time.sleep(1)
    sys.exit(0)


def main():
    """Main entry point."""
    global bot_thread, state_manager

    # Print banner
    print("""
╔═══════════════════════════════════════════════════════════════╗
║  POLYMARKET 5-MIN CRYPTO ARB BOT -- WEB UI ENABLED           ║
╚═══════════════════════════════════════════════════════════════╝
    """)

    logger.info(f"Initializing with web UI on {config.WEB_HOST}:{config.WEB_PORT}")

    # Setup signal handlers
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    # Initialize state manager
    state_manager = StateManager()
    state_manager.set_mode("live" if config.LIVE_MODE else "sandbox")
    state_manager.set_asym_enabled(config.ASYM_ENABLED)
    logger.info("State manager initialized")

    # Initialize FastAPI app with state manager, reset, and mode-switch functions
    def get_engine():
        return bot_instance.engine if bot_instance else None

    init_app(state_manager, reset_fn=reset_bot, set_mode_fn=switch_mode,
             save_state_fn=save_bot_state, stop_fn=stop_bot, start_fn=start_bot,
             engine_fn=get_engine)
    logger.info("FastAPI app initialized")

    # Set initial config on state_manager for dashboard display
    state_manager.set_config({
        "threshold": config.TARGET_PAIR_COST,
        "asym_threshold": config.ASYM_TARGET_COST,
        "order_size": config.ORDER_SIZE,
        "assets": config.ASSETS,
        "poll_interval": config.POLL_INTERVAL,
        "asym_enabled": config.ASYM_ENABLED,
        "taker_fee_rate": config.TAKER_FEE_RATE,
    })

    # Start bot in separate thread
    bot_thread = threading.Thread(
        target=run_bot,
        args=(state_manager,),
        daemon=True,
        name="BotThread"
    )
    bot_thread.start()
    logger.info("Bot thread started")

    # Give bot a moment to initialize
    time.sleep(1)

    # Print access info
    if config.LIVE_MODE:
        mode_str = "LIVE -- REAL MONEY"
    else:
        mode_str = "SANDBOX (simulated fills, real orderbook data)"

    print(f"""
╔═══════════════════════════════════════════════════════════════╗
║  WEB DASHBOARD                                               ║
║                                                               ║
║  -> http://localhost:{config.WEB_PORT}                                   ║
║  -> http://{config.WEB_HOST}:{config.WEB_PORT}                               ║
║                                                               ║
║  Mode:      {mode_str:<47}║
║  Assets:    {', '.join(a.upper() for a in config.ASSETS):<47}║
║                                                               ║
║  Press Ctrl+C to stop                                        ║
╚═══════════════════════════════════════════════════════════════╝
    """)

    try:
        # Run FastAPI server (blocking)
        uvicorn.run(
            app,
            host=config.WEB_HOST,
            port=config.WEB_PORT,
            log_level="info",
            access_log=False
        )
    except KeyboardInterrupt:
        logger.info("Keyboard interrupt received")
    except Exception as e:
        logger.error(f"Web server error: {e}", exc_info=True)
    finally:
        # Cleanup
        logger.info("Shutting down...")
        if bot_instance:
            bot_instance.running = False

        if bot_thread and bot_thread.is_alive():
            logger.info("Waiting for bot thread to finish...")
            bot_thread.join(timeout=5)

        logger.info("Shutdown complete")


if __name__ == "__main__":
    main()
