"""
tools/booking_tools.py

StructuredTools:
  - get_booking_api_details  — retrieves booking data from API or mock Excel
  - analyse_abuse_signals    — uses an LLM to classify the abuse type and severity

BOOKING_API_URL=MOCK → reads from booking_api_responses.xlsx
BOOKING_API_URL=<url> → real HTTP GET call with Bearer auth
"""

import os
from typing import Optional

import pandas as pd
import requests
from langchain_core.tools import StructuredTool
from langchain_openai import AzureChatOpenAI
from pydantic import BaseModel, Field

from config import (
    BOOKING_API_KEY,
    BOOKING_API_URL,
    EXCEL_API_PATH,
    AZURE_OPENAI_API_KEY,
    AZURE_OPENAI_ENDPOINT,
    AZURE_OPENAI_API_VERSION,
    AZURE_OPENAI_DEPLOYMENT,
    ABUSE_SCORE_CRITICAL,
    ABUSE_SCORE_HIGH,
    ABUSE_SCORE_MEDIUM,
)


# ─── Module-level Excel cache ─────────────────────────────────────────────────

_api_df: Optional[pd.DataFrame] = None
_api_mtime: float = 0.0


def _get_mtime(path: str) -> float:
    """Return file mtime or 0 if path does not exist."""
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def _load_api_df() -> pd.DataFrame:
    """Load and cache the BookingAPI_Responses sheet, refreshing on mtime change."""
    global _api_df, _api_mtime
    current_mtime = _get_mtime(EXCEL_API_PATH)
    if _api_df is None or current_mtime != _api_mtime:
        _api_df = pd.read_excel(
            EXCEL_API_PATH, sheet_name="BookingAPI_Responses", dtype=str
        ).fillna("")
        _api_mtime = current_mtime
    return _api_df


# ─── get_booking_api_details ──────────────────────────────────────────────────

class BookingDetailsInput(BaseModel):
    """Input schema for get_booking_api_details."""

    booking_ref: str = Field(
        ..., description="Booking reference / PNR, e.g. 'DEF456'"
    )


def _get_booking_api_details(booking_ref: str) -> str:
    """
    Retrieve full booking details for a given booking reference.

    When BOOKING_API_URL is 'MOCK' (or not set), reads from the Excel mock file.
    Otherwise performs a real HTTP GET to the configured booking API endpoint.

    Returns a formatted string with all fields, highlighting abuse_score,
    abuse_signals, ip_address, device_fingerprint, and payment_status.
    """
    use_mock = BOOKING_API_URL.strip().upper() == "MOCK" or not BOOKING_API_URL.strip()

    if use_mock:
        # ── Mock path ──────────────────────────────────────────────────────────
        try:
            df = _load_api_df()
        except FileNotFoundError:
            return f"ERROR: Mock Excel file not found at {EXCEL_API_PATH}"
        except Exception as exc:
            return f"ERROR: Could not load mock booking data — {exc}"

        row = df[df["booking_ref"].str.upper() == booking_ref.strip().upper()]
        if row.empty:
            return f"Booking '{booking_ref}' not found in mock data."
        r = row.iloc[0].to_dict()
    else:
        # ── Live API path ──────────────────────────────────────────────────────
        url = f"{BOOKING_API_URL.rstrip('/')}/bookings/{booking_ref}"
        headers = {
            "Authorization": f"Bearer {BOOKING_API_KEY}",
            "Accept": "application/json",
        }
        try:
            resp = requests.get(url, headers=headers, timeout=10)
        except requests.exceptions.ConnectionError as exc:
            return f"ERROR: Connection failed — {exc}"
        except requests.exceptions.Timeout:
            return f"ERROR: Booking API timed out for '{booking_ref}'"
        except Exception as exc:
            return f"ERROR: Unexpected error calling booking API — {exc}"

        if resp.status_code == 404:
            return f"Booking '{booking_ref}' not found (404)."
        if resp.status_code == 401:
            return "ERROR: Booking API authentication failed (401 Unauthorized)."
        if resp.status_code >= 500:
            return f"ERROR: Booking API server error ({resp.status_code})."
        if not resp.ok:
            return f"ERROR: Booking API returned {resp.status_code} — {resp.text[:200]}"

        try:
            r = resp.json()
        except Exception:
            return f"ERROR: Booking API returned non-JSON response — {resp.text[:300]}"

    # ── Format output ──────────────────────────────────────────────────────────
    lines = [f"BOOKING DETAILS: {booking_ref}"]
    lines.append("-" * 50)
    highlight_keys = {
        "abuse_score", "abuse_signals", "ip_address",
        "device_fingerprint", "payment_status",
    }
    for key, value in r.items():
        prefix = "*** " if key in highlight_keys else "    "
        lines.append(f"{prefix}{key}: {value}")
    return "\n".join(lines)


get_booking_api_details = StructuredTool.from_function(
    func=_get_booking_api_details,
    name="get_booking_api_details",
    description=(
        "Retrieve live or mock booking API data for a booking reference. "
        "Returns all booking fields with special emphasis on abuse_score, "
        "abuse_signals, ip_address, device_fingerprint, and payment_status."
    ),
    args_schema=BookingDetailsInput,
)


