"""
agents/orchestrator.py

Central orchestrator — Agent 0.

Wraps the three specialist agent graphs as StructuredTools and follows the
5-step INVESTIGATION PROTOCOL before creating a ServiceNow incident.

Memory: MemorySaver checkpointer with per-conversation thread_id.
Built with the LangChain 1.x create_agent API (LangGraph-backed).
"""

import time
import uuid
from typing import Optional

from langchain.agents import create_agent
from langchain_core.tools import StructuredTool
from langchain_openai import AzureChatOpenAI
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph.state import CompiledStateGraph as CompiledGraph
from pydantic import BaseModel, Field

from config import AZURE_OPENAI_API_KEY, AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_VERSION, AZURE_OPENAI_DEPLOYMENT
from tools.servicenow_tools import create_snow_incident

# Import sub-agent graphs
from agents.log_agent import log_agent_executor
from agents.excel_agent import excel_agent_executor
from agents.booking_agent import booking_agent_executor

# Flow event bus — imported lazily to avoid circular imports at module load
from memory.flow_events import flow_bus, current_run_id


# ─── Module-level MemorySaver (shared across all conversations) ───────────────

_memory = MemorySaver()


# ─── Helper: extract text output from a LangChain 1.x agent result ───────────

def _extract_output(result: dict) -> str:
    """
    Extract the final text response from a create_agent invocation result.

    The result dict contains a 'messages' list; the last AIMessage holds the
    final response.
    """
    messages = result.get("messages", [])
    if messages:
        last = messages[-1]
        if hasattr(last, "content"):
            return str(last.content)
    return str(result)


# ─── Sub-agent input schemas ──────────────────────────────────────────────────

class LogAgentInput(BaseModel):
    """Input for the log_analysis_agent tool."""

    pnr: str = Field(..., description="PNR to search for in logs")
    agent_id: Optional[str] = Field(
        None, description="Optional agent ID to narrow the log search"
    )


class DatabaseAgentInput(BaseModel):
    """Input for the booking_database_agent tool."""

    pnr: str = Field(..., description="PNR to look up in the booking database")
    agent_id: Optional[str] = Field(
        None, description="Optional agent ID to retrieve agent profile"
    )


class BookingApiAgentInput(BaseModel):
    """Input for the booking_api_agent tool."""

    booking_ref: str = Field(
        ..., description="Booking reference / PNR for the live API lookup"
    )


# ─── Sub-agent wrapper functions ──────────────────────────────────────────────

def _run_log_agent(pnr: str, agent_id: Optional[str] = None) -> str:
    """Invoke the log analysis agent and return its output as a string."""
    run_id = current_run_id.get()
    query = f"Analyse logs for PNR {pnr}"
    if agent_id:
        query += f" and agent {agent_id}"
    t0 = time.time()
    if run_id:
        flow_bus.emit(run_id, "agent_start", "log_agent", pnr=pnr,
                      message=f"Searching logs for PNR {pnr}")
    try:
        result = log_agent_executor.invoke(
            {"messages": [{"role": "user", "content": query}]}
        )
        output = _extract_output(result)
        if run_id:
            flow_bus.emit(run_id, "agent_end", "log_agent", pnr=pnr,
                          message=output[:300], status="success",
                          duration_ms=int((time.time() - t0) * 1000))
        return output
    except Exception as exc:
        if run_id:
            flow_bus.emit(run_id, "agent_end", "log_agent", pnr=pnr,
                          message=str(exc), status="error",
                          duration_ms=int((time.time() - t0) * 1000))
        return f"LOG AGENT ERROR: {exc}"


def _run_database_agent(pnr: str, agent_id: Optional[str] = None) -> str:
    """Invoke the booking database agent and return its output as a string."""
    run_id = current_run_id.get()
    query = f"Look up booking database for PNR {pnr}"
    if agent_id:
        query += f" and get agent profile for {agent_id}"
    t0 = time.time()
    if run_id:
        flow_bus.emit(run_id, "agent_start", "excel_agent", pnr=pnr,
                      message=f"Querying booking database for PNR {pnr}")
    try:
        result = excel_agent_executor.invoke(
            {"messages": [{"role": "user", "content": query}]}
        )
        output = _extract_output(result)
        if run_id:
            flow_bus.emit(run_id, "agent_end", "excel_agent", pnr=pnr,
                          message=output[:300], status="success",
                          duration_ms=int((time.time() - t0) * 1000))
        return output
    except Exception as exc:
        if run_id:
            flow_bus.emit(run_id, "agent_end", "excel_agent", pnr=pnr,
                          message=str(exc), status="error",
                          duration_ms=int((time.time() - t0) * 1000))
        return f"DATABASE AGENT ERROR: {exc}"


def _run_booking_api_agent(booking_ref: str) -> str:
    """Invoke the booking API agent and return its output as a string."""
    run_id = current_run_id.get()
    query = f"Get booking API details and analyse abuse signals for {booking_ref}"
    t0 = time.time()
    if run_id:
        flow_bus.emit(run_id, "agent_start", "booking_agent", pnr=booking_ref,
                      message=f"Fetching live booking API signals for {booking_ref}")
    try:
        result = booking_agent_executor.invoke(
            {"messages": [{"role": "user", "content": query}]}
        )
        output = _extract_output(result)
        if run_id:
            flow_bus.emit(run_id, "agent_end", "booking_agent", pnr=booking_ref,
                          message=output[:300], status="success",
                          duration_ms=int((time.time() - t0) * 1000))
        return output
    except Exception as exc:
        if run_id:
            flow_bus.emit(run_id, "agent_end", "booking_agent", pnr=booking_ref,
                          message=str(exc), status="error",
                          duration_ms=int((time.time() - t0) * 1000))
        return f"BOOKING API AGENT ERROR: {exc}"


