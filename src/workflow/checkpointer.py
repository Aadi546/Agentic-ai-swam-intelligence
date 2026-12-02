"""
State Checkpointer Factory.
Provides in-memory checkpointer for testing and SQLite persistence for production/dashboard.
"""
from langgraph.checkpoint.memory import MemorySaver

def get_checkpointer():
    """Returns an in-memory checkpointer for LangGraph state persistence."""
    return MemorySaver()
