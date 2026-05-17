"""
entrypoints/app.py

FastAPI application exposing:
  POST /process-request   — full orchestrated abuse investigation
  POST /chat              — free-form follow-up to the orchestrator
  GET  /health            — system health check
  GET  /agents/status     — per-agent status information
  GET  /flow/stream       — SSE stream of live agent-flow events
  GET  /flow/runs         — list of past runs for replay
  GET  /flow/runs/{run_id} — all events for a specific run
  GET  /                  — serve the flow-visualizer UI

All route handlers are async.
"""

import asyncio
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, AsyncGenerator, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

# These imports trigger module-level caches and agent initialisation; they are
# intentionally at the top level so startup errors surface immediately.
from agents.orchestrator import ainvoke_orchestrator, build_orchestrator
from memory.shared_state import get_memory, clear_memory
from memory.flow_events import flow_bus, current_run_id
from config import LOG_FILE_PATH, EXCEL_BOOKINGS_PATH, EXCEL_API_PATH

# Resolve UI file path relative to this file's location
_UI_FILE = Path(__file__).parent.parent / "ui" / "index.html"

app = FastAPI(
    title="Flight Booking Abuse Detection API",
    description=(
        "Multi-agent system for detecting and reporting Amadeus GDS booking abuse."
    ),
    version="1.0.0",
)


# ─── In-memory agent status tracker ──────────────────────────────────────────

_agent_status: dict[str, dict[str, Any]] = {
    "orchestrator": {"last_invoked": None, "last_pnr": None, "status": "idle"},
    "log": {"last_invoked": None, "last_pnr": None, "status": "idle"},
    "excel": {"last_invoked": None, "last_pnr": None, "status": "idle"},
    "booking": {"last_invoked": None, "last_pnr": None, "status": "idle"},
}


def _update_status(agent: str, pnr: Optional[str], status: str) -> None:
    """Update the status record for a named agent."""
    _agent_status[agent]["last_invoked"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    _agent_status[agent]["last_pnr"] = pnr
    _agent_status[agent]["status"] = status


# ─── Request / Response Models ────────────────────────────────────────────────

class ProcessRequest(BaseModel):
    """Request body for POST /process-request."""

    record_id: str = Field(..., description="PNR or agent ID to investigate")
    description: str = Field(
        ..., description="Human-readable description of the suspected abuse"
    )
    source: str = Field(
        "chat", description="Origin of the request: 'ms_forms' or 'chat'"
    )
    conversation_id: Optional[str] = Field(
        None, description="Optional conversation ID for memory continuity"
    )


class ProcessResponse(BaseModel):
    """Response body for POST /process-request."""

    conversation_id: str
    incident_number: Optional[str]
    priority: Optional[str]
    assignment_group: Optional[str]
    agent_outputs: dict[str, str]
    full_summary: str
    duration_ms: int


class ChatRequest(BaseModel):
    """Request body for POST /chat."""

    message: str = Field(..., description="Free-form question or follow-up")
    conversation_id: str = Field(
        ..., description="Conversation ID for memory continuity"
    )


class ChatResponse(BaseModel):
    """Response body for POST /chat."""

    response: str
    conversation_id: str


# ─── Helpers ──────────────────────────────────────────────────────────────────

_INCIDENT_RE = re.compile(r"INC\d{7,10}", re.IGNORECASE)
_PRIORITY_RE = re.compile(
    r"\b(1-Critical|2-High|3-Medium|4-Low)\b", re.IGNORECASE
)
_TEAM_RE = re.compile(
    r"(Fraud & Revenue Integrity|Revenue Management|Ticketing Operations|General Support)",
    re.IGNORECASE,
)


def _extract_field(pattern: re.Pattern, text: str) -> Optional[str]:
    """Return the first regex match in text, or None."""
    m = pattern.search(text)
    return m.group(0) if m else None


def _extract_agent_outputs(intermediate_steps: list) -> dict[str, str]:
    """
    Parse intermediate_steps from AgentExecutor to extract per-sub-agent outputs.

    Looks for tool call results keyed by tool name.
    """
    outputs: dict[str, str] = {
        "log_agent": "",
        "excel_agent": "",
        "booking_agent": "",
    }
    tool_map = {
        "log_analysis_agent": "log_agent",
        "booking_database_agent": "excel_agent",
        "booking_api_agent": "booking_agent",
    }
    for step in intermediate_steps:
        # Each step is (AgentAction, tool_output_string)
        if isinstance(step, (list, tuple)) and len(step) == 2:
            action, result = step
            tool_name = getattr(action, "tool", "")
            mapped = tool_map.get(tool_name)
            if mapped:
                outputs[mapped] = str(result)
    return outputs


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.post("/process-request", response_model=ProcessResponse)
async def process_request(req: ProcessRequest) -> ProcessResponse:
    """
    Run a full abuse investigation for the supplied PNR / agent ID.

    1. Generates a conversation_id if not provided.
    2. Builds the orchestrator with per-conversation memory.
    3. Invokes the 5-step investigation protocol.
    4. Extracts incident number, priority, assignment group from the output.
    5. Returns a structured response.
    """
    conv_id = req.conversation_id or str(uuid.uuid4())
    thread_id = get_memory(conv_id)

    orchestrator_input = (
        f"Investigate booking abuse for PNR {req.record_id}. "
        f"Issue description: {req.description}. Source: {req.source}."
    )

    # ── Create a flow-tracking run ────────────────────────────────────────────
    run_id = flow_bus.create_run(pnr=req.record_id)
    token = current_run_id.set(run_id)
    flow_bus.emit(run_id, "run_start", "orchestrator", pnr=req.record_id,
                  message=f"Investigation started for PNR {req.record_id}")

    _update_status("orchestrator", req.record_id, "busy")
    start_ms = int(time.time() * 1000)

    try:
        result = await ainvoke_orchestrator(orchestrator_input, thread_id=thread_id)
    except Exception as exc:
        flow_bus.emit(run_id, "run_error", "orchestrator", pnr=req.record_id,
                      message=str(exc), status="error")
        _update_status("orchestrator", req.record_id, "error")
        current_run_id.reset(token)
        raise HTTPException(status_code=500, detail=f"Orchestrator error: {exc}") from exc
    finally:
        current_run_id.reset(token)

    end_ms = int(time.time() * 1000)
    _update_status("orchestrator", req.record_id, "idle")

    full_output: str = result.get("output", "")

    incident_number = _extract_field(_INCIDENT_RE, full_output)
    priority = _extract_field(_PRIORITY_RE, full_output)
    assignment_group = _extract_field(_TEAM_RE, full_output)

    # Emit ServiceNow step if an incident was created
    if incident_number:
        flow_bus.emit(run_id, "agent_end", "servicenow", pnr=req.record_id,
                      message=f"Incident {incident_number} created ({priority})",
                      status="success")

    flow_bus.emit(run_id, "run_complete", "orchestrator", pnr=req.record_id,
                  message=full_output[:400], status="success",
                  duration_ms=end_ms - start_ms)

    agent_outputs: dict[str, str] = {
        "log_agent": "",
        "excel_agent": "",
        "booking_agent": "",
    }

    return ProcessResponse(
        conversation_id=conv_id,
        incident_number=incident_number,
        priority=priority,
        assignment_group=assignment_group,
        agent_outputs=agent_outputs,
        full_summary=full_output,
        duration_ms=end_ms - start_ms,
    )


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    """
    Send a free-form follow-up message to the orchestrator using existing memory.

    Allows multi-turn investigation continuation from a chat interface.
    """
    thread_id = get_memory(req.conversation_id)

    try:
        result = await ainvoke_orchestrator(req.message, thread_id=thread_id)
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Orchestrator chat error: {exc}"
        ) from exc

    return ChatResponse(
        response=result.get("output", ""),
        conversation_id=req.conversation_id,
    )


