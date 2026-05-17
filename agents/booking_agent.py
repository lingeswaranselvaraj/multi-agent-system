"""
agents/booking_agent.py

Standalone agent specialised in booking API fraud signal analysis.
Uses get_booking_api_details and analyse_abuse_signals as tools.
Built with the LangChain 1.x create_agent API (LangGraph-backed).
"""

from langchain.agents import create_agent
from langchain_openai import AzureChatOpenAI
from langgraph.graph.state import CompiledStateGraph as CompiledGraph

from config import AZURE_OPENAI_API_KEY, AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_VERSION, AZURE_OPENAI_DEPLOYMENT
from tools.booking_tools import analyse_abuse_signals, get_booking_api_details


# ─── System Prompt ────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = (
    "You are a flight booking fraud API analyst.\n"
    "When given a booking reference:\n"
    "1. Retrieve full booking API details including abuse_score and abuse_signals\n"
    "2. Run signal analysis to classify the abuse type and severity\n"
    "3. Return: abuse score, classified type, recommended action, assigned team\n"
    "If booking not found or API error, state clearly."
)


# ─── Agent graph (stateless — no checkpointer) ────────────────────────────────

booking_agent_executor: CompiledGraph = create_agent(
    model=AzureChatOpenAI(azure_deployment=AZURE_OPENAI_DEPLOYMENT, azure_endpoint=AZURE_OPENAI_ENDPOINT, api_key=AZURE_OPENAI_API_KEY, api_version=AZURE_OPENAI_API_VERSION, temperature=0, max_retries=6),
    tools=[get_booking_api_details, analyse_abuse_signals],
    system_prompt=_SYSTEM_PROMPT,
    debug=False,
)
"""Compiled agent graph for booking API retrieval and abuse signal analysis."""
