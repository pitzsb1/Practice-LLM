"""Checkpoint-safe execution state. Article and evidence payloads live in the run workspace."""
from typing import TypedDict


class AgentState(TypedDict, total=False):
    run_id: str
    thread_id: str
    execution_mode: str
    started_at: str
    completed_at: str
    current_node: str
    execution_status: str
    selected_event_id: str
    generation_level: int
    search_round: int
    max_search_rounds: int
    generation_retry_count: int
    max_generation_retries: int
    api_usage: dict
    api_budget: dict
    permission_status: dict
    warnings: list
    errors: list
    node_execution_history: list
    decision_history: list
    record_counts: dict
    locator_status: str
    next_node: str
