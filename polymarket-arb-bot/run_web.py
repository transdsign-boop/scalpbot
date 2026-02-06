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
from src.sandbox import SandboxEngine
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
        bot_instance = ArbBot(state_manager=sm, starting_balance=starting_balance)
        bot_instance.run()
    except Exception as e:
        logger.error(f"Bot thread error: {e}", exc_info=True)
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
    SandboxEngine.delete_state_file()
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
║  🤖 POLYMARKET 15-MIN CRYPTO ARB BOT — WEB UI ENABLED         ║
╚═══════════════════════════════════════════════════════════════╝
    """)

    logger.info(f"Initializing with web UI on {config.WEB_HOST}:{config.WEB_PORT}")

    # Setup signal handlers
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    # Initialize state manager
    state_manager = StateManager()
    logger.info("State manager initialized")

    # Initialize FastAPI app with state manager and reset function
    init_app(state_manager, reset_fn=reset_bot)
    logger.info("FastAPI app initialized")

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
    print(f"""
╔═══════════════════════════════════════════════════════════════╗
║  🌐 WEB DASHBOARD                                             ║
║                                                               ║
║  → http://localhost:{config.WEB_PORT}                                    ║
║  → http://{config.WEB_HOST}:{config.WEB_PORT}                                ║
║                                                               ║
║  Strategy:  distinct-baguette replication                    ║
║  Mode:      SANDBOX (simulated fills, real orderbook data)   ║
║  Balance:   ${config.SIM_BALANCE:,.2f} USDC (simulated)                          ║
║  Assets:    {', '.join(a.upper() for a in config.ASSETS)}                                          ║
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
