"""MEMORY LEAK SDK: the one import a developer adds to their own LangGraph app.

Example::

    import memoryleak
    from langgraph.graph import StateGraph

    @memoryleak.traced_tool("lookup")
    def lookup(q: str) -> list[str]: ...

    @memoryleak.traced_node("researcher")
    def researcher(state):              # returns a state diff, as usual
        return {"facts": lookup(state["task"])}

    ctx = memoryleak.start_run(run_id, "my-project", input={"state": {"task": "..."}})
    graph.invoke({"task": "..."}, config=memoryleak.trace_config(ctx))
    memoryleak.finish_run(ctx, RunStatus.SUCCEEDED)

Events go to `get_recorder()`. `memoryleak serve`/`mcp` configure it to write to the local
database; elsewhere it defaults to an in-memory recorder.
"""

from observability import (
    finish_run,
    get_recorder,
    note_consumed,
    span,
    start_run,
    trace_config,
    traced_node,
    traced_tool,
)

__all__ = [
    "finish_run",
    "get_recorder",
    "note_consumed",
    "span",
    "start_run",
    "trace_config",
    "traced_node",
    "traced_tool",
]
