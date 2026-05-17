"""
tools/servicenow_tools.py

StructuredTool: create_snow_incident
Creates a ServiceNow incident for a detected flight booking abuse case.

Never raises an exception — all errors are returned as strings.
"""

from typing import Literal

import requests
from requests.auth import HTTPBasicAuth
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from config import SNOW_INSTANCE, SNOW_USER, SNOW_PASSWORD


# ─── Priority mapping ─────────────────────────────────────────────────────────

_PRIORITY_MAP: dict[str, int] = {
    "1-Critical": 1,
    "2-High": 2,
    "3-Medium": 3,
    "4-Low": 4,
}


# ─── Input Schema ─────────────────────────────────────────────────────────────

class CreateIncidentInput(BaseModel):
    """Input schema for create_snow_incident."""

    short_description: str = Field(
        ...,
        max_length=160,
        description="Short description of the incident (max 160 chars)",
    )
    description: str = Field(
        ..., description="Full markdown summary of findings from all agents"
    )
    priority: str = Field(
        ...,
        description="Incident priority: '1-Critical', '2-High', '3-Medium', '4-Low'",
    )
    assignment_group: str = Field(
        ..., description="ServiceNow team name to assign the incident to"
    )
    pnr: str = Field(..., description="Affected PNR reference")
    agent_id: str = Field(..., description="Offending agent ID")
    abuse_type: str = Field(
        ..., description="Abuse category, e.g. 'SEAT_BLOCKING'"
    )
    revenue_at_risk: str = Field(
        ..., description="Revenue at risk string, e.g. 'GBP 14040'"
    )


# ─── Core function ────────────────────────────────────────────────────────────

def _create_snow_incident(
    short_description: str,
    description: str,
    priority: str,
    assignment_group: str,
    pnr: str,
    agent_id: str,
    abuse_type: str,
    revenue_at_risk: str,
) -> str:
    """
    POST a new incident to the ServiceNow REST API.

    Maps the priority label to its integer equivalent and attaches custom fields
    for PNR, agent ID, abuse type, and revenue at risk.

    Returns a single-line confirmation string on success or an error string on
    failure — never raises an exception.
    """
    priority_int = _PRIORITY_MAP.get(priority, 3)

    payload: dict = {
        "short_description": short_description[:160],
        "description": description,
        "priority": priority_int,
        "assignment_group": assignment_group,
        "state": 1,  # 1 = New
        "u_pnr": pnr,
        "u_agent_id": agent_id,
        "u_abuse_type": abuse_type,
        "u_revenue_at_risk": revenue_at_risk,
        "category": "Flight Booking Abuse",
    }

    url = f"{SNOW_INSTANCE.rstrip('/')}/api/now/table/incident"

    try:
        response = requests.post(
            url,
            json=payload,
            auth=HTTPBasicAuth(SNOW_USER, SNOW_PASSWORD),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            timeout=15,
        )
    except requests.exceptions.ConnectionError as exc:
        return f"ERROR: ServiceNow connection failed — {exc}"
    except requests.exceptions.Timeout:
        return "ERROR: ServiceNow API timed out."
    except Exception as exc:
        return f"ERROR: Unexpected error creating ServiceNow incident — {exc}"

    if not response.ok:
        return (
            f"ERROR: ServiceNow returned {response.status_code} — "
            f"{response.text[:300]}"
        )

    try:
        result = response.json().get("result", {})
        number = result.get("number", "UNKNOWN")
        sys_id = result.get("sys_id", "UNKNOWN")
        return (
            f"Incident {number} created | sys_id={sys_id} | "
            f"Priority={priority} | Assigned to={assignment_group}"
        )
    except Exception as exc:
        return f"ERROR: Could not parse ServiceNow response — {exc}"


# ─── StructuredTool ───────────────────────────────────────────────────────────

create_snow_incident = StructuredTool.from_function(
    func=_create_snow_incident,
    name="create_snow_incident",
    description=(
        "Create a ServiceNow incident for a detected flight booking abuse case. "
        "Requires short_description, full description, priority "
        "('1-Critical'/'2-High'/'3-Medium'/'4-Low'), assignment_group, pnr, "
        "agent_id, abuse_type, and revenue_at_risk. Returns incident number and "
        "sys_id on success."
    ),
    args_schema=CreateIncidentInput,
)