@app.get("/health")
async def health() -> dict:
    """
    Return system health including agent availability and file presence checks.
    """
    log_exists = os.path.isfile(LOG_FILE_PATH)
    excel_bookings_exists = os.path.isfile(EXCEL_BOOKINGS_PATH)
    excel_api_exists = os.path.isfile(EXCEL_API_PATH)

    return {
        "status": "ok",
        "agents": ["orchestrator", "log", "excel", "booking"],
        "log_file_exists": log_exists,
        "excel_files_exist": excel_bookings_exists and excel_api_exists,
        "files": {
            "log": LOG_FILE_PATH,
            "log_exists": log_exists,
            "bookings_excel": EXCEL_BOOKINGS_PATH,
            "bookings_exists": excel_bookings_exists,
            "api_excel": EXCEL_API_PATH,
            "api_exists": excel_api_exists,
        },
    }


@app.get("/agents/status")
async def agents_status() -> dict:
    """
    Return the last invocation time, last PNR, and current status for each agent.
    """
    return _agent_status


# ─── Flow visualizer endpoints ────────────────────────────────────────────────

@app.get("/")
async def serve_ui() -> HTMLResponse:
    """Serve the agent-flow visualizer single-page UI."""
    if _UI_FILE.exists():
        return HTMLResponse(content=_UI_FILE.read_text(encoding="utf-8"))
    return HTMLResponse(content="<h2>UI not found. Expected: ui/index.html</h2>", status_code=404)


@app.get("/flow/stream")
async def flow_stream() -> StreamingResponse:
    """
    Server-Sent Events endpoint.  The browser EventSource connects here to
    receive agent-flow events in real time.

    Each SSE message is a JSON-encoded FlowEvent.
    """
    async def _generate() -> AsyncGenerator[str, None]:
        watcher = flow_bus.register_watcher()
        try:
            # Send a heartbeat comment every 15 s to keep the connection alive
            while True:
                # Wait up to 15 s for a new event
                await asyncio.get_event_loop().run_in_executor(
                    None, lambda: watcher.notify.wait(timeout=15)
                )
                events = flow_bus.get_new_events(watcher)
                for ev in events:
                    yield f"data: {json.dumps(ev)}\n\n"
                if not events:
                    yield ": heartbeat\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            flow_bus.unregister_watcher(watcher)

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/flow/runs")
async def list_flow_runs() -> dict:
    """Return a list of all stored runs (newest first) for the replay panel."""
    return {"runs": flow_bus.list_runs()}


@app.get("/flow/runs/{run_id}")
async def get_flow_run(run_id: str) -> dict:
    """Return every event for a specific run (for full replay)."""
    events = flow_bus.get_run_events(run_id)
    if not events:
        raise HTTPException(status_code=404, detail="Run not found")
    return {"run_id": run_id, "events": events}
