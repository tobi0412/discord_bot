"""LangGraph orchestration layer.

Holds the StateGraph nodes/subgraphs (A1–A6), edges, state schema, tools, and
checkpointer/store wiring. May import ``langgraph``/``langchain``; concrete
checkpointer/store construction stays in the composition root (``main``).
"""
