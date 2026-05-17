"""
memory/shared_state.py

Per-conversation thread_id registry.

In LangChain 1.x, conversation memory is managed by the MemorySaver checkpointer
in the orchestrator, keyed by thread_id.  This module provides a lightweight
registry that maps conversation_id → thread_id so the FastAPI layer can maintain
continuity across requests without re-creating the agent graph.

The module-level dict `_thread_store` maps conversation_id strings to their
respective thread_ids.
"""

import uuid

# Module-level store: { conversation_id: thread_id }
_thread_store: dict[str, str] = {}


def get_memory(conversation_id: str) -> str:
    """
    Return the thread_id for the given conversation_id.

    Creates and registers a new thread_id if none exists for this conversation.

    Args:
        conversation_id: Unique string identifier for the conversation.

    Returns:
        thread_id string to pass in config={"configurable": {"thread_id": ...}}
    """
    if conversation_id not in _thread_store:
        _thread_store[conversation_id] = str(uuid.uuid4())
    return _thread_store[conversation_id]


def clear_memory(conversation_id: str) -> None:
    """
    Remove the thread_id mapping for the given conversation_id.

    The MemorySaver in the orchestrator will still hold the historical messages
    for the old thread_id; this simply detaches the conversation from that
    thread so the next call starts a fresh thread.

    Silently does nothing if the conversation_id is not found.

    Args:
        conversation_id: Unique string identifier for the conversation to reset.
    """
    _thread_store.pop(conversation_id, None)

