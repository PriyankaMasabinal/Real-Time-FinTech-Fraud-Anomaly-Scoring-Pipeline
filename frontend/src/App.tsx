import { useCallback, useState } from 'react';
import { Layout, type PageKey } from './components/Layout';
import { TestTxModal } from './components/TestTxModal';
import { useLiveStream } from './hooks/useLiveStream';
import { FraudAlertsPage } from './pages/FraudAlertsPage';
import { InvestigationPage } from './pages/InvestigationPage';
import { LiveMonitorPage } from './pages/LiveMonitorPage';
import { ModelPerformancePage } from './pages/ModelPerformancePage';
import { OverviewPage } from './pages/OverviewPage';
import { SystemHealthPage } from './pages/SystemHealthPage';
import { api } from './services/api';
import type { TransactionItem } from './types/fraud';

export function App() {
  const [activePage, setActivePage] = useState<PageKey>('overview');
  const [selectedTxId, setSelectedTxId] = useState<string | null>(null);
  const [latestTx, setLatestTx] = useState<TransactionItem | null>(null);
  const [refreshSignal, setRefreshSignal] = useState(0);
  const [testModalOpen, setTestModalOpen] = useState(false);
  const [simulatorBusy, setSimulatorBusy] = useState(false);

  const handleIncomingTx = useCallback((tx: TransactionItem) => {
    setLatestTx(tx);
  }, []);

  const { connected, liveTps, simulator, setSimulator } = useLiveStream(handleIncomingTx);

  const handleToggleSimulator = async () => {
    setSimulatorBusy(true);
    try {
      const next = simulator?.running
        ? await api.stopSimulator()
        : await api.startSimulator(4.0, 0.12);
      setSimulator(next);
      setRefreshSignal((s) => s + 1);
    } finally {
      setSimulatorBusy(false);
    }
  };

  const handleInvestigate = (txId: string) => {
    setSelectedTxId(txId);
    setActivePage('investigation');
  };

  return (
    <>
      <Layout
        activePage={activePage}
        onNavigate={setActivePage}
        wsConnected={connected}
        liveTps={liveTps}
        simulator={simulator}
        onToggleSimulator={handleToggleSimulator}
        simulatorBusy={simulatorBusy}
        onOpenTestModal={() => setTestModalOpen(true)}
      >
        {activePage === 'overview' && (
          <OverviewPage liveTps={liveTps} refreshSignal={refreshSignal} />
        )}
        {activePage === 'live' && (
          <LiveMonitorPage incomingTx={latestTx} onInvestigate={handleInvestigate} />
        )}
        {activePage === 'alerts' && (
          <FraudAlertsPage refreshSignal={refreshSignal} onInvestigate={handleInvestigate} />
        )}
        {activePage === 'investigation' && (
          <InvestigationPage selectedTxId={selectedTxId} onSelectTxId={setSelectedTxId} />
        )}
        {activePage === 'model' && <ModelPerformancePage />}
        {activePage === 'system' && <SystemHealthPage />}
      </Layout>

      <TestTxModal
        open={testModalOpen}
        onClose={() => setTestModalOpen(false)}
        onScored={(tx) => {
          setLatestTx(tx);
          setRefreshSignal((s) => s + 1);
        }}
        onInvestigate={handleInvestigate}
      />
    </>
  );
}

export default App;
