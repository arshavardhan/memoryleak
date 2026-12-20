import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ErrorBoundary } from './app/ErrorBoundary';
import { Layout } from './app/Layout';
import { ToastProvider } from './components/Toast';
import { LandingPage } from './pages/LandingPage';
import { OverviewPage } from './pages/OverviewPage';
import { RunsPage } from './pages/RunsPage';
import { RunPage } from './pages/RunPage';
import { LiveTracesPage } from './pages/LiveTracesPage';
import { WorkflowsPage } from './pages/WorkflowsPage';
import { FailureAnalysisPage } from './pages/FailureAnalysisPage';
import { ReplayCenterPage } from './pages/ReplayCenterPage';
import { RunComparisonPage } from './pages/RunComparisonPage';
import { EvaluationsPage } from './pages/EvaluationsPage';
import { TestSuitesPage } from './pages/TestSuitesPage';
import { MemoryPage } from './pages/MemoryPage';
import { IntegrationsPage } from './pages/IntegrationsPage';
import { PromptsModelsPage } from './pages/PromptsModelsPage';
import { SettingsPage } from './pages/SettingsPage';
import { NotFoundPage } from './pages/NotFoundPage';
import { extractAndStoreTokenFromHash } from './api/client';

extractAndStoreTokenFromHash();

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 5000,
    },
  },
});

export function App() {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <BrowserRouter>
            <Routes>
              <Route path="/" element={<LandingPage />} />
              <Route element={<Layout />}>
                <Route path="/overview" element={<OverviewPage />} />
                <Route path="/runs" element={<RunsPage />} />
                <Route path="/runs/:runId" element={<RunPage />} />
                <Route path="/live" element={<LiveTracesPage />} />
                <Route path="/workflows" element={<WorkflowsPage />} />
                <Route path="/failures" element={<FailureAnalysisPage />} />
                <Route path="/replay" element={<ReplayCenterPage />} />
                <Route path="/compare" element={<RunComparisonPage />} />
                <Route path="/evaluations" element={<EvaluationsPage />} />
                <Route path="/suites" element={<TestSuitesPage />} />
                <Route path="/memory" element={<MemoryPage />} />
                <Route path="/integrations" element={<IntegrationsPage />} />
                <Route path="/connect" element={<IntegrationsPage />} />
                <Route path="/prompts" element={<PromptsModelsPage />} />
                <Route path="/settings" element={<SettingsPage />} />
                <Route path="*" element={<NotFoundPage />} />
              </Route>
            </Routes>
          </BrowserRouter>
        </ToastProvider>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}

export default App;
