"""Environment-configured LangGraph API entrypoint, separate from the runtime library."""
from __future__ import annotations

import os

from game_agents.builder import DEFAULT_MEMORY, create_graph

world_store = None
if os.getenv("GAME_WORLD_STATE_PATH"):
    from game_agents.world_planner import WorldPlannerStore
    world_store = WorldPlannerStore(os.environ["GAME_WORLD_STATE_PATH"], world_id="local-world")

graph = create_graph(mode=os.getenv("GAME_AGENT_MODE", "fixture"), key=os.getenv("OPENROUTER_API_KEY"),
                     model=os.getenv("OPENROUTER_MODEL"), memory_path=os.getenv("GAME_AGENT_MEMORY_PATH", str(DEFAULT_MEMORY)),
                     world_store=world_store)
