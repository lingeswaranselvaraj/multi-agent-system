"""
tools/excel_tools.py

StructuredTools:
  - search_booking_database  — query Sheet "Bookings" in booking_database.xlsx
  - get_agent_profile        — query Sheet "Agent_Registry" + Bookings summary

DataFrame is cached at module level and reloaded only when the file mtime changes.
"""

import os
import re
from typing import Optional

import pandas as pd
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from config import EXCEL_BOOKINGS_PATH


# ─── Module-level cache ───────────────────────────────────────────────────────

_bookings_df: Optional[pd.DataFrame] = None
_agents_df: Optional[pd.DataFrame] = None
_bookings_mtime: float = 0.0


def _get_mtime(path: str) -> float:
    """Return file modification time, or 0 if the file does not exist."""
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def _load_bookings() -> pd.DataFrame:
    """Load and cache the Bookings sheet, refreshing on mtime change."""
    global _bookings_df, _bookings_mtime
    current_mtime = _get_mtime(EXCEL_BOOKINGS_PATH)
    if _bookings_df is None or current_mtime != _bookings_mtime:
        _bookings_df = pd.read_excel(
            EXCEL_BOOKINGS_PATH, sheet_name="Bookings", dtype=str
        ).fillna("")
        _bookings_mtime = current_mtime
    return _bookings_df


def _load_agents() -> pd.DataFrame:
    """Load and cache the Agent_Registry sheet, refreshing on mtime change."""
    global _agents_df, _bookings_mtime
    current_mtime = _get_mtime(EXCEL_BOOKINGS_PATH)
    if _agents_df is None or current_mtime != _bookings_mtime:
        _agents_df = pd.read_excel(
            EXCEL_BOOKINGS_PATH, sheet_name="Agent_Registry", dtype=str
        ).fillna("")
    return _agents_df


# ─── Utility helpers ──────────────────────────────────────────────────────────

def _partial_match(series: pd.Series, value: str) -> pd.Series:
    """Case-insensitive partial match filter for a DataFrame column."""
    return series.str.lower().str.contains(value.lower(), na=False, regex=False)


def _df_to_markdown(df: pd.DataFrame) -> str:
    """Render a DataFrame as a Markdown table string."""
    if df.empty:
        return "*(no results)*"
    header = "| " + " | ".join(df.columns) + " |"
    separator = "| " + " | ".join(["---"] * len(df.columns)) + " |"
    rows = [
        "| " + " | ".join(str(v) for v in row) + " |"
        for row in df.itertuples(index=False)
    ]
    return "\n".join([header, separator] + rows)


def _resolve_chain(df: pd.DataFrame, start_pnr: str, hops: int = 3) -> list[dict]:
    """
    Follow the rebooked_pnr column recursively up to `hops` levels.
    Returns a list of dicts with pnr and fare_amount for each link.
    """
    chain: list[dict] = []
    current = start_pnr
    for _ in range(hops):
        row = df[df["pnr"].str.upper() == current.upper()]
        if row.empty:
            break
        r = row.iloc[0]
        chain.append({"pnr": r.get("pnr", current), "fare_amount": r.get("fare_amount", "")})
        next_pnr = r.get("rebooked_pnr", "")
        if not next_pnr or next_pnr.strip() == "":
            break
        current = next_pnr.strip()
    return chain


# ─── search_booking_database ──────────────────────────────────────────────────

class SearchBookingInput(BaseModel):
    """Input schema for search_booking_database."""

    pnr: Optional[str] = Field(None, description="PNR reference, e.g. 'ABC123'")
    agent_id: Optional[str] = Field(None, description="Agent ID, e.g. 'AGT-UK-0099'")
    passenger_name: Optional[str] = Field(
        None, description="Partial passenger name match"
    )
    abuse_flag: Optional[str] = Field(
        None, description="'Y' or 'N' — filter by abuse_flag column"
    )
    status: Optional[str] = Field(
        None, description="Booking status: 'TICKETED', 'CANCELLED', 'ON_HOLD'"
    )
    route: Optional[str] = Field(
        None, description="Partial route match, e.g. 'LHR-JFK'"
    )


