"""
Automatic data fetch scheduler.

On Streamlit Cloud there is no cron. Instead, every page load calls
check_and_fetch(). If the current time is past 6:00 PM ET and the last
fetch was before today's 6:00 PM ET cutoff, a background thread fetches
all 349 companies from Yahoo Finance.

A threading lock prevents multiple simultaneous fetches.
Status is exposed via get_fetch_status() for the sidebar to display.
"""

import logging
import threading
import time
from datetime import datetime, timedelta, timezone, date

logger = logging.getLogger(__name__)

# US Eastern Time (UTC-5 standard, UTC-4 daylight)
# We approximate with UTC-4 during DST, UTC-5 otherwise.
# For simplicity, we use a fixed UTC-4 offset (safe: worst case fetch
# triggers one hour early in winter, which is fine).
ET = timezone(timedelta(hours=-4))

FETCH_HOUR = 18  # 6:00 PM ET

# Module level state (persists across Streamlit reruns within one process)
_lock = threading.Lock()
_status = {
    "running": False,
    "last_auto_fetch": None,
    "progress": 0,
    "total": 0,
    "fetched": 0,
    "failed": 0,
    "current_ticker": "",
    "error": None,
}


def get_fetch_status() -> dict:
    """Return a copy of the current auto fetch status."""
    return dict(_status)


def _needs_fetch(last_fetch_timestamp: str | None) -> bool:
    """
    Return True if a fetch should run.

    Logic:
      - Current ET time must be >= 6:00 PM
      - Last fetch must be before today's 6:00 PM ET cutoff
      - If DB is empty (last_fetch is None), always fetch
    """
    now_et = datetime.now(ET)

    # Not yet 6 PM ET today: no fetch
    if now_et.hour < FETCH_HOUR:
        return last_fetch_timestamp is None  # unless DB is empty

    # Build today's 6 PM ET cutoff
    cutoff = now_et.replace(hour=FETCH_HOUR, minute=0, second=0, microsecond=0)

    if last_fetch_timestamp is None:
        return True

    # Parse last fetch timestamp (stored as UTC ISO string)
    try:
        last_dt = datetime.fromisoformat(last_fetch_timestamp)
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        last_et = last_dt.astimezone(ET)
        return last_et < cutoff
    except Exception:
        return True


def _run_fetch_background():
    """Background thread: fetch all companies."""
    # Import here to avoid circular imports at module load time
    from config.company_registry import COMPANY_REGISTRY
    from config.settings import DB_PATH
    from fetcher.db_manager import DBManager
    from fetcher.yf_fetcher import fetch_company_data
    from fetcher.run_fetch import process_one_company

    try:
        db = DBManager(DB_PATH)
        tickers = list(COMPANY_REGISTRY.items())
        total = len(tickers)

        _status["total"] = total
        _status["fetched"] = 0
        _status["failed"] = 0
        _status["error"] = None

        logger.info(f"Auto fetch started: {total} companies")

        for idx, (ticker, info) in enumerate(tickers, 1):
            _status["progress"] = idx
            _status["current_ticker"] = ticker
            try:
                raw = fetch_company_data(ticker)
                if raw is None:
                    _status["failed"] += 1
                    continue

                snapshot = process_one_company(ticker, info, raw)
                db.upsert_snapshot(snapshot)
                _status["fetched"] += 1

                if idx < total:
                    time.sleep(0.25)

            except Exception as e:
                _status["failed"] += 1
                logger.warning(f"Auto fetch {ticker} failed: {e}")

        _status["last_auto_fetch"] = datetime.now(ET).isoformat()
        logger.info(
            f"Auto fetch done: {_status['fetched']} fetched, "
            f"{_status['failed']} failed"
        )

    except Exception as e:
        _status["error"] = str(e)
        logger.error(f"Auto fetch crashed: {e}")

    finally:
        _status["running"] = False
        _status["current_ticker"] = ""


def check_and_fetch():
    """
    Called on every page load. If data is stale and no fetch is running,
    starts a background fetch thread.

    Returns the current status dict.
    """
    if _status["running"]:
        return get_fetch_status()

    # Check if fetch is needed
    from config.settings import DB_PATH
    from fetcher.db_manager import DBManager

    try:
        db = DBManager(DB_PATH)
        last_ts = db.get_last_fetch_time()
    except Exception:
        last_ts = None

    if not _needs_fetch(last_ts):
        return get_fetch_status()

    # Acquire lock and start fetch
    acquired = _lock.acquire(blocking=False)
    if not acquired:
        return get_fetch_status()

    try:
        if _status["running"]:
            return get_fetch_status()

        _status["running"] = True
        _status["progress"] = 0
        thread = threading.Thread(target=_run_fetch_background, daemon=True)
        thread.start()
        logger.info("Auto fetch thread started")

    finally:
        _lock.release()

    return get_fetch_status()
