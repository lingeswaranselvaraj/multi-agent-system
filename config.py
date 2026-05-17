"""
config.py — Load all secrets and configuration from .env using python-dotenv.
All constants are typed and centralised here; no other module hard-codes secrets.
"""

import os
from dotenv import load_dotenv

# Load .env from the project root (one level above this file)
load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), ".env"))

# ─── Azure OpenAI ────────────────────────────────────────────────────────────
AZURE_OPENAI_API_KEY: str = os.getenv("AZURE_OPENAI_API_KEY", "")
AZURE_OPENAI_ENDPOINT: str = os.getenv("AZURE_OPENAI_ENDPOINT", "")
AZURE_OPENAI_API_VERSION: str = os.getenv("AZURE_OPENAI_API_VERSION", "2024-08-01-preview")
AZURE_OPENAI_DEPLOYMENT: str = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-35-turbo")

# Aliases used throughout the codebase
OPENAI_MODEL: str = AZURE_OPENAI_DEPLOYMENT

# ─── ServiceNow ───────────────────────────────────────────────────────────────
SNOW_INSTANCE: str = os.getenv("SNOW_INSTANCE", "")
SNOW_USER: str = os.getenv("SNOW_USER", "")
SNOW_PASSWORD: str = os.getenv("SNOW_PASSWORD", "")

# ─── Booking API ──────────────────────────────────────────────────────────────
BOOKING_API_URL: str = os.getenv("BOOKING_API_URL", "MOCK")
BOOKING_API_KEY: str = os.getenv("BOOKING_API_KEY", "")

# ─── File Paths ───────────────────────────────────────────────────────────────
_BASE_DIR: str = os.path.dirname(os.path.abspath(__file__))


def _resolve(env_key: str, default_rel: str) -> str:
    """Return an absolute path: env var if set (made absolute if relative), else default."""
    raw = os.getenv(env_key, default_rel)
    return raw if os.path.isabs(raw) else os.path.join(_BASE_DIR, raw)


LOG_FILE_PATH: str = _resolve("LOG_FILE_PATH", "logs/amadeus_app.log")
EXCEL_BOOKINGS_PATH: str = _resolve("EXCEL_BOOKINGS_PATH", "data/booking_database.xlsx")
EXCEL_API_PATH: str = _resolve("EXCEL_API_PATH", "data/booking_api_responses.xlsx")

# ─── Abuse Score Thresholds ───────────────────────────────────────────────────
ABUSE_SCORE_CRITICAL: int = int(os.getenv("ABUSE_SCORE_CRITICAL", "80"))
ABUSE_SCORE_HIGH: int = int(os.getenv("ABUSE_SCORE_HIGH", "60"))
ABUSE_SCORE_MEDIUM: int = int(os.getenv("ABUSE_SCORE_MEDIUM", "30"))
