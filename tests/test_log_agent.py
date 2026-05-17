"""
tests/test_log_agent.py

Unit tests for tools/log_tools.py :: search_amadeus_logs

All external calls (file I/O, OpenAI) are mocked.
"""

import textwrap
from unittest.mock import MagicMock, mock_open, patch

import pytest

# The tool function is accessed directly so we can test the core logic
from tools.log_tools import _search_amadeus_logs


# ─── Sample log data ──────────────────────────────────────────────────────────

_BASE_LOG_LINES = textwrap.dedent(
    """\
    2024-05-01 10:00:00 INFO [AmadeusGDS] Connection established | agent_id=AGT-UK-0099
    2024-05-01 10:01:00 WARN [AbuseDetection] Seat blocking detected | pnr=DEF456 agent_id=AGT-UK-0099 abuse_type=SEAT_BLOCKING seats=8 revenue_risk=GBP14040
    2024-05-01 10:02:00 ERROR [PNR] Multiple seats held without payment | pnr=DEF456 agent_id=AGT-UK-0099 action=ALERT reason=NO_PAYMENT
    2024-05-01 10:03:00 INFO [Ticketing] Ticket issued | pnr=ABC123 passenger=JONES/MARY
    2024-05-01 10:04:00 WARN [AbuseDetection] Repeated hold pattern | pnr=DEF456 agent_id=AGT-UK-0099 abuse_type=SEAT_BLOCKING
    """
)


def _mock_log_open(content: str = _BASE_LOG_LINES):
    """Return a mock_open configured to return `content`."""
    return mock_open(read_data=content)


# ─── test_finds_abuse_pnr ─────────────────────────────────────────────────────

def test_finds_abuse_pnr():
    """search_amadeus_logs for 'DEF456' must report SEAT_BLOCKING in results."""
    with patch("builtins.open", _mock_log_open()):
        result = _search_amadeus_logs(pnr="DEF456")

    assert "SEAT_BLOCKING" in result, f"Expected SEAT_BLOCKING in result:\n{result}"
    assert "LINES MATCHED:" in result
    assert "DEF456" in result or "SEAT_BLOCKING" in result


# ─── test_finds_error_severity ────────────────────────────────────────────────

def test_finds_error_severity():
    """Filtering by severity='ERROR' should return only ERROR lines."""
    with patch("builtins.open", _mock_log_open()):
        result = _search_amadeus_logs(pnr="DEF456", severity="ERROR")

    # Should include the ERROR line
    assert "LINES MATCHED: 1" in result
    assert "ERROR" in result


# ─── test_no_match_returns_clear_message ─────────────────────────────────────

def test_no_match_returns_clear_message():
    """Searching for a PNR not present in logs should return a clear message."""
    with patch("builtins.open", _mock_log_open()):
        result = _search_amadeus_logs(pnr="ZZZ999")

    assert "No log entries found" in result or "LINES MATCHED: 0" in result


# ─── test_llm_summary_triggered_when_over_30_lines ───────────────────────────

def test_llm_summary_triggered_when_over_30_lines():
    """
    When more than 30 lines match, the LLM summariser should be invoked.
    Mock >30 matching lines for PNR 'DEF456'.
    """
    # Build 35 log lines all containing DEF456
    many_lines = "\n".join(
        [
            f"2024-05-01 10:{i:02d}:00 WARN [AbuseDetection] Seat hold | "
            f"pnr=DEF456 agent_id=AGT-UK-0099 abuse_type=SEAT_BLOCKING revenue_risk=100"
            for i in range(35)
        ]
    )

    fake_llm_response = MagicMock()
    fake_llm_response.content = "LLM SUMMARY: Multiple seat blocks detected for DEF456."

    with (
        patch("builtins.open", _mock_log_open(many_lines)),
        patch("tools.log_tools.ChatOpenAI") as mock_llm_cls,
    ):
        mock_instance = MagicMock()
        mock_instance.invoke.return_value = fake_llm_response
        mock_llm_cls.return_value = mock_instance

        result = _search_amadeus_logs(pnr="DEF456")

    # Confirm LLM was called
    mock_instance.invoke.assert_called_once()
    assert "LINES MATCHED: 35" in result
    assert "LLM SUMMARY" in result


# ─── Additional edge cases ────────────────────────────────────────────────────

def test_severity_breakdown_counts_correctly():
    """Severity breakdown must reflect the actual WARN and ERROR counts."""
    with patch("builtins.open", _mock_log_open()):
        result = _search_amadeus_logs(pnr="DEF456")

    # DEF456 lines: 1 WARN, 1 ERROR, 1 WARN → WARN=2, ERROR=1
    assert "WARN=2" in result
    assert "ERROR=1" in result


def test_revenue_at_risk_extracted():
    """Revenue at risk should be extracted from revenue_risk= field."""
    with patch("builtins.open", _mock_log_open()):
        result = _search_amadeus_logs(pnr="DEF456")

    assert "REVENUE AT RISK:" in result
    assert "14040" in result or "GBP" in result


def test_log_file_not_found_returns_error_string():
    """Missing log file should return an error string, not raise an exception."""
    with patch("builtins.open", side_effect=FileNotFoundError("not found")):
        result = _search_amadeus_logs(pnr="DEF456")

    assert result.startswith("ERROR:")
    assert "not found" in result.lower() or "Log file" in result
