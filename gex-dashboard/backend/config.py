import os

from dotenv import load_dotenv

load_dotenv()


def _bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


DHAN_CLIENT_ID = os.getenv("DHAN_CLIENT_ID", "")
DHAN_ACCESS_TOKEN = os.getenv("DHAN_ACCESS_TOKEN", "")

# If true, ignore DHAN_ACCESS_TOKEN and instead mint + auto-refresh a token
# daily via Dhan's TOTP-based programmatic auth flow (see backend/dhan_auth.py).
DHAN_USE_TOTP_AUTH = _bool("DHAN_USE_TOTP_AUTH", False)
DHAN_PIN = os.getenv("DHAN_PIN", "")
DHAN_TOTP_SECRET = os.getenv("DHAN_TOTP_SECRET", "")

DHAN_UNDERLYING_SCRIP = int(os.getenv("DHAN_UNDERLYING_SCRIP", "13"))
DHAN_UNDERLYING_SEG = os.getenv("DHAN_UNDERLYING_SEG", "IDX_I")

NIFTY_LOT_SIZE = int(os.getenv("NIFTY_LOT_SIZE", "75"))

POLL_INTERVAL_SECONDS = max(3, int(os.getenv("POLL_INTERVAL_SECONDS", "5")))
EXPIRIES_TO_TRACK = int(os.getenv("EXPIRIES_TO_TRACK", "1"))
FLOW_WINDOW_TICKS = int(os.getenv("FLOW_WINDOW_TICKS", "12"))

USE_MOCK_DATA = _bool("USE_MOCK_DATA", True)

DB_PATH = os.getenv("DB_PATH", "./gex_history.db")

DHAN_BASE_URL = "https://api.dhan.co/v2"
