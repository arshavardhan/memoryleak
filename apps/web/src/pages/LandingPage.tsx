import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowRight,
  ArrowUpRight,
  Check,
  Copy,
  GitBranch,
  Plug,
  ShieldAlert,
  Terminal,
} from 'lucide-react';
import { HeroDiagram } from '../features/landing/HeroDiagram';

function CopyChip({ text }: { text: string }) {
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
      aria-label={`Copy ${text}`}
      className="inline-flex shrink-0 items-center gap-1 rounded-md border border-white/15 bg-white/5 px-2.5 py-1 text-[11px] font-medium text-slate-300 transition-colors hover:border-emerald-400/50 hover:bg-emerald-500/10 hover:text-white"
    >
      {copied ? (
        <>
          <Check className="h-3 w-3 text-emerald-400" />
          <span className="text-emerald-300">Copied</span>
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

const STEPS = [
  {
    num: '01',
    title: 'Install the local plugin',
    desc: 'Runs 100% locally on your machine with a single SQLite WAL file. No cloud account or Docker needed.',
    cmd: 'pip install memoryleak',
    icon: Terminal,
  },
  {
    num: '02',
    title: 'Wrap your LangGraph nodes',
    desc: 'Add one decorator to automatically record LLM calls, tool invocations, state diffs, and memory provenance.',
    cmd: 'from memoryleak import traced_node, trace_config',
    icon: GitBranch,
  },
  {
    num: '03',
    title: 'Connect Claude Code or Cursor',
    desc: 'Expose your recorded runs over local stdio MCP so your AI coding assistant can explain failures directly.',
    cmd: 'claude mcp add memory-leak -- memoryleak mcp',
    icon: Plug,
  },
  {
    num: '04',
    title: 'Inspect, trace root cause & replay',
    desc: 'Pinpoint the earliest poisoned memory write or tool failure, then replay step-by-step with zero LLM calls.',
    cmd: 'memoryleak serve',
    icon: ShieldAlert,
  },
];

const QUICKSTART_CMDS = [
  {
    id: 'init',
    label: '1. Initialize DB & token',
    cmd: 'memoryleak init',
    output: [
      '✓ Created ~/.memoryleak/memoryleak.db (SQLite WAL + sqlite-vec)',
      '✓ Generated local Bearer token in ~/.memoryleak/token (mode 0600)',
    ],
  },
  {
    id: 'demo',
    label: '2. Run recorded demo',
    cmd: 'memoryleak run-demo',
    output: [
      '→ Running 4-agent scooter workflow (sandbox: memory_poison)...',
      '✓ Recorded 9 events · Root cause: memory_save #5 (CONFIRMED)',
    ],
  },
  {
    id: 'serve',
    label: '3. Start local UI & API',
    cmd: 'memoryleak serve',
    output: [
      '✓ API & WebSocket server listening on http://127.0.0.1:8000',
      '✓ Dashboard ready — open /overview to inspect traces & replay',
    ],
  },
];

export function LandingPage() {
  const [activeCmdIdx, setActiveCmdIdx] = useState(1);
  const activeQuick = QUICKSTART_CMDS[activeCmdIdx];

  return (
    <div className="min-h-screen bg-[#0B0D10] text-[#F4F6F8]">
      {/* 4K Animated Dark Observability Hero — fits 100% above the fold */}
      <section className="ml-hero-root flex min-h-screen flex-col justify-between pb-4">
        <div className="ml-bg-glow" aria-hidden="true" />

        {/* Top Navigation */}
        <header className="relative z-10 border-b border-white/10 bg-[#070A0E]/80 backdrop-blur-md">
          <div className="mx-auto flex h-14 max-w-7xl items-center justify-between px-6">
            <Link to="/" className="flex items-center gap-2.5 text-white">
              <svg
                viewBox="0 0 32 32"
                width="24"
                height="24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
                className="text-slate-300"
                aria-hidden="true"
              >
                <circle cx="5" cy="5" r="2.2" />
                <circle cx="27" cy="5" r="2.2" />
                <circle cx="5" cy="27" r="2.2" />
                <circle cx="27" cy="27" r="2.2" />
                <circle cx="16" cy="16" r="3" />
                <path d="M7 7l6.8 6.8M25 7l-6.8 6.8M7 25l6.8-6.8M25 25l-6.8-6.8" />
              </svg>
              <span className="font-display text-sm font-bold tracking-wider">
                MEMORY LEAK
              </span>
            </Link>

            <nav className="hidden items-center gap-8 text-xs font-medium text-slate-300 md:flex">
              <a href="#how-it-works" className="hover:text-[#22C55E] transition-colors">
                Product
              </a>
              <a href="#how-it-works" className="hover:text-[#22C55E] transition-colors">
                How It Works
              </a>
              <a href="#quickstart" className="hover:text-[#22C55E] transition-colors">
                Documentation
              </a>
              <Link to="/connect" className="hover:text-[#22C55E] transition-colors">
                MCP &amp; SDK
              </Link>
            </nav>

            <div className="flex items-center gap-2.5">
              <Link
                to="/overview"
                className="rounded-lg border border-white/20 bg-white/[0.02] px-3.5 py-1.5 text-xs font-semibold text-white transition-all hover:-translate-y-0.5 hover:border-white/40"
              >
                Overview
              </Link>
              <Link
                to="/overview"
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#22C55E] px-3.5 py-1.5 text-xs font-semibold text-[#04130A] transition-all hover:-translate-y-0.5 hover:shadow-[0_0_24px_rgba(34,197,94,0.55)]"
              >
                <span>Get Started</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>
          </div>
        </header>

        {/* Hero Copy + 4K Animated Canvas Diagram */}
        <div className="relative z-10 mx-auto flex w-full max-w-7xl flex-1 flex-col justify-center px-6 pt-5 text-center">
          <p className="ml-rise-1 mx-auto inline-flex items-center gap-3 text-[11px] font-medium tracking-[0.14em] text-[#22C55E]">
            <span className="h-px w-10 bg-gradient-to-r from-transparent to-[#22C55E]" />
            <span>AI AGENT OBSERVABILITY</span>
            <span className="h-px w-10 bg-gradient-to-l from-transparent to-[#22C55E]" />
          </p>

          <h1 className="ml-rise-2 mt-2.5 font-display text-3xl font-bold tracking-[-0.03em] bg-gradient-to-b from-white via-white to-slate-300 bg-clip-text text-transparent sm:text-4xl lg:text-[52px] lg:leading-[1.08]">
            Your agents run. We remember why.
          </h1>

          <p className="ml-rise-3 mx-auto mt-3 max-w-2xl text-xs leading-relaxed text-[#A3ADB8] sm:text-[15px]">
            Record every decision. Trace every dependency. Find the exact point
            where your AI execution went wrong.
          </p>

          <div className="ml-rise-4 mt-4 mb-3 flex flex-wrap items-center justify-center gap-3">
            <Link
              to="/overview"
              className="inline-flex items-center gap-2 rounded-lg bg-white px-5 py-2 text-xs font-semibold text-[#0A0D11] transition-all hover:-translate-y-0.5 hover:shadow-[0_0_24px_rgba(255,255,255,0.35)]"
            >
              <span>Explore the Platform</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>

            <Link
              to="/connect"
              className="inline-flex items-center gap-2 rounded-lg border border-white/25 bg-transparent px-5 py-2 text-xs font-semibold text-white transition-all hover:-translate-y-0.5 hover:border-white hover:bg-white/5"
            >
              <span>Connect IDE / MCP</span>
              <ArrowUpRight className="h-3.5 w-3.5" />
            </Link>
          </div>

          <div className="ml-rise-5">
            <HeroDiagram />
          </div>
        </div>
      </section>

      {/* Cohesive Dark 4K Plugin Guide & Interactive Quickstart */}
      <main className="relative border-t border-white/10 bg-[#0B0D10] py-20">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 top-0 h-80 bg-[radial-gradient(ellipse_at_top,rgba(34,197,94,0.08),transparent_70%)]"
        />

        <div className="relative z-10 mx-auto max-w-6xl space-y-16 px-6">
          {/* 4-Step Interactive Flow */}
          <section id="how-it-works" className="space-y-8">
            <div className="text-center">
              <p className="inline-flex items-center gap-2.5 text-[11px] font-semibold uppercase tracking-[0.18em] text-[#3DDC6A]">
                <span className="h-px w-8 bg-gradient-to-r from-transparent to-[#3DDC6A]" />
                <span>Local Plugin Architecture</span>
                <span className="h-px w-8 bg-gradient-to-l from-transparent to-[#3DDC6A]" />
              </p>
              <h2 className="mt-3 font-display text-2xl font-bold text-white sm:text-3xl">
                How the plugin works in 4 simple steps
              </h2>
              <p className="mt-2 text-sm text-[#9AA3AD]">
                From local installation to root-cause debugging in under two minutes.
              </p>
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
              {STEPS.map((step) => {
                const Icon = step.icon;
                return (
                  <div
                    key={step.num}
                    className="group relative flex flex-col justify-between rounded-xl border border-white/10 bg-[#10141A]/90 p-5 transition-all duration-200 hover:-translate-y-1 hover:border-emerald-400/50 hover:shadow-[0_0_28px_rgba(34,197,94,0.14)]"
                  >
                    <div>
                      <div className="flex items-center justify-between">
                        <span className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-white/10 bg-[#070A0E] text-[#3DDC6A] transition-colors group-hover:border-emerald-400/40 group-hover:bg-emerald-500/10">
                          <Icon className="h-4 w-4" />
                        </span>
                        <span className="font-mono text-xs font-semibold text-slate-500 group-hover:text-emerald-400">
                          {step.num}
                        </span>
                      </div>

                      <h3 className="mt-4 font-display text-sm font-semibold text-white">
                        {step.title}
                      </h3>
                      <p className="mt-1.5 text-xs leading-relaxed text-[#9AA3AD]">
                        {step.desc}
                      </p>
                    </div>

                    <div className="mt-5 space-y-2.5 border-t border-white/10 pt-3.5">
                      <div className="rounded-lg border border-white/10 bg-[#070A0E] px-3 py-2.5 font-mono text-[11px] leading-relaxed text-emerald-300 break-words">
                        <span className="mr-1.5 select-none text-slate-500">$</span>
                        {step.cmd}
                      </div>
                      <div className="flex justify-end">
                        <CopyChip text={step.cmd} />
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          {/* Interactive 3-Command Quickstart Terminal */}
          <section
            id="quickstart"
            className="overflow-hidden rounded-2xl border border-white/10 bg-[#10141A]/95 shadow-[0_20px_60px_rgba(0,0,0,0.45)]"
          >
            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-white/10 bg-[#0C1015] px-6 py-4">
              <div>
                <h2 className="font-display text-base font-bold text-white">
                  3-Command Local Quickstart
                </h2>
                <p className="mt-0.5 text-xs text-[#9AA3AD]">
                  Click any step below to preview the local runtime output, then launch the dashboard.
                </p>
              </div>

              <Link
                to="/overview"
                className="inline-flex items-center gap-2 rounded-lg bg-[#22C55E] px-4 py-2 text-xs font-semibold text-[#04130A] transition-all hover:-translate-y-0.5 hover:shadow-[0_0_24px_rgba(34,197,94,0.45)]"
              >
                <span>Open Overview Dashboard</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>

            <div className="grid grid-cols-1 gap-4 p-6 lg:grid-cols-12">
              <div className="space-y-2.5 lg:col-span-6">
                {QUICKSTART_CMDS.map((item, idx) => {
                  const active = idx === activeCmdIdx;
                  return (
                    <div
                      key={item.id}
                      onClick={() => setActiveCmdIdx(idx)}
                      className={`flex cursor-pointer items-center justify-between gap-3 rounded-xl border px-4 py-3 transition-all ${
                        active
                          ? 'border-emerald-400/60 bg-emerald-500/10 shadow-[0_0_20px_rgba(34,197,94,0.12)]'
                          : 'border-white/10 bg-[#070A0E]/80 hover:border-white/20'
                      }`}
                    >
                      <div className="min-w-0">
                        <div className="text-[11px] font-medium text-[#9AA3AD]">
                          {item.label}
                        </div>
                        <div className="mt-0.5 font-mono text-xs font-semibold text-white">
                          <span className="mr-1.5 text-emerald-400">$</span>
                          {item.cmd}
                        </div>
                      </div>
                      <CopyChip text={item.cmd} />
                    </div>
                  );
                })}
              </div>

              {/* Live Simulated CLI Output Preview */}
              <div className="flex flex-col justify-between rounded-xl border border-white/10 bg-[#070A0E] p-4 font-mono text-xs lg:col-span-6">
                <div>
                  <div className="flex items-center justify-between border-b border-white/10 pb-2.5 text-[11px] text-slate-400">
                    <span className="flex items-center gap-1.5">
                      <span className="h-2 w-2 rounded-full bg-emerald-400 shadow-[0_0_8px_#3ddc6a]" />
                      <span>memoryleak-cli · local</span>
                    </span>
                    <span>{activeQuick.label}</span>
                  </div>
                  <div className="mt-3 space-y-2 leading-relaxed">
                    <div className="text-slate-300">
                      <span className="text-emerald-400">$ </span>
                      {activeQuick.cmd}
                    </div>
                    {activeQuick.output.map((line, i) => (
                      <div key={i} className="text-emerald-300/90">
                        {line}
                      </div>
                    ))}
                  </div>
                </div>

                <div className="mt-4 flex items-center justify-between border-t border-white/10 pt-3 text-[11px] text-slate-500">
                  <span>SQLite WAL · 127.0.0.1:8000</span>
                  <Link
                    to="/overview"
                    className="font-sans font-medium text-emerald-400 hover:text-emerald-300"
                  >
                    Inspect live trace →
                  </Link>
                </div>
              </div>
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}
