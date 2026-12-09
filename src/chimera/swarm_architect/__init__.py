"""Module 3: Dynamic Swarm Architect (the Meta-Agent).

The Meta-Agent selects and fills a vetted template (free-form generation only
when no template fits, and then only after the human approves the blueprint).
Blueprints compile into LangGraph ``StateGraph``s whose state is checkpointed in
PostgreSQL, so human approvals can pause a run for as long as needed.
"""
