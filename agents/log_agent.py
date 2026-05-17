"""
agents/log_agent.py

Standalone agent specialised in Amadeus GDS log analysis.
Uses search_amadeus_logs as its only tool.
Built with the LangChain 1.x create_agent API (LangGraph-backed).
"""

from langchain.agents import create_agent
from langchain_openai import AzureChatOpenAI
from langgraph.graph.state import CompiledStateGraph as CompiledGraph

from config import AZURE_OPENAI_API_KEY, AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_VERSION, AZURE_OPENAI_DEPLOYMENT
from tools.log_tools import search_amadeus_logs


# ─── System Prompt ────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = (
    "You are an Amadeus GDS log analysis specialist for flight booking abuse detection.\n"
    "When given a PNR or agent ID:\n"
    "1. Search logs for all matching entries\n"
    "2. Prioritise WARN and ERROR level entries\n"
    "3. Identify AbuseDetection subsystem flags\n"
    "4. Extract: abuse type, affected routes, seats blocked, revenue at risk\n"
    "5. Return a concise structured report. If no abuse found, state clearly."
)


# ─── Agent graph (stateless — no checkpointer) ────────────────────────────────

log_agent_executor: CompiledGraph = create_agent(
    model=AzureChatOpenAI(azure_deployment=AZURE_OPENAI_DEPLOYMENT, azure_endpoint=AZURE_OPENAI_ENDPOINT, api_key=AZURE_OPENAI_API_KEY, api_version=AZURE_OPENAI_API_VERSION, temperature=0, max_retries=6),
    tools=[search_amadeus_logs],
    system_prompt=_SYSTEM_PROMPT,
    debug=False,
)
"""Compiled agent graph for Amadeus GDS log analysis."""
