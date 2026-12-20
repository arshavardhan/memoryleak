import { Link, NavLink, Outlet } from 'react-router-dom';
import {
  Cpu,
  Database,
  Home,
  Plug,
  Terminal,
} from 'lucide-react';
import { useHealth } from '../hooks/useHealth';
import { isFixtureMode } from '../api/client';

const NAV_ITEMS = [
  { to: '/overview', label: 'Overview', icon: Home, end: true },
  { to: '/runs', label: 'Runs', icon: Terminal, end: false },
  { to: '/memory', label: 'Memory', icon: Database, end: false },
  { to: '/connect', label: 'Connect', icon: Plug, end: false },
];

export function Layout() {
  const { data: health } = useHealth();
  const fixtureMode = isFixtureMode();

  return (
    <div className="flex min-h-screen bg-white text-[#17202C]">
      {/* Clean White Sidebar */}
      <aside className="flex w-52 shrink-0 flex-col border-r border-slate-200 bg-white">
        <Link
          to="/"
          title="Plugin Quickstart Guide"
          className="flex h-16 items-center gap-2.5 px-5 hover:opacity-80"
        >
          <Cpu className="h-5 w-5 text-[#17202C]" aria-hidden="true" />
          <span className="font-display text-sm font-bold tracking-tight text-[#17202C]">
            MEMORY LEAK
          </span>
        </Link>

        <nav aria-label="Primary" className="flex-1 space-y-1 px-3 pt-2">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  `flex items-center gap-3 rounded-lg px-3.5 py-2.5 text-[13px] font-medium transition-colors ${
                    isActive
                      ? 'bg-[#17202C] text-white'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-[#17202C]'
                  }`
                }
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{item.label}</span>
              </NavLink>
            );
          })}
        </nav>

        <div className="border-t border-slate-100 px-5 py-4 text-xs">
          <div className="font-mono font-medium text-slate-600">
            v{health?.version ?? '0.1.0'}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-400">
            {fixtureMode ? 'Local execution · Fixture' : 'Local execution'}
          </div>
          {health?.memory_fallback && (
            <div className="mt-1.5 rounded bg-amber-50 px-2 py-1 text-[10px] font-medium text-amber-800">
              Memory fallback mode
            </div>
          )}
        </div>
      </aside>

      {/* Main White Canvas */}
      <main className="min-w-0 flex-1 bg-white px-8 py-6">
        <Outlet />
      </main>
    </div>
  );
}
