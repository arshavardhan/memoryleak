import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { JsonView } from '../components/JsonView';
import { ConfidenceBadge } from '../components/ConfidenceBadge';
import { Unavailable } from '../components/Unavailable';
import { RootCauseBanner } from '../features/root-cause/RootCauseBanner';
import { mergeEventsBySequence } from '../hooks/useRunSocket';
import { LandingPage } from '../pages/LandingPage';
import { OverviewPage } from '../pages/OverviewPage';
import {
  computeDistributionAndInsights,
  computeLatencySummary,
  percentile,
} from '../features/overview/analyticsEngine';
import { FIXTURE_EVENTS, FIXTURE_RUNS } from './fixtures';

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Core UI components', () => {
  it('renders JsonView as plain text and flags redacted keys', () => {
    render(
      <JsonView
        data={{ api_key: '[REDACTED]', html: '<script>alert(1)</script>' }}
      />,
    );
    expect(screen.getByText('Redacted')).toBeInTheDocument();
    expect(screen.getByText(/<script>alert\(1\)<\/script>/)).toBeInTheDocument();
  });

  it('renders ConfidenceBadge levels accurately', () => {
    const { rerender } = render(<ConfidenceBadge confidence="confirmed" />);
    expect(screen.getByText('Confirmed')).toBeInTheDocument();

    rerender(<ConfidenceBadge confidence="suspected" />);
    expect(screen.getByText('Suspected')).toBeInTheDocument();

    rerender(<ConfidenceBadge confidence="none" />);
    expect(screen.getByText('None')).toBeInTheDocument();
  });

  it('renders Unavailable for missing data', () => {
    render(<Unavailable />);
    expect(screen.getByText('Unavailable')).toBeInTheDocument();
  });
});

describe('mergeEventsBySequence', () => {
  it('deduplicates and orders events by sequence', () => {
    const evts = FIXTURE_EVENTS[FIXTURE_RUNS[0].run_id];
    const merged = mergeEventsBySequence([evts[2], evts[0]], [evts[1], evts[0]]);
    expect(merged.map((e) => e.sequence)).toEqual([1, 2, 3]);
  });
});

describe('RootCauseBanner', () => {
  it('shows no failure evidence message when confidence is none', () => {
    render(
      <RootCauseBanner
        report={FIXTURE_RUNS[1].root_cause}
        onSelectRootCause={vi.fn()}
      />,
    );
    expect(screen.getByText('No failure evidence recorded.')).toBeInTheDocument();
  });

  it('shows Confirmed badge and Show root cause button for memory_poison', () => {
    render(
      <RootCauseBanner
        report={FIXTURE_RUNS[0].root_cause}
        onSelectRootCause={vi.fn()}
      />,
    );
    expect(screen.getByText('Confirmed')).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Show root cause/i }),
    ).toBeInTheDocument();
  });
});

describe('LandingPage', () => {
  it('renders plugin guide and redirects to /overview', () => {
    wrap(<LandingPage />);
    expect(
      screen.getByText(/How the plugin works in 4 simple steps/i),
    ).toBeInTheDocument();
    const cta = screen.getByRole('link', { name: /Open Overview Dashboard/i });
    expect(cta).toHaveAttribute('href', '/overview');
  });
});

describe('OverviewPage', () => {
  it('renders stat cards and runs table in fixture mode', async () => {
    wrap(<OverviewPage />);
    expect(await screen.findByText('Overview')).toBeInTheDocument();
    expect(await screen.findByText('Token Usage Comparison')).toBeInTheDocument();
    expect(await screen.findByText('Estimated Cost Comparison')).toBeInTheDocument();
    expect(await screen.findByText('Plugin Comparison')).toBeInTheDocument();
    expect(
      (await screen.findAllByText(/Bengaluru commuter/i)).length,
    ).toBeGreaterThan(0);
  });
});

describe('analyticsEngine', () => {
  it('returns null for P95 when fewer than 2 samples exist', () => {
    expect(percentile([120], 95)).toBeNull();
    expect(percentile([100, 200, 300], 95)).toBe(300);
  });

  it('computes honest latency summary and failure insights from fixtures', () => {
    const summary = computeLatencySummary(FIXTURE_RUNS);
    expect(summary.sampleCount).toBe(3);
    expect(summary.min).toBe(1420);
    expect(summary.max).toBe(3350);
    expect(summary.p95).toBe(3350);

    const insights = computeDistributionAndInsights(FIXTURE_RUNS, FIXTURE_EVENTS);
    expect(insights.totalRuns).toBe(3);
    expect(insights.succeededRuns).toBe(1);
    expect(insights.failedRuns).toBe(2);
    expect(insights.categories.map((c) => c.category)).toContain('memory_poison');
    expect(insights.topAgent?.agent).toBe('research');
  });
});