# ─── analyse_abuse_signals ────────────────────────────────────────────────────

class AnalyseSignalsInput(BaseModel):
    """Input schema for analyse_abuse_signals."""

    booking_ref: str = Field(..., description="Booking reference, e.g. 'DEF456'")
    abuse_signals: str = Field(
        ..., description="Raw abuse_signals string from the booking API"
    )
    abuse_score: int = Field(
        ..., description="Numeric abuse score 0-100 from the booking API"
    )


def _determine_snow_team(abuse_score: int, abuse_type_raw: str) -> str:
    """
    Determine the ServiceNow assignment group based on abuse score and type.

    Rules (in priority order):
      - score >= ABUSE_SCORE_CRITICAL OR SEAT_BLOCK in type OR AGENT_SUSPENDED
        → 'Fraud & Revenue Integrity'
      - CANCEL_REBOOK or PHANTOM in type → 'Revenue Management'
      - NAME_CHANGE in type → 'Ticketing Operations'
      - score < ABUSE_SCORE_MEDIUM → 'General Support'
      - default → 'Revenue Management'
    """
    utype = abuse_type_raw.upper()
    if (
        abuse_score >= ABUSE_SCORE_CRITICAL
        or "SEAT_BLOCK" in utype
        or "AGENT_SUSPENDED" in utype
    ):
        return "Fraud & Revenue Integrity"
    if "CANCEL_REBOOK" in utype or "PHANTOM" in utype:
        return "Revenue Management"
    if "NAME_CHANGE" in utype:
        return "Ticketing Operations"
    if abuse_score < ABUSE_SCORE_MEDIUM:
        return "General Support"
    return "Revenue Management"


def _analyse_abuse_signals(
    booking_ref: str,
    abuse_signals: str,
    abuse_score: int,
) -> str:
    """
    Call an LLM to classify abuse type, severity, evidence, recommended action,
    and ServiceNow team assignment for a given booking.

    Returns structured text with headers:
      ABUSE TYPE / SEVERITY / EVIDENCE / RECOMMENDED ACTION / SERVICENOW TEAM
    """
    prompt = (
        f"You are a flight booking fraud analyst. Given these abuse signals for "
        f"booking {booking_ref} with score {abuse_score}/100: {abuse_signals}\n\n"
        "Provide:\n"
        "1. ABUSE TYPE: Primary abuse category "
        "(SEAT_BLOCKING/CANCEL_REBOOK/PHANTOM_BOOKING/NAME_CHANGE/DUPLICATE_PNR)\n"
        "2. SEVERITY: Critical/High/Medium/Low\n"
        "3. EVIDENCE: 2-3 bullet points of key evidence\n"
        "4. RECOMMENDED ACTION: What should happen (suspend agent / IATA report / "
        "monitor / cancel PNR / none)\n"
        "5. SERVICENOW TEAM: Which team should handle this:\n"
        f"   - abuse_score >= {ABUSE_SCORE_CRITICAL} or SEAT_BLOCK or AGENT_SUSPENDED "
        "→ 'Fraud & Revenue Integrity'\n"
        "   - CANCEL_REBOOK or PHANTOM → 'Revenue Management'\n"
        "   - NAME_CHANGE → 'Ticketing Operations'\n"
        f"   - score < {ABUSE_SCORE_MEDIUM} → 'General Support'\n"
        "Return as structured text with these exact headers."
    )

    try:
        llm = AzureChatOpenAI(azure_deployment=AZURE_OPENAI_DEPLOYMENT, azure_endpoint=AZURE_OPENAI_ENDPOINT, api_key=AZURE_OPENAI_API_KEY, api_version=AZURE_OPENAI_API_VERSION, temperature=0, max_retries=6)
        response = llm.invoke(prompt)
        llm_output: str = (
            response.content if hasattr(response, "content") else str(response)
        )
    except Exception as exc:
        # Fall back to rule-based determination if LLM fails
        snow_team = _determine_snow_team(abuse_score, abuse_signals)
        severity = (
            "Critical" if abuse_score >= ABUSE_SCORE_CRITICAL
            else "High" if abuse_score >= ABUSE_SCORE_HIGH
            else "Medium" if abuse_score >= ABUSE_SCORE_MEDIUM
            else "Low"
        )
        llm_output = (
            f"ABUSE TYPE: UNKNOWN (LLM call failed: {exc})\n"
            f"SEVERITY: {severity}\n"
            f"EVIDENCE:\n• Abuse score: {abuse_score}/100\n• Signals: {abuse_signals}\n"
            f"RECOMMENDED ACTION: Manual review required\n"
            f"SERVICENOW TEAM: {snow_team}"
        )

    return f"BOOKING: {booking_ref} | SCORE: {abuse_score}/100\n\n{llm_output}"


analyse_abuse_signals = StructuredTool.from_function(
    func=_analyse_abuse_signals,
    name="analyse_abuse_signals",
    description=(
        "Classify abuse type, severity, evidence, recommended action, and "
        "ServiceNow assignment group for a booking using LLM analysis of the "
        "abuse_signals string and numeric abuse_score."
    ),
    args_schema=AnalyseSignalsInput,
)
