"""The dashboard's Connect page (ADR 0006): how to point an MCP client, the SDK or the CLI at this
install. Never includes the API token: the page is already authenticated, and the token stays in
its file (mode 600)."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from pydantic import BaseModel

from shared.settings import Settings


class McpClientConfig(BaseModel):
    client: str
    config_path_hint: str
    json_config: dict[str, object]


class ConnectInfo(BaseModel):
    version: str
    api_base_url: str
    websocket_url: str
    token_file: str
    memoryleak_home: str
    mcp_command: list[str]
    mcp_clients: list[McpClientConfig]
    mcp_tools: list[str]
    sdk_example: str
    cli_examples: list[str]


MCP_TOOLS = [
    "list_runs",
    "get_run",
    "explain_failure",
    "get_event",
    "get_replay",
    "search_memory",
    "score_run",
    "run_demo",
]


def _executable() -> str:
    found = shutil.which("memoryleak")
    if found:
        return str(Path(found).resolve())
    candidate = Path(sys.executable).with_name("memoryleak.exe" if sys.platform == "win32" else "memoryleak")
    return str(candidate)


def connect_info(settings: Settings, version: str) -> ConnectInfo:
    exe = _executable()
    home = str(settings.MEMORY_LEAK_HOME)
    server = {"command": exe, "args": ["mcp"], "env": {"MEMORY_LEAK_HOME": home}}
    base = f"http://{settings.API_HOST}:{settings.API_PORT}"
    return ConnectInfo(
        version=version,
        api_base_url=f"{base}/api",
        websocket_url=f"ws://{settings.API_HOST}:{settings.API_PORT}/ws/runs/{{run_id}}?token=<token>",
        token_file=str(settings.token_path),
        memoryleak_home=home,
        mcp_command=[exe, "mcp"],
        mcp_clients=[
            McpClientConfig(
                client="Claude Desktop",
                config_path_hint="%APPDATA%\\Claude\\claude_desktop_config.json (Windows) or "
                "~/Library/Application Support/Claude/claude_desktop_config.json (macOS)",
                json_config={"mcpServers": {"memoryleak": server}},
            ),
            McpClientConfig(
                client="Claude Code",
                config_path_hint=".mcp.json in your project, or: claude mcp add memoryleak -- " + f'"{exe}" mcp',
                json_config={"mcpServers": {"memoryleak": server}},
            ),
            McpClientConfig(
                client="Cursor",
                config_path_hint="~/.cursor/mcp.json",
                json_config={"mcpServers": {"memoryleak": server}},
            ),
        ],
        mcp_tools=MCP_TOOLS,
        sdk_example=(
            "import uuid, memoryleak\n"
            "from shared.models import RunStatus\n\n"
            '@memoryleak.traced_node("researcher")\n'
            "def researcher(state):\n"
            '    return {"facts": []}\n\n'
            'ctx = memoryleak.start_run(uuid.uuid4(), "demo", input={"state": {"task": "..."}})\n'
            'graph.invoke({"task": "..."}, config=memoryleak.trace_config(ctx))\n'
            "memoryleak.finish_run(ctx, RunStatus.SUCCEEDED)"
        ),
        cli_examples=[
            "memoryleak run-demo",
            "memoryleak run-demo --fault memory_poison:research",
            "memoryleak explain latest",
            "memoryleak score latest",
            "memoryleak eval",
            "memoryleak doctor",
        ],
    )