# ─── Sub-agents as StructuredTools ────────────────────────────────────────────

log_analysis_tool = StructuredTool.from_function(
    func=_run_log_agent,
    name="log_analysis_agent",
    description=(
        "Searches Amadeus GDS application logs for a PNR or agent ID. "
        "Returns abuse flags, severity breakdown, revenue at risk, and a "
        "log summary. Use for: log-level evidence."
    ),
    args_schema=LogAgentInput,
)

database_agent_tool = StructuredTool.from_function(
    func=_run_database_agent,
    name="booking_database_agent",
    description=(
        "Searches the booking database and agent registry. Returns PNR details, "
        "agent abuse history, risk level, and cancel-rebook chains. "
        "Use for: structured booking data."
    ),
    args_schema=DatabaseAgentInput,
)

booking_api_tool = StructuredTool.from_function(
    func=_run_booking_api_agent,
    name="booking_api_agent",
    description=(
        "Retrieves live booking API data including abuse score, IP address, "
        "device fingerprint, and performs signal analysis to classify the abuse "
        "type, severity, and recommended action. Use for: real-time fraud signals."
    ),
    args_schema=BookingApiAgentInput,
)

_orchestrator_tools = [
    log_analysis_tool,
    database_agent_tool,
    booking_api_tool,
    create_snow_incident,
]


# ─── Orchestrator System Prompt ───────────────────────────────────────────────

_ORCHESTRATOR_SYSTEM = """You are the central abuse detection orchestrator for an \
Amadeus GDS flight booking system. Your job is to investigate suspected booking \
abuse and create a ServiceNow incident.

INVESTIGATION PROTOCOL — follow in this order:
Step 1: Run log_analysis_agent to find log-level evidence for the PNR/agent
Step 2: Run booking_database_agent to get structured booking and agent history
Step 3: Run booking_api_agent to get abuse score and signal analysis
Step 4: Synthesise all three reports. Determine:
  - Confirmed abuse type (use the definitions provided)
  - Priority:
      abuse_score >= 80 OR ERROR in logs OR agent SUSPENDED → 1-Critical
      abuse_score >= 60 OR multiple WARN flags             → 2-High
      abuse_score >= 30 OR single WARN flag                → 3-Medium
      no flags                                             → 4-Low
  - Assignment group (from booking_api_agent analysis)
Step 5: Call create_snow_incident with the full synthesised description.

The description field must include:
  - PNR(s) affected
  - Agent ID, name, and current status
  - Abuse type and evidence summary from all three agents
  - Revenue at risk
  - Recommended action

Never create an incident without first running all three investigation agents.
Never fabricate data — only use what the agents return."""


# ─── Orchestrator factory ─────────────────────────────────────────────────────

def build_orchestrator(thread_id: Optional[str] = None) -> tuple[CompiledGraph, str]:
    """
    Build the orchestrator agent graph.

    The module-level MemorySaver persists conversation history keyed by
    thread_id.  A new thread_id is generated when none is supplied.

    Args:
        thread_id: Unique string for conversation continuity.  When None, a
                   new UUID is generated (stateless single-turn invocation).

    Returns:
        (CompiledGraph, thread_id) — the graph and the thread ID to use in
        config when calling graph.invoke() or graph.ainvoke().
    """
    tid = thread_id or str(uuid.uuid4())
    graph = create_agent(
        model=AzureChatOpenAI(azure_deployment=AZURE_OPENAI_DEPLOYMENT, azure_endpoint=AZURE_OPENAI_ENDPOINT, api_key=AZURE_OPENAI_API_KEY, api_version=AZURE_OPENAI_API_VERSION, temperature=0, max_retries=6),
        tools=_orchestrator_tools,
        system_prompt=_ORCHESTRATOR_SYSTEM,
        checkpointer=_memory,
        debug=False,
    )
    return graph, tid


def invoke_orchestrator(input_text: str, thread_id: Optional[str] = None) -> dict:
    """
    Convenience wrapper: build the orchestrator, invoke it, return the result.

    Args:
        input_text: The investigation request string.
        thread_id:  Optional conversation ID for memory continuity.

    Returns:
        dict with keys: 'output' (str), 'thread_id' (str)
    """
    graph, tid = build_orchestrator(thread_id=thread_id)
    config = {"configurable": {"thread_id": tid}}
    result = graph.invoke(
        {"messages": [{"role": "user", "content": input_text}]},
        config=config,
    )
    messages = result.get("messages", [])
    output = messages[-1].content if messages and hasattr(messages[-1], "content") else str(result)
    return {"output": output, "thread_id": tid}


async def ainvoke_orchestrator(input_text: str, thread_id: Optional[str] = None) -> dict:
    """
    Async convenience wrapper for the orchestrator.

    Args:
        input_text: The investigation request string.
        thread_id:  Optional conversation ID for memory continuity.

    Returns:
        dict with keys: 'output' (str), 'thread_id' (str)
    """
    graph, tid = build_orchestrator(thread_id=thread_id)
    config = {"configurable": {"thread_id": tid}}
    result = await graph.ainvoke(
        {"messages": [{"role": "user", "content": input_text}]},
        config=config,
    )
    messages = result.get("messages", [])
    output = messages[-1].content if messages and hasattr(messages[-1], "content") else str(result)
    return {"output": output, "thread_id": tid}


# Module-level shorthand for direct imports
orchestrator_executor = build_orchestrator
