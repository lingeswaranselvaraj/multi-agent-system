"""
agents/excel_agent.py

Standalone agent specialised in booking database lookups.
Uses search_booking_database and get_agent_profile as tools.
Built with the LangChain 1.x create_agent API (LangGraph-backed).
"""

from langchain.agents import create_agent
from langchain_openai import AzureChatOpenAI
from langgraph.graph.state import CompiledStateGraph as CompiledGraph

from config import AZURE_OPENAI_API_KEY, AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_VERSION, AZURE_OPENAI_DEPLOYMENT
from tools.excel_tools import get_agent_profile, search_booking_database


# ─── System Prompt ────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = (
    "You are a flight booking database analyst specialising in abuse detection.\n"
    "When given a PNR or agent ID:\n"
    "1. Retrieve the full booking record\n"
    "2. Check the agent's full profile and abuse history\n"
    "3. Identify any PNR chains (cancel-rebook patterns)\n"
    "4. Summarise: booking status, agent risk level, related PNRs, fare differences\n"
    "Return a structured database report."
)


# ─── Agent graph (stateless — no checkpointer) ────────────────────────────────

excel_agent_executor: CompiledGraph = create_agent(
    model=AzureChatOpenAI(azure_deployment=AZURE_OPENAI_DEPLOYMENT, azure_endpoint=AZURE_OPENAI_ENDPOINT, api_key=AZURE_OPENAI_API_KEY, api_version=AZURE_OPENAI_API_VERSION, temperature=0, max_retries=6),
    tools=[search_booking_database, get_agent_profile],
    system_prompt=_SYSTEM_PROMPT,
    debug=False,
)
"""Compiled agent graph for booking database and agent registry lookups."""
