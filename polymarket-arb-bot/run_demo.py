"""
Demo mode for Polymarket Arb Bot Web UI.
Generates simulated market data to demonstrate the dashboard.
"""

import threading
import time
import random
import signal
import sys
import uvicorn
import logging

from src.web.state_manager import StateManager
from src.web.app import app, init_app
from src import config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

shutdown_event = threading.Event()


def generate_demo_data(state_manager: StateManager):
    """Generate simulated trading data for demo."""

    balance = config.SIM_BALANCE
    total_pnl = 0
    scan_count = 0
    arb_detections = 0

    assets = ['btc', 'eth', 'sol']

    logger.info("Starting demo data generator...")

    while not shutdown_event.is_set():
        scan_count += 1

        # Simulate market discovery
        for asset in assets:
            market_slug = f"{asset}-updown-15m-{int(time.time())}"

            # Random orderbook data
            yes_ask = random.uniform(0.45, 0.55)
            no_ask = random.uniform(0.45, 0.55)
            combined = yes_ask + no_ask

            # Sometimes create arbitrage opportunities
            if random.random() < 0.2:  # 20% chance of arb
                yes_ask = random.uniform(0.46, 0.49)
                no_ask = random.uniform(0.48, 0.51)
                combined = yes_ask + no_ask
                arb_opportunity = combined < 0.99
                if arb_opportunity:
                    arb_detections += 1
            else:
                arb_opportunity = False

            # Generate orderbook
            yes_bids = [[yes_ask - random.uniform(0.01, 0.03), random.randint(50, 300)] for _ in range(5)]
            yes_asks = [[yes_ask + random.uniform(0, 0.02), random.randint(50, 300)] for _ in range(5)]
            no_bids = [[no_ask - random.uniform(0.01, 0.03), random.randint(50, 300)] for _ in range(5)]
            no_asks = [[no_ask + random.uniform(0, 0.02), random.randint(50, 300)] for _ in range(5)]

            market_data = {
                "slug": market_slug,
                "asset": asset,
                "question": f"Will {asset.upper()} go up or down in the next 15 minutes?",
                "end_time": int(time.time()) + random.randint(300, 900),
                "time_remaining": random.randint(300, 900),
                "yes_ask": yes_ask,
                "no_ask": no_ask,
                "combined_cost": combined,
                "arb_opportunity": arb_opportunity,
                "yes_book": {"bids": yes_bids, "asks": yes_asks},
                "no_book": {"bids": no_bids, "asks": no_asks}
            }

            state_manager.update_market(market_slug, market_data)

            # Simulate occasional trades
            if arb_opportunity and random.random() < 0.3:
                # Simulate YES fill
                fill_data = {
                    "timestamp": time.time(),
                    "market_slug": market_slug,
                    "asset": asset,
                    "side": "yes",
                    "action": "buy",
                    "price": yes_ask,
                    "size": 100,
                    "cost": yes_ask * 100,
                    "fee": yes_ask * 100 * 0.02
                }
                state_manager.add_fill(fill_data)

                # Simulate NO fill
                fill_data = {
                    "timestamp": time.time(),
                    "market_slug": market_slug,
                    "asset": asset,
                    "side": "no",
                    "action": "buy",
                    "price": no_ask,
                    "size": 100,
                    "cost": no_ask * 100,
                    "fee": no_ask * 100 * 0.02
                }
                state_manager.add_fill(fill_data)

                # Update position
                position_data = {
                    "asset": asset,
                    "yes_shares": 100,
                    "no_shares": 100,
                    "yes_avg_cost": yes_ask,
                    "no_avg_cost": no_ask,
                    "total_invested": (yes_ask + no_ask) * 100
                }
                state_manager.update_position(market_slug, position_data)

                # Simulate profit
                profit = (1.0 - combined) * 100
                total_pnl += profit
                balance += profit

        # Update status
        state_manager.update_scan_status(
            scan_count,
            arb_detections,
            balance,
            total_pnl,
            arb_detections * 2.0  # Simulate fees
        )

        time.sleep(2)  # Update every 2 seconds

    logger.info("Demo data generator stopped")


def signal_handler(signum, frame):
    """Handle shutdown signals."""
    logger.info("\nShutdown signal received...")
    shutdown_event.set()
    time.sleep(1)
    sys.exit(0)


def main():
    """Main entry point for demo mode."""

    print("""
╔═══════════════════════════════════════════════════════════════╗
║  🎮 POLYMARKET ARB BOT — DEMO MODE                            ║
╚═══════════════════════════════════════════════════════════════╝
    """)

    logger.info("Initializing DEMO mode with simulated data")

    # Setup signal handlers
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    # Initialize state manager
    state_manager = StateManager()
    state_manager.set_starting_balance(config.SIM_BALANCE)
    logger.info("State manager initialized")

    # Initialize FastAPI app
    init_app(state_manager)
    logger.info("FastAPI app initialized")

    # Start demo data generator in thread
    demo_thread = threading.Thread(
        target=generate_demo_data,
        args=(state_manager,),
        daemon=True,
        name="DemoDataThread"
    )
    demo_thread.start()
    logger.info("Demo data generator started")

    time.sleep(1)

    print(f"""
╔═══════════════════════════════════════════════════════════════╗
║  🌐 DEMO DASHBOARD                                            ║
║                                                               ║
║  → http://localhost:{config.WEB_PORT}                                    ║
║                                                               ║
║  Mode:      DEMO (simulated market data)                     ║
║  Purpose:   Demonstrate dashboard features                   ║
║  Note:      Markets are randomly generated every 2 seconds   ║
║                                                               ║
║  Press Ctrl+C to stop                                        ║
╚═══════════════════════════════════════════════════════════════╝
    """)

    try:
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
        logger.info("Shutting down...")
        shutdown_event.set()
        if demo_thread.is_alive():
            demo_thread.join(timeout=2)
        logger.info("Shutdown complete")


if __name__ == "__main__":
    main()
