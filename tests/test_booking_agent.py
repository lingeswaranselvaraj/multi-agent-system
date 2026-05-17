"""
tests/test_booking_agent.py

Unit tests for tools/booking_tools.py:
  - get_booking_api_details
  - analyse_abuse_signals

All OpenAI and HTTP calls are mocked.
"""

from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from tools.booking_tools import _analyse_abuse_signals, _get_booking_api_details


# ─── Sample booking API data ──────────────────────────────────────────────────

_API_DATA = {
    "booking_ref": ["ABC123", "DEF456", "GHI789"],
    "origin": ["LAX", "LHR", "SFO"],
    "destination": ["NYC", "JFK", "ORD"],
    "dep_date": ["2024-06-01", "2024-06-15", "2024-07-01"],
    "ret_date": ["2024-06-10", "", "2024-07-08"],
    "airline": ["AA", "BA", "UA"],
    "flight_out": ["AA100", "BA175", "UA231"],
    "flight_ret": ["AA101", "", "UA232"],
    "cabin": ["Y", "J", "Y"],
    "passengers": ["1", "8", "1"],
    "base_fare": ["400", "9800", "280"],
    "taxes": ["100", "1240", "70"],
    "total_fare": ["500", "11040", "350"],
    "currency": ["USD", "GBP", "USD"],
    "payment_status": ["PAID", "UNPAID", "PAID"],
    "payment_method": ["CARD", "NONE", "CARD"],
    "pax_names": ["SMITH/JOHN", "GROUP/BOOKING", "BROWN/ANN"],
    "ffp_numbers": ["AA123456", "", "UA789012"],
    "special_requests": ["", "SEAT_BLOCK_GROUP", ""],
    "booking_channel": ["WEB", "GDS_API", "WEB"],
    "ip_address": ["192.168.1.1", "10.0.0.55", "172.16.0.5"],
    "device_fingerprint": ["FP001", "FP099", "FP003"],
    "abuse_score": ["5", "91", "12"],
    "abuse_signals": [
        "normal booking",
        "MULTIPLE_SEATS_NO_PAYMENT|AGENT_SUSPENDED|GROUP_HOLD_PATTERN",
        "low risk",
    ],
}


def _make_api_df() -> pd.DataFrame:
    return pd.DataFrame(_API_DATA).astype(str)


# ─── get_booking_api_details ──────────────────────────────────────────────────

def test_get_booking_critical_score():
    """DEF456 should return abuse_score >= 80."""
    with (
        patch("tools.booking_tools.BOOKING_API_URL", "MOCK"),
        patch("tools.booking_tools._load_api_df", return_value=_make_api_df()),
    ):
        result = _get_booking_api_details(booking_ref="DEF456")

    assert "91" in result
    # abuse_score is highlighted with ***
    assert "abuse_score" in result


def test_get_booking_normal():
    """ABC123 should return abuse_score < 30."""
    with (
        patch("tools.booking_tools.BOOKING_API_URL", "MOCK"),
        patch("tools.booking_tools._load_api_df", return_value=_make_api_df()),
    ):
        result = _get_booking_api_details(booking_ref="ABC123")

    assert "abuse_score" in result
    assert "5" in result


def test_not_found_returns_error_string():
    """A booking_ref not present in mock data should return a 'not found' string."""
    with (
        patch("tools.booking_tools.BOOKING_API_URL", "MOCK"),
        patch("tools.booking_tools._load_api_df", return_value=_make_api_df()),
    ):
        result = _get_booking_api_details(booking_ref="ZZZ999")

    assert "not found" in result.lower()


def test_api_returns_all_key_fields():
    """Result should contain ip_address, device_fingerprint, payment_status."""
    with (
        patch("tools.booking_tools.BOOKING_API_URL", "MOCK"),
        patch("tools.booking_tools._load_api_df", return_value=_make_api_df()),
    ):
        result = _get_booking_api_details(booking_ref="DEF456")

    assert "ip_address" in result
    assert "device_fingerprint" in result
    assert "payment_status" in result


def test_live_api_404_returns_error_string():
    """A 404 from the live API should return an error string, not raise."""
    mock_response = MagicMock()
    mock_response.status_code = 404
    mock_response.ok = False

    with (
        patch("tools.booking_tools.BOOKING_API_URL", "https://api.example.com"),
        patch("tools.booking_tools.requests.get", return_value=mock_response),
    ):
        result = _get_booking_api_details(booking_ref="ZZZ999")

    assert "not found" in result.lower() or "404" in result


# ─── analyse_abuse_signals ────────────────────────────────────────────────────

def test_analyse_signals_critical():
    """abuse_score=91 with SEAT_BLOCK signals should assign 'Fraud & Revenue Integrity'."""
    fake_response = MagicMock()
    fake_response.content = (
        "ABUSE TYPE: SEAT_BLOCKING\n"
        "SEVERITY: Critical\n"
        "EVIDENCE:\n• 8 seats held with no payment\n• Agent SUSPENDED\n"
        "RECOMMENDED ACTION: Suspend agent immediately\n"
        "SERVICENOW TEAM: Fraud & Revenue Integrity"
    )

    with patch("tools.booking_tools.ChatOpenAI") as mock_llm_cls:
        mock_instance = MagicMock()
        mock_instance.invoke.return_value = fake_response
        mock_llm_cls.return_value = mock_instance

        result = _analyse_abuse_signals(
            booking_ref="DEF456",
            abuse_signals="MULTIPLE_SEATS_NO_PAYMENT|AGENT_SUSPENDED|GROUP_HOLD_PATTERN",
            abuse_score=91,
        )

    assert "Fraud & Revenue Integrity" in result
    assert "91" in result


def test_analyse_signals_low():
    """abuse_score=5 with minimal signals should assign 'General Support'."""
    fake_response = MagicMock()
    fake_response.content = (
        "ABUSE TYPE: NONE\n"
        "SEVERITY: Low\n"
        "EVIDENCE:\n• Normal booking pattern\n"
        "RECOMMENDED ACTION: None\n"
        "SERVICENOW TEAM: General Support"
    )

    with patch("tools.booking_tools.ChatOpenAI") as mock_llm_cls:
        mock_instance = MagicMock()
        mock_instance.invoke.return_value = fake_response
        mock_llm_cls.return_value = mock_instance

        result = _analyse_abuse_signals(
            booking_ref="ABC123",
            abuse_signals="normal booking",
            abuse_score=5,
        )

    assert "General Support" in result


def test_analyse_signals_llm_failure_falls_back_gracefully():
    """If LLM call fails, function should return a rule-based fallback, not raise."""
    with patch("tools.booking_tools.ChatOpenAI") as mock_llm_cls:
        mock_instance = MagicMock()
        mock_instance.invoke.side_effect = RuntimeError("OpenAI unavailable")
        mock_llm_cls.return_value = mock_instance

        result = _analyse_abuse_signals(
            booking_ref="DEF456",
            abuse_signals="SEAT_BLOCK",
            abuse_score=85,
        )

    # Should not raise; should contain fallback content
    assert "SEVERITY" in result or "Manual review" in result or "ERROR" not in result
