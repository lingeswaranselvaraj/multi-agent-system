"""
tools/log_tools.py

StructuredTool: search_amadeus_logs
Parses the Amadeus GDS application log file and returns structured abuse evidence.

Log line format:
  YYYY-MM-DD HH:MM:SS LEVEL [Subsystem] message | key=value key=value ...
"""

import re
from datetime import datetime, timedelta
from typing import Optional

from langchain_core.tools import StructuredTool
from langchain_openai import AzureChatOpenAI
from pydantic import BaseModel, Field

from config import LOG_FILE_PATH, AZURE_OPENAI_API_KEY, AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_VERSION, AZURE_OPENAI_DEPLOYMENT


# ─── Input Schema ─────────────────────────────────────────────────────────────

class SearchLogsInput(BaseModel):
    """Input schema for search_amadeus_logs tool."""

    pnr: str = Field(..., description="PNR reference to search for, e.g. 'DEF456'")
    agent_id: Optional[str] = Field(
        None, description="Agent ID filter, e.g. 'AGT-UK-0099'"
    )
    severity: Optional[str] = Field(
        None, description="Severity filter: 'INFO', 'WARN', or 'ERROR'"
    )
    subsystem: Optional[str] = Field(
        None,
        description="Subsystem filter: 'AbuseDetection', 'PNR', 'Ticketing', etc.",
    )
    last_n_hours: Optional[int] = Field(
        None, description="Restrict to log lines within the last N hours"
    )


# ─── Regex helpers ────────────────────────────────────────────────────────────

_LOG_LINE_RE = re.compile(
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s+"
    r"(?P<severity>INFO|WARN|ERROR)\s+"
    r"\[(?P<subsystem>[^\]]+)\]\s+(?P<rest>.*)$"
)
_KV_RE = re.compile(r"(\w+)=([^\s|]+)")


def _extract_kv(line: str) -> dict:
    """Extract key=value pairs from a log line into a dict."""
    return dict(_KV_RE.findall(line))


def _parse_timestamp(ts: str) -> Optional[datetime]:
    """Parse a log timestamp string into a datetime object."""
    try:
        return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


# ─── Core function ────────────────────────────────────────────────────────────

def _search_amadeus_logs(
    pnr: str,
    agent_id: Optional[str] = None,
    severity: Optional[str] = None,
    subsystem: Optional[str] = None,
    last_n_hours: Optional[int] = None,
) -> str:
    """
    Search the Amadeus GDS log file for entries matching the supplied criteria.

    Returns a structured string summarising matched lines, severity breakdown,
    abuse flags found, revenue at risk, and either raw lines or an LLM summary.
    """
    try:
        with open(LOG_FILE_PATH, "r", encoding="utf-8") as fh:
            raw_lines = fh.readlines()
    except FileNotFoundError:
        return f"ERROR: Log file not found at {LOG_FILE_PATH}"
    except OSError as exc:
        return f"ERROR: Could not read log file — {exc}"

    # ── Step 1: filter by PNR ─────────────────────────────────────────────────
    matched: list[str] = [line.strip() for line in raw_lines if pnr in line]

    # ── Step 2: optional filters ──────────────────────────────────────────────
    if agent_id:
        matched = [l for l in matched if agent_id in l]

    if severity:
        matched = [l for l in matched if f" {severity.upper()} " in l or l.startswith(f"{severity.upper()} ")]

    if subsystem:
        matched = [l for l in matched if f"[{subsystem}]" in l]

    if last_n_hours is not None:
        cutoff = datetime.now() - timedelta(hours=last_n_hours)
        filtered = []
        for line in matched:
            m = _LOG_LINE_RE.match(line)
            if m:
                ts = _parse_timestamp(m.group("timestamp"))
                if ts and ts >= cutoff:
                    filtered.append(line)
            # lines that don't parse are kept to avoid silent data loss
        matched = filtered

    # ── Step 3: build severity breakdown ─────────────────────────────────────
    sev_counts: dict[str, int] = {"INFO": 0, "WARN": 0, "ERROR": 0}
    abuse_types: list[str] = []
    revenue_values: list[str] = []

    for line in matched:
        m = _LOG_LINE_RE.match(line)
        if m:
            sev = m.group("severity")
            if sev in sev_counts:
                sev_counts[sev] += 1
            kv = _extract_kv(line)
            if "abuse_type" in kv:
                abuse_types.append(kv["abuse_type"])
            if "revenue_risk" in kv:
                revenue_values.append(kv["revenue_risk"])

    unique_abuse = list(dict.fromkeys(abuse_types))  # preserve order, dedupe

    # ── Step 4: revenue at risk aggregation ──────────────────────────────────
    numeric_revenues: list[float] = []
    raw_revenue_strs: list[str] = []
    for rv in revenue_values:
        # strip non-numeric chars except dot for summation attempt
        clean = re.sub(r"[^\d.]", "", rv)
        try:
            numeric_revenues.append(float(clean))
        except ValueError:
            raw_revenue_strs.append(rv)

    if numeric_revenues:
        revenue_summary = f"{sum(numeric_revenues):,.0f} ({', '.join(revenue_values)})"
    elif raw_revenue_strs:
        revenue_summary = ", ".join(raw_revenue_strs)
    else:
        revenue_summary = "None detected"

    # ── Step 5: summary / LLM path ────────────────────────────────────────────
    if not matched:
        summary_text = "No log entries found."
    elif len(matched) > 30:
        try:
            llm = AzureChatOpenAI(azure_deployment=AZURE_OPENAI_DEPLOYMENT, azure_endpoint=AZURE_OPENAI_ENDPOINT, api_key=AZURE_OPENAI_API_KEY, api_version=AZURE_OPENAI_API_VERSION, max_tokens=300, temperature=0, max_retries=6)
            joined = "\n".join(matched[:200])  # cap to avoid token overflow
            prompt = (
                "Summarize these Amadeus GDS log entries for abuse detection. "
                "Focus on: abuse type, agents involved, routes, revenue at risk, "
                f"actions taken.\n\n{joined}"
            )
            response = llm.invoke(prompt)
            summary_text = response.content if hasattr(response, "content") else str(response)
        except Exception as exc:
            summary_text = f"[LLM summary failed: {exc}]\n" + "\n".join(matched[:30])
    else:
        summary_text = "\n".join(matched)

    # ── Format output ─────────────────────────────────────────────────────────
    result = (
        f"LINES MATCHED: {len(matched)}\n"
        f"SEVERITY BREAKDOWN: INFO={sev_counts['INFO']} WARN={sev_counts['WARN']} ERROR={sev_counts['ERROR']}\n"
        f"ABUSE FLAGS FOUND: {unique_abuse if unique_abuse else 'None'}\n"
        f"REVENUE AT RISK: {revenue_summary}\n"
        f"SUMMARY:\n{summary_text}"
    )
    return result


# ─── StructuredTool ───────────────────────────────────────────────────────────

search_amadeus_logs = StructuredTool.from_function(
    func=_search_amadeus_logs,
    name="search_amadeus_logs",
    description=(
        "Search the Amadeus GDS application log file for entries matching a PNR "
        "and optional filters (agent_id, severity, subsystem, last_n_hours). "
        "Returns a structured report with line count, severity breakdown, "
        "abuse flags, revenue at risk, and either raw lines or an LLM summary."
    ),
    args_schema=SearchLogsInput,
)
