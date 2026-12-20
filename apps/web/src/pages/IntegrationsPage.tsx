import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  BookOpen,
  Check,
  Copy,
  Cpu,
  KeyRound,
  Sparkles,
  Terminal,
} from 'lucide-react';
import { useHealth } from '../hooks/useHealth';
import { useConnectInfo } from '../hooks/useOverview';

type ClientId = 'claude' | 'cursor' | 'codex';

interface ClientConfig {
  id: ClientId;
  name: string;
  desc: string;
  configured: boolean;
  installLabel: string;
  installCmd: string;
  verifyLabel: string;
  verifyCmd: string;
  verifyNote: string;
  examplePrompt: string;
}

const CLIENTS: ClientConfig[] = [
  {
    id: 'claude',
    name: 'Claude Code',
    desc: 'Investigate agent executions directly through your AI coding assistant.',
    configured: true,
    installLabel: 'Install the MEMORY LEAK MCP server in Claude Code.',
    installCmd: 'claude mcp add memory-leak -- memoryleak mcp',
    verifyLabel: 'Run the verification command to confirm the server is active:',
    verifyCmd: 'claude mcp list',
    verifyNote: 'memory-leak active',
    examplePrompt: 'Example: "Explain why run_8f21a9 failed."',
  },
  {
    id: 'cursor',
    name: 'Cursor',
    desc: 'Access MEMORY LEAK execution insights from your coding environment.',
    configured: false,
    installLabel: 'Add MEMORY LEAK to .cursor/mcp.json in your workspace.',
    installCmd: '{"mcpServers":{"memory-leak":{"command":"memoryleak","args":["mcp"]}}}',
    verifyLabel: 'Check that the local CLI binary is reachable:',
    verifyCmd: 'memoryleak doctor',
    verifyNote: 'MCP stdio ready',
    examplePrompt: 'Example: "Which memory write poisoned the scooter run?"',
  },
  {
    id: 'codex',
    name: 'OpenAI Codex',
    desc: 'Query recorded agent executions and investigate failures through Codex.',
    configured: false,
    installLabel: 'Register the MEMORY LEAK MCP server in Codex.',
    installCmd: 'codex mcp add memory-leak -- memoryleak mcp',
    verifyLabel: 'Confirm the registered MCP servers:',
    verifyCmd: 'codex mcp list',
    verifyNote: 'memory-leak registered',
    examplePrompt: 'Example: "Compare baseline and sandbox runs."',
  },
];

const PYTHON_SDK_SNIPPET = `pip install memoryleak
from memoryleak import traced_node, traced_tool

@traced_node("research")
def research_agent(state):
    # Captures agent execution
    pass

@traced_tool("search_products")
def search_products(query):
    # Captures tool calls
    pass`;

const MCP_TOOLS = [
  'list_runs',
  'get_run',
  'explain_failure',
  'get_event',
  'get_replay',
  'search_memory',
  'run_demo',
];

const EXAMPLE_PROMPTS = [
  'Why did my last agent execution fail?',
  'Which memory write poisoned the Bengaluru scooter recommendation?',
  'Show me the impact path and replay steps for the latest failed run.',
];

function DarkCopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      // ignore
    }
  };

  return (
    <button
      type="button"
      onClick={handleCopy}
      className="inline-flex items-center gap-1 rounded border border-white/15 bg-white/10 px-2 py-0.5 text-[11px] font-medium text-white/85 hover:bg-white/20"
    >
      {copied ? (
        <>
          <Check className="h-3 w-3 text-emerald-400" />
          <span>Copied</span>
        </>
      ) : (
        <>
          <Copy className="h-3 w-3" />
          <span>Copy</span>
        </>
      )}
    </button>
  );
}

function LightCopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      // ignore
    }
  };

  return (
    <button
      type="button"
      onClick={handleCopy}
      className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
    >
      {copied ? (
        <>
          <Check className="h-3 w-3 text-emerald-600" />
          <span>Copied</span>
        </>
      ) : (
        <>
          <Copy className="h-3 w-3 text-slate-500" />
          <span>Copy</span>
        </>
      )}
    </button>
  );
}

export function IntegrationsPage() {
  const { data: health } = useHealth();
  const { data: connectInfo } = useConnectInfo();
  const [selectedId, setSelectedId] = useState<ClientId>('claude');
  const active = CLIENTS.find((c) => c.id === selectedId) ?? CLIENTS[0];
  const sdkSnippet = connectInfo?.sdk_example ?? PYTHON_SDK_SNIPPET;
  const mcpTools = connectInfo?.mcp_tools ?? MCP_TOOLS;

  return (
    <div className="mx-auto max-w-[1380px] space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-[#17202C]">
            Connect
          </h1>
          <p className="mt-0.5 text-sm text-slate-500">
            Connect MEMORY LEAK to your AI development tools and start investigating agent executions directly from your workflow.
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-[#17202C] hover:bg-slate-50"
          >
            <BookOpen className="h-3.5 w-3.5 text-slate-600" />
            <span>View documentation</span>
          </Link>

          <Link
            to="/settings"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-[#17202C] hover:bg-slate-50"
          >
            <KeyRound className="h-3.5 w-3.5 text-slate-600" />
            <span>API Keys</span>
          </Link>
        </div>
      </div>

      {/* 3-Card Client Selector */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {CLIENTS.map((client) => {
          const isSelected = client.id === selectedId;
          const Icon =
            client.id === 'claude'
              ? Cpu
              : client.id === 'cursor'
                ? Terminal
                : Sparkles;
          return (
            <div
              key={client.id}
              onClick={() => setSelectedId(client.id)}
              className={`flex cursor-pointer flex-col justify-between rounded-xl border bg-white p-5 transition-all ${
                isSelected
                  ? 'border-[#17202C] ring-1 ring-[#17202C]'
                  : 'border-slate-200 hover:border-slate-300'
              }`}
            >
              <div>
                <div className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4 text-[#17202C]" />
                  <h2 className="font-display text-sm font-bold text-[#17202C]">
                    {client.name}
                  </h2>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-slate-500">
                  {client.desc}
                </p>
              </div>

              <div className="mt-4 flex items-center justify-between pt-2">
                {client.configured ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700">
                    <Check className="h-3 w-3" />
                    Configured
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                    Not configured
                  </span>
                )}

                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    setSelectedId(client.id);
                  }}
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                    isSelected
                      ? 'bg-[#17202C] text-white'
                      : 'border border-slate-200 bg-white text-[#17202C] hover:bg-slate-50'
                  }`}
                >
                  {isSelected ? '✓ Selected' : 'Configure'}
                </button>
              </div>
            </div>
          );
        })}
      </div>

      {/* Selected Integration 3-Step Card */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-display text-sm font-bold text-[#17202C]">
              {active.name} Integration
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Connect {active.name} to MEMORY LEAK using the Model Context Protocol.
            </p>
          </div>

          <span
            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
              active.configured
                ? 'bg-emerald-50 text-emerald-700'
                : 'bg-slate-100 text-slate-600'
            }`}
          >
            {active.configured ? '✓ Configured' : 'Ready to configure'}
          </span>
        </div>

        <div className="grid grid-cols-1 gap-5 md:grid-cols-3">
          {/* Step 01 */}
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-[#17202C]">
              <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
                01
              </span>
              <span>Install the integration</span>
            </div>
            <p className="text-xs text-slate-500">{active.installLabel}</p>
            <div className="overflow-hidden rounded-lg bg-[#17202C] text-white">
              <div className="flex items-center justify-between border-b border-white/10 px-3 py-1.5 text-[10px] text-white/60">
                <span>Terminal</span>
                <DarkCopyButton text={active.installCmd} />
              </div>
              <pre className="overflow-x-auto px-3 py-2.5 font-mono text-[11px] text-white">
                {active.installCmd}
              </pre>
            </div>
          </div>

          {/* Step 02 */}
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-[#17202C]">
              <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
                02
              </span>
              <span>Verify configuration</span>
            </div>
            <p className="text-xs text-slate-500">{active.verifyLabel}</p>
            <div className="overflow-hidden rounded-lg bg-[#17202C] text-white">
              <div className="flex items-center justify-between border-b border-white/10 px-3 py-1.5 text-[10px] text-white/60">
                <span>Terminal</span>
                <DarkCopyButton text={active.verifyCmd} />
              </div>
              <pre className="overflow-x-auto px-3 py-2.5 font-mono text-[11px] text-white">
                {active.verifyCmd}
              </pre>
            </div>
            <div className="text-[11px] text-slate-500">
              ✓ {active.verifyNote}
            </div>
          </div>

          {/* Step 03 */}
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-[#17202C]">
              <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
                03
              </span>
              <span>Start investigating</span>
            </div>
            <p className="text-xs text-slate-500">
              Ask your assistant to explain the latest failed run or trace memory facts.
            </p>
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5 text-xs text-slate-700">
              {active.examplePrompt}
            </div>
          </div>
        </div>
      </div>

      {/* Connect Your Agent Application */}
      <div className="grid grid-cols-1 gap-6 rounded-xl border border-slate-200 bg-white p-5 lg:grid-cols-12">
        <div className="space-y-3 lg:col-span-5">
          <h2 className="font-display text-sm font-bold text-[#17202C]">
            Connect Your Agent Application
          </h2>
          <p className="text-xs text-slate-500">
            Instrument your LangGraph workflow to capture agent executions, tool calls and memory activity.
          </p>
          <ul className="list-disc space-y-1.5 pl-4 text-xs text-slate-700">
            <li>Automatically records multi-agent execution graphs</li>
            <li>Traces memory saves, updates, and dependency flow</li>
            <li>Captures tool arguments, results, and fault injections</li>
          </ul>
          <div className="pt-1">
            <Link
              to="/"
              className="text-xs font-semibold text-[#17202C] hover:text-blue-600"
            >
              Read Python SDK documentation →
            </Link>
          </div>
        </div>

        <div className="overflow-hidden rounded-lg border border-slate-200 bg-slate-50/70 lg:col-span-7">
          <div className="flex items-center justify-between border-b border-slate-200 bg-white px-3.5 py-2">
            <span className="text-[11px] font-medium text-slate-500">
              Python
            </span>
            <LightCopyButton text={sdkSnippet} />
          </div>
          <pre className="overflow-x-auto p-3.5 font-mono text-xs leading-relaxed text-slate-800">
            {sdkSnippet}
          </pre>
        </div>
      </div>

      {/* Bottom 2-Column Cards */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <h2 className="font-display text-sm font-bold text-[#17202C]">
            What You Can Do With MCP
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Available tools via the Model Context Protocol ({health?.database ?? 'SQLite WAL'}):
          </p>
          <div className="mt-4 grid grid-cols-2 gap-y-2 text-xs font-mono text-slate-800">
            {mcpTools.map((tool) => (
              <div key={tool} className="flex items-center gap-2">
                <span className="h-1.5 w-1.5 rounded-full bg-slate-400" />
                <span>{tool}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <h2 className="font-display text-sm font-bold text-[#17202C]">
            Try Asking Your AI Assistant
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Prompts you can run in your AI assistant:
          </p>
          <div className="mt-3 space-y-2">
            {EXAMPLE_PROMPTS.map((prompt) => (
              <div
                key={prompt}
                className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50/70 px-3 py-2 text-xs text-slate-800"
              >
                <span className="truncate">{prompt}</span>
                <LightCopyButton text={prompt} />
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
