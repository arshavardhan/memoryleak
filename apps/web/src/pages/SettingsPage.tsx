import { useState } from 'react';
import {
  getAuthToken,
  isFixtureMode,
  setAuthToken,
  setDemoMode,
} from '../api/client';
import { useHealth } from '../hooks/useHealth';
import { useToast } from '../components/Toast';

export function SettingsPage() {
  const { data: health } = useHealth();
  const { notify } = useToast();
  const [tokenInput, setTokenInput] = useState(getAuthToken() ?? '');
  const [demoEnabled, setDemoEnabled] = useState(isFixtureMode());

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault();
    setAuthToken(tokenInput.trim() || null);
    setDemoMode(demoEnabled);
    notify('Saved local settings. Reloading data…', 'success');
    window.location.reload();
  };

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="font-display text-2xl font-bold text-slate-900">
          Settings
        </h1>
        <p className="mt-0.5 text-sm text-slate-500">
          Local API authentication, fixture mode, and storage diagnostics.
        </p>
      </div>

      <form
        onSubmit={handleSave}
        className="space-y-4 rounded-lg border border-slate-200 bg-white p-5"
      >
        <div>
          <label
            htmlFor="api-token"
            className="block text-xs font-semibold text-slate-800"
          >
            Local API Bearer Token
          </label>
          <p className="mt-0.5 text-xs text-slate-500">
            Automatically populated when opening the URL printed by{' '}
            <code className="font-mono">memoryleak serve</code>.
          </p>
          <input
            id="api-token"
            type="password"
            value={tokenInput}
            onChange={(e) => setTokenInput(e.target.value)}
            placeholder="Paste local token…"
            className="mt-2 h-9 w-full rounded-md border border-slate-200 bg-white px-3 font-mono text-xs text-slate-900 focus:border-blue-600 focus:outline-none"
          />
        </div>

        <label className="flex items-center gap-2.5 text-xs text-slate-800">
          <input
            type="checkbox"
            checked={demoEnabled}
            onChange={(e) => setDemoEnabled(e.target.checked)}
          />
          <span>Use local fixture data (Demo mode)</span>
        </label>

        <div className="border-t border-slate-200 pt-4">
          <button
            type="submit"
            className="rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800"
          >
            Save & apply
          </button>
        </div>
      </form>

      <div className="rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs text-slate-600 space-y-1">
        <div>
          Database: <span className="font-mono text-slate-900">{health?.database ?? '—'}</span>
        </div>
        <div>
          Memory backend:{' '}
          <span className="font-mono text-slate-900">{health?.memory_backend ?? '—'}</span>
        </div>
        <div>
          Version: <span className="font-mono text-slate-900">{health?.version ?? '0.1.0'}</span>
        </div>
      </div>
    </div>
  );
}
