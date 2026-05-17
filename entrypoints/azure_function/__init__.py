"""
entrypoints/azure_function/__init__.py

Azure Function HTTP trigger entry point.

Handles both GET (health check) and POST (/process-request) requests.
Calls the orchestrator Python API directly — no internal HTTP round-trip.
"""

import json
import logging
import os
import re
import sys
import time
import uuid

import azure.functions as func

# Ensure the project root is on the Python path when running inside Azure Functions
_HERE = os.path.dirname(os.path.abspath(__file__))
_PROJECT_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from agents.orchestrator import invoke_orchestrator  # noqa: E402
from memory.shared_state import get_memory  # noqa: E402
from config import LOG_FILE_PATH, EXCEL_BOOKINGS_PATH, EXCEL_API_PATH  # noqa: E402

_logger = logging.getLogger("AbuseDetectionFunction")

_INCIDENT_RE = re.compile(r"INC\d{7,10}", re.IGNORECASE)
_PRIORITY_RE = re.compile(r"\b(1-Critical|2-High|3-Medium|4-Low)\b", re.IGNORECASE)
_TEAM_RE = re.compile(
    r"(Fraud & Revenue Integrity|Revenue Management|Ticketing Operations|General Support)",
    re.IGNORECASE,
)


def _extract(pattern: re.Pattern, text: str):
    """Return the first regex match or None."""
    m = pattern.search(text)
    return m.group(0) if m else None


def main(req: func.HttpRequest) -> func.HttpResponse:
    """
    Azure Function entry point.

    GET  → returns health JSON (mirrors /health endpoint)
    POST → runs the full orchestrated abuse investigation and returns JSON result
    """
    method = req.method.upper()

    # ── GET: health check ──────────────────────────────────────────────────────
    if method == "GET":
        health = {
            "status": "ok",
            "agents": ["orchestrator", "log", "excel", "booking"],
            "log_file_exists": os.path.isfile(LOG_FILE_PATH),
            "excel_files_exist": (
                os.path.isfile(EXCEL_BOOKINGS_PATH) and os.path.isfile(EXCEL_API_PATH)
            ),
        }
        return func.HttpResponse(
            body=json.dumps(health),
            status_code=200,
            mimetype="application/json",
        )

    # ── POST: run investigation ────────────────────────────────────────────────
    if method == "POST":
        try:
            body = req.get_json()
        except ValueError:
            return func.HttpResponse(
                body=json.dumps({"error": "Invalid JSON body"}),
                status_code=400,
                mimetype="application/json",
            )

        record_id: str = body.get("record_id", "")
        description: str = body.get("description", "")
        source: str = body.get("source", "azure_function")
        conv_id: str = body.get("conversation_id") or str(uuid.uuid4())

        if not record_id:
            return func.HttpResponse(
                body=json.dumps({"error": "record_id is required"}),
                status_code=400,
                mimetype="application/json",
            )

        thread_id = get_memory(conv_id)
        orchestrator_input = (
            f"Investigate booking abuse for PNR {record_id}. "
            f"Issue description: {description}. Source: {source}."
        )

        start_ms = int(time.time() * 1000)
        try:
            result = invoke_orchestrator(orchestrator_input, thread_id=thread_id)
        except Exception as exc:
            _logger.error("Orchestrator failed: %s", exc)
            return func.HttpResponse(
                body=json.dumps({"error": f"Orchestrator error: {exc}"}),
                status_code=500,
                mimetype="application/json",
            )

        end_ms = int(time.time() * 1000)
        full_output: str = result.get("output", "")

        response_body = {
            "conversation_id": conv_id,
            "incident_number": _extract(_INCIDENT_RE, full_output),
            "priority": _extract(_PRIORITY_RE, full_output),
            "assignment_group": _extract(_TEAM_RE, full_output),
            "full_summary": full_output,
            "duration_ms": end_ms - start_ms,
        }

        return func.HttpResponse(
            body=json.dumps(response_body),
            status_code=200,
            mimetype="application/json",
        )

    # ── Unsupported method ────────────────────────────────────────────────────
    return func.HttpResponse(
        body=json.dumps({"error": f"Method {method} not allowed"}),
        status_code=405,
        mimetype="application/json",
    )
