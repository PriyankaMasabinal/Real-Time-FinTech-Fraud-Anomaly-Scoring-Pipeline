import { useCallback, useEffect, useState } from 'react';
import { Pause, Play, RefreshCw, Search } from 'lucide-react';
import { DecisionBadge, ProbabilityBar, RiskBadge } from '../components/Badges';
import { api, formatDateTime, formatINR } from '../services/api';
import type { TransactionItem } from '../types/fraud';

interface Props {
  incomingTx: TransactionItem | null;
  onInvestigate: (txId: string) => void;
}

export function LiveMonitorPage({ incomingTx, onInvestigate }: Props) {
  const [rows, setRows] = useState<TransactionItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [paused, setPaused] = useState(false);

  const [decisionFilter, setDecisionFilter] = useState('ALL');
  const [riskFilter, setRiskFilter] = useState('ALL');
  const [cityFilter, setCityFilter] = useState('');
  const [searchFilter, setSearchFilter] = useState('');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');

  const fetchHistory = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getTransactions({
        decision: decisionFilter,
        risk_level: riskFilter,
        city: cityFilter,
        search: searchFilter,
        start_date: startDate ? new Date(startDate).toISOString() : undefined,
        end_date: endDate ? new Date(endDate).toISOString() : undefined,
        limit: 80,
      });
      setRows(res.items);
      setTotal(res.total);
    } finally {
      setLoading(false);
    }
  }, [decisionFilter, riskFilter, cityFilter, searchFilter, startDate, endDate]);

  useEffect(() => {
    fetchHistory();
  }, [fetchHistory]);

  // Prepend live WebSocket events if not paused and matching filters
  useEffect(() => {
    if (!incomingTx || paused) return;
    if (decisionFilter !== 'ALL' && incomingTx.decision !== decisionFilter) return;
    if (riskFilter !== 'ALL' && incomingTx.risk_level !== riskFilter) return;
    if (cityFilter && !incomingTx.city.toLowerCase().includes(cityFilter.toLowerCase())) return;
    if (
      searchFilter &&
      !incomingTx.transaction_id.toLowerCase().includes(searchFilter.toLowerCase()) &&
      !incomingTx.user_id.toLowerCase().includes(searchFilter.toLowerCase())
    ) {
      return;
    }

    setRows((prev) => {
      if (prev.some((r) => r.transaction_id === incomingTx.transaction_id)) return prev;
      return [incomingTx, ...prev].slice(0, 120);
    });
    setTotal((t) => t + 1);
  }, [incomingTx, paused, decisionFilter, riskFilter, cityFilter, searchFilter]);

  return (
    <div className="space-y-4">
      {/* Filter bar */}
      <div className="panel p-4 flex flex-wrap items-end gap-3">
        <div className="flex-1 min-w-[180px]">
          <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">Search ID / User / Device</label>
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
            <input
              value={searchFilter}
              onChange={(e) => setSearchFilter(e.target.value)}
              placeholder="TXN-... or USR-..."
              className="input-dark w-full pl-8"
            />
          </div>
        </div>
        <div>
          <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">Decision</label>
          <select value={decisionFilter} onChange={(e) => setDecisionFilter(e.target.value)} className="input-dark">
            <option value="ALL">All Decisions</option>
            <option value="APPROVE">APPROVE</option>
            <option value="CHALLENGE">CHALLENGE</option>
            <option value="BLOCK">BLOCK</option>
          </select>
        </div>
        <div>
          <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">Risk Level</label>
          <select value={riskFilter} onChange={(e) => setRiskFilter(e.target.value)} className="input-dark">
            <option value="ALL">All Levels</option>
            <option value="LOW">LOW</option>
            <option value="MEDIUM">MEDIUM</option>
            <option value="HIGH">HIGH</option>
            <option value="CRITICAL">CRITICAL</option>
          </select>
        </div>
        <div>
          <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">City</label>
          <input
            value={cityFilter}
            onChange={(e) => setCityFilter(e.target.value)}
            placeholder="e.g. Mumbai"
            className="input-dark w-32"
          />
        </div>
        <div>
          <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">From</label>
          <input type="datetime-local" value={startDate} onChange={(e) => setStartDate(e.target.value)} className="input-dark" />
        </div>
        <div>
          <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">To</label>
          <input type="datetime-local" value={endDate} onChange={(e) => setEndDate(e.target.value)} className="input-dark" />
        </div>
        <div className="flex gap-2 ml-auto">
          <button onClick={() => setPaused((p) => !p)} className="btn-secondary">
            {paused ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
            {paused ? 'Resume' : 'Pause'}
          </button>
          <button onClick={fetchHistory} className="btn-secondary">
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Live table */}
      <div className="panel overflow-hidden">
        <div className="panel-header">
          <div className="flex items-center gap-3">
            <h2 className="panel-title">Live Transaction Stream</h2>
            <span className="text-[11px] font-mono text-slate-400">{total.toLocaleString()} matching</span>
          </div>
          <span className="text-[11px] text-slate-400">Click any row to open Transaction Investigation</span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-navy-700 bg-navy-850/70 text-[10px] uppercase tracking-wider text-slate-400">
                <th className="py-2.5 px-4 font-semibold">Transaction ID</th>
                <th className="py-2.5 px-3 font-semibold">User ID</th>
                <th className="py-2.5 px-3 font-semibold">Method</th>
                <th className="py-2.5 px-3 font-semibold text-right">Amount</th>
                <th className="py-2.5 px-3 font-semibold">City</th>
                <th className="py-2.5 px-3 font-semibold">Timestamp</th>
                <th className="py-2.5 px-3 font-semibold">Fraud Prob</th>
                <th className="py-2.5 px-3 font-semibold">Risk</th>
                <th className="py-2.5 px-3 font-semibold">Decision</th>
                <th className="py-2.5 px-3 font-semibold text-right">Latency</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-navy-700/60 text-xs">
              {loading && rows.length === 0 ? (
                <tr>
                  <td colSpan={10} className="py-10 text-center text-slate-400">Loading transactions...</td>
                </tr>
              ) : rows.length === 0 ? (
                <tr>
                  <td colSpan={10} className="py-10 text-center text-slate-400">
                    No transactions yet. Click <strong>Start Simulator</strong> or <strong>Score Test Tx</strong> above to generate live events.
                  </td>
                </tr>
              ) : (
                rows.map((tx) => (
                  <tr
                    key={tx.transaction_id}
                    onClick={() => onInvestigate(tx.transaction_id)}
                    className="row-enter hover:bg-navy-750/70 cursor-pointer transition-colors"
                  >
                    <td className="py-2.5 px-4 font-mono text-sky-300 font-medium whitespace-nowrap">
                      {tx.transaction_id}
                    </td>
                    <td className="py-2.5 px-3 font-mono text-slate-200 whitespace-nowrap">{tx.user_id}</td>
                    <td className="py-2.5 px-3 text-slate-300 whitespace-nowrap">{tx.payment_method}</td>
                    <td className="py-2.5 px-3 font-mono text-slate-100 text-right whitespace-nowrap tabular-nums">
                      {formatINR(tx.amount)}
                    </td>
                    <td className="py-2.5 px-3 text-slate-300 whitespace-nowrap">{tx.city}</td>
                    <td className="py-2.5 px-3 font-mono text-slate-400 whitespace-nowrap">
                      {formatDateTime(tx.timestamp)}
                    </td>
                    <td className="py-2.5 px-3"><ProbabilityBar value={tx.fraud_probability} /></td>
                    <td className="py-2.5 px-3"><RiskBadge level={tx.risk_level} /></td>
                    <td className="py-2.5 px-3"><DecisionBadge decision={tx.decision} /></td>
                    <td className="py-2.5 px-3 font-mono text-slate-400 text-right whitespace-nowrap">
                      {tx.latency.total_latency_ms.toFixed(1)} ms
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
