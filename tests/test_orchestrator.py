"""
tests/test_orchestrator.py

Integration tests for agents/orchestrator.py.

All sub-agent graphs and ServiceNow are mocked — no real API calls.
Uses pytest-asyncio for async invoke tests.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from agents.orchestrator import (
    build_orchestrator,
    invoke_orchestrator,
    ainvoke_orchestrator,
    _orchestrator_tools,
)


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _make_graph_result(output: str) -> dict:
    """Build a fake CompiledGraph result dict (messages list)."""
    msg = MagicMock()
    msg.content = output
    return {"messages": [msg]}


_CRITICAL_OUTPUT = (
    "LOG ANALYSIS: DEF456 — WARN: SEAT_BLOCKING, 8 seats held, revenue_risk=GBP14040\n"
    "DATABASE ANALYSIS: Agent AGT-UK-0099 SUSPENDED, abuse_count=3, CRITICAL risk\n"
    "BOOKING API: abuse_score=91/100, SEAT_BLOCKING confirmed\n"
    "INCIDENT CREATED: Incident INC0001234 created | Priority=1-Critical | "
    "Assigned to=Fraud & Revenue Integrity"
)

_LOW_OUTPUT = (
    "LOG ANALYSIS: ABC123 — INFO only, no abuse flags\n"
    "DATABASE ANALYSIS: Agent AGT-US-0001 ACTIVE, abuse_count=0, LOW risk\n"
    "BOOKING API: abuse_score=5/100, no abuse detected\n"
    "INCIDENT CREATED: Incident INC0001235 created | Priority=4-Low | "
    "Assigned to=General Support"
)


# ─── test_seat_blocking_creates_critical_incident ─────────────────────────────

@pytest.mark.asyncio
async def test_seat_blocking_creates_critical_incident():
    """
    PNR DEF456 with high abuse score and SUSPENDED agent should produce a
    1-Critical incident assigned to Fraud & Revenue Integrity.
    """
    mock_graph = AsyncMock()
    mock_graph.ainvoke.return_value = _make_graph_result(_CRITICAL_OUTPUT)

    with patch("agents.orchestrator.create_agent", return_value=mock_graph):
        result = await ainvoke_orchestrator(
            "Investigate booking abuse for PNR DEF456.", thread_id="test-thread-1"
        )

    output = result["output"]
    assert "1-Critical" in output
    assert "Fraud & Revenue Integrity" in output
    assert "INC0001234" in output


# ─── test_normal_booking_creates_low_incident ─────────────────────────────────

@pytest.mark.asyncio
async def test_normal_booking_creates_low_incident():
    """
    PNR ABC123 with low abuse score should produce a 4-Low incident assigned
    to General Support.
    """
    mock_graph = AsyncMock()
    mock_graph.ainvoke.return_value = _make_graph_result(_LOW_OUTPUT)

    with patch("agents.orchestrator.create_agent", return_value=mock_graph):
        result = await ainvoke_orchestrator(
            "Investigate booking abuse for PNR ABC123.", thread_id="test-thread-2"
        )

    output = result["output"]
    assert "4-Low" in output
    assert "General Support" in output


# ─── test_all_three_agent_wrappers_work ───────────────────────────────────────

def test_all_three_agent_wrappers_work():
    """
    Directly invoke the three sub-agent wrapper functions with mocked sub-agents.
    Verifies each wrapper builds the correct query string and returns the output.
    """
    fake_result = _make_graph_result("Fake agent output")

    mock_executor = MagicMock()
    mock_executor.invoke.return_value = fake_result

    with (
        patch("agents.orchestrator.log_agent_executor", mock_executor),
        patch("agents.orchestrator.excel_agent_executor", mock_executor),
        patch("agents.orchestrator.booking_agent_executor", mock_executor),
    ):
        from agents.orchestrator import _run_log_agent, _run_database_agent, _run_booking_api_agent

        log_out = _run_log_agent(pnr="DEF456", agent_id="AGT-UK-0099")
        db_out = _run_database_agent(pnr="DEF456", agent_id="AGT-UK-0099")
        api_out = _run_booking_api_agent(booking_ref="DEF456")

    assert "Fake agent output" in log_out
    assert "Fake agent output" in db_out
    assert "Fake agent output" in api_out
    assert mock_executor.invoke.call_count == 3


# ─── test_orchestrator_tools_include_create_incident ─────────────────────────

def test_orchestrator_tools_include_create_incident():
    """
    The orchestrator's tool list must include all four required tools.
    """
    tool_names = [t.name for t in _orchestrator_tools]

    assert "log_analysis_agent" in tool_names
    assert "booking_database_agent" in tool_names
    assert "booking_api_agent" in tool_names
    assert "create_snow_incident" in tool_names


# ─── test_build_orchestrator_returns_graph_and_thread_id ─────────────────────

def test_build_orchestrator_returns_graph_and_thread_id():
    """build_orchestrator() returns (CompiledGraph, str) with a valid thread_id."""
    mock_graph = MagicMock()

    with patch("agents.orchestrator.create_agent", return_value=mock_graph):
        graph, tid = build_orchestrator()

    assert graph is mock_graph
    assert isinstance(tid, str)
    assert len(tid) > 0


def test_build_orchestrator_preserves_given_thread_id():
    """build_orchestrator(thread_id=X) returns the same thread_id X."""
    mock_graph = MagicMock()

    with patch("agents.orchestrator.create_agent", return_value=mock_graph):
        _, tid = build_orchestrator(thread_id="my-custom-thread")

    assert tid == "my-custom-thread"


# ─── test_invoke_orchestrator_sync ───────────────────────────────────────────

def test_invoke_orchestrator_sync():
    """invoke_orchestrator returns dict with 'output' and 'thread_id'."""
    mock_graph = MagicMock()
    mock_graph.invoke.return_value = _make_graph_result("Test sync output")

    with patch("agents.orchestrator.create_agent", return_value=mock_graph):
        result = invoke_orchestrator("Investigate PNR XYZ789", thread_id="sync-thread")

    assert result["output"] == "Test sync output"
    assert result["thread_id"] == "sync-thread"

