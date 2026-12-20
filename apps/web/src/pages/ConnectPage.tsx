import { CopyButton } from '../components/CopyButton';

const CLAUDE_CODE_CMD = 'claude mcp add memory-leak -- memoryleak mcp';

const CURSOR_MCP_JSON = `{
  "mcpServers": {
    "memory-leak": {
      "command": "memoryleak",
      "args": ["mcp"]
    }
  }
}`;

const CODEX_CMD = 'codex mcp add memory-leak -- memoryleak mcp';

const SDK_SNIPPET = `from memoryleak import traced_node, traced_tool, trace_config

@traced_node("research")
def research_node(state):
    ...

graph.invoke(state, config=trace_config(ctx))`;

const EXAMPLE_QUESTIONS = [
  'Why did the last run fail?',
  'Which memory write poisoned the Bengaluru scooter recommendation?',
  'Show me the impact path and replay steps for run 9f1c2e40.',
];

export function ConnectPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-8">
      <div>
        <h1 className="font-display text-2xl font-bold text-slate-900">
          Connect AI Tools & Agent Apps
        </h1>
        <p className="mt-1 text-sm text-slate-500">
          Query recorded runs directly from Claude Code, Cursor, or Codex over local stdio MCP. No token required.
        </p>
      </div>

      {/* MCP Clients */}
      <div className="space-y-4">
        <h2 className="font-display text-base font-semibold text-slate-900">
          1. Add the MCP server
        </h2>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-900">Claude Code</span>
            <CopyButton text={CLAUDE_CODE_CMD} />
          </div>
          <pre className="mt-2 overflow-x-auto rounded bg-slate-50 p-3 font-mono text-xs text-slate-800">
            {CLAUDE_CODE_CMD}
          </pre>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-900">
              Cursor (<code className="font-mono">.cursor/mcp.json</code>)
            </span>
            <CopyButton text={CURSOR_MCP_JSON} />
          </div>
          <pre className="mt-2 overflow-x-auto rounded bg-slate-50 p-3 font-mono text-xs text-slate-800">
            {CURSOR_MCP_JSON}
          </pre>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-900">Codex</span>
            <CopyButton text={CODEX_CMD} />
          </div>
          <pre className="mt-2 overflow-x-auto rounded bg-slate-50 p-3 font-mono text-xs text-slate-800">
            {CODEX_CMD}
          </pre>
        </div>
      </div>

      {/* SDK */}
      <div className="space-y-3">
        <h2 className="font-display text-base font-semibold text-slate-900">
          2. Instrument your LangGraph app
        </h2>
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-900">
              Python SDK (<code className="font-mono">memoryleak</code>)
            </span>
            <CopyButton text={SDK_SNIPPET} />
          </div>
          <pre className="mt-2 overflow-x-auto rounded bg-slate-50 p-3 font-mono text-xs text-slate-800">
            {SDK_SNIPPET}
          </pre>
        </div>
      </div>

      {/* Example Prompts */}
      <div className="space-y-3">
        <h2 className="font-display text-base font-semibold text-slate-900">
          3. Example questions to ask
        </h2>
        <div className="grid grid-cols-1 gap-2">
          {EXAMPLE_QUESTIONS.map((q) => (
            <div
              key={q}
              className="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-4 py-3 text-xs text-slate-800"
            >
              <span>“{q}”</span>
              <CopyButton text={q} />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