def _search_booking_database(
    pnr: Optional[str] = None,
    agent_id: Optional[str] = None,
    passenger_name: Optional[str] = None,
    abuse_flag: Optional[str] = None,
    status: Optional[str] = None,
    route: Optional[str] = None,
) -> str:
    """
    Search Sheet "Bookings" in booking_database.xlsx with optional filters.

    Returns up to 10 results as a Markdown table plus a CHAIN ANALYSIS section
    if the PNR has a cancel-rebook chain (rebooked_pnr column populated).
    """
    try:
        df = _load_bookings()
    except FileNotFoundError:
        return f"ERROR: Excel file not found at {EXCEL_BOOKINGS_PATH}"
    except Exception as exc:
        return f"ERROR: Could not load booking database — {exc}"

    mask = pd.Series([True] * len(df), index=df.index)

    if pnr:
        mask &= _partial_match(df["pnr"], pnr)
    if agent_id:
        mask &= _partial_match(df["agent_id"], agent_id)
    if passenger_name:
        mask &= _partial_match(df["passenger_name"], passenger_name)
    if abuse_flag:
        mask &= df["abuse_flag"].str.upper() == abuse_flag.upper()
    if status:
        mask &= _partial_match(df["status"], status)
    if route:
        mask &= _partial_match(df["route"], route)

    results = df[mask].head(10)

    output = _df_to_markdown(results)

    # ── PNR chain analysis ─────────────────────────────────────────────────────
    if pnr:
        full_df = _load_bookings()
        chain = _resolve_chain(full_df, pnr)
        if len(chain) > 1:
            chain_parts: list[str] = []
            for link in chain:
                fare = link["fare_amount"]
                chain_parts.append(f"{link['pnr']} ({fare})")
            chain_str = " → ".join(chain_parts)

            # compute fare difference between first and last hop
            try:
                first_fare = float(re.sub(r"[^\d.]", "", chain[0]["fare_amount"]))
                last_fare = float(re.sub(r"[^\d.]", "", chain[-1]["fare_amount"]))
                fare_diff = first_fare - last_fare
                currency_match = re.search(r"[A-Z]{3}", chain[0]["fare_amount"])
                currency = currency_match.group(0) if currency_match else ""
                diff_str = f"Fare saved: {currency} {fare_diff:,.0f}"
            except (ValueError, TypeError):
                diff_str = "Fare difference: N/A"

            output += f"\n\nCHAIN ANALYSIS\nPNR chain: {chain_str} | {diff_str}"

    if results.empty:
        return "No booking records found matching the supplied criteria."

    return output


search_booking_database = StructuredTool.from_function(
    func=_search_booking_database,
    name="search_booking_database",
    description=(
        "Search the booking database (Sheet 'Bookings') by PNR, agent_id, "
        "passenger_name, abuse_flag, status, or route. Returns up to 10 results "
        "as a Markdown table plus a CHAIN ANALYSIS section when a cancel-rebook "
        "chain is found."
    ),
    args_schema=SearchBookingInput,
)


# ─── get_agent_profile ────────────────────────────────────────────────────────

class AgentProfileInput(BaseModel):
    """Input schema for get_agent_profile."""

    agent_id: str = Field(..., description="Agent ID to look up, e.g. 'AGT-UK-0099'")


def _get_agent_profile(agent_id: str) -> str:
    """
    Retrieve a full agent profile from Sheet "Agent_Registry" together with a
    PNR summary from Sheet "Bookings" grouped by abuse_flag and status.

    Returns a formatted string with risk level, abuse count, escalation status,
    and a PNR count breakdown.
    """
    try:
        agents_df = _load_agents()
        bookings_df = _load_bookings()
    except FileNotFoundError:
        return f"ERROR: Excel file not found at {EXCEL_BOOKINGS_PATH}"
    except Exception as exc:
        return f"ERROR: Could not load agent registry — {exc}"

    agent_rows = agents_df[
        agents_df["agent_id"].str.upper() == agent_id.strip().upper()
    ]

    if agent_rows.empty:
        return f"Agent '{agent_id}' not found in Agent_Registry."

    a = agent_rows.iloc[0]

    # ── PNR summary from Bookings ──────────────────────────────────────────────
    agent_bookings = bookings_df[
        bookings_df["agent_id"].str.upper() == agent_id.strip().upper()
    ]
    total_pnrs = len(agent_bookings)
    abusive = len(agent_bookings[agent_bookings["abuse_flag"].str.upper() == "Y"])
    ticketed = len(agent_bookings[_partial_match(agent_bookings["status"], "TICKETED")])
    on_hold = len(agent_bookings[_partial_match(agent_bookings["status"], "ON_HOLD")])
    cancelled = len(agent_bookings[_partial_match(agent_bookings["status"], "CANCELLED")])

    profile = (
        f"AGENT: {a.get('agent_id', '')} | "
        f"Name: {a.get('agent_name', 'N/A')} | "
        f"Status: {a.get('status', 'N/A')} | "
        f"Risk: {a.get('risk_level', 'N/A')}\n"
        f"Office: {a.get('office_id', 'N/A')} | "
        f"City: {a.get('city', 'N/A')} | "
        f"Country: {a.get('country', 'N/A')}\n"
        f"Abuse count: {a.get('abuse_count', '0')} | "
        f"Escalation: {a.get('escalation_status', 'NONE')}\n"
        f"PNR summary: Total={total_pnrs} Abusive={abusive} "
        f"Ticketed={ticketed} OnHold={on_hold} Cancelled={cancelled}"
    )
    return profile


get_agent_profile = StructuredTool.from_function(
    func=_get_agent_profile,
    name="get_agent_profile",
    description=(
        "Retrieve a complete agent profile from the Agent_Registry sheet, "
        "including risk_level, abuse_count, and escalation_status, plus a "
        "PNR count summary from the Bookings sheet grouped by abuse flag and status."
    ),
    args_schema=AgentProfileInput,
)
