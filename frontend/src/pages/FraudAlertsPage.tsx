import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, Check, Eye, RefreshCw, ShieldAlert, XCircle } from 'lucide-react';
import { DecisionBadge, ProbabilityBar, RiskBadge } from '../components/Badges';
import { api, formatDateTime, formatINR } from '../services/api';
import type { TransactionItem } from '../types/fraud';

interface Props {
  refreshSignal: number;
  onInvestigate: (txId: string) => void;
}

export function FraudAlertsPage({ refreshSignal, onInvestigate }: Props) {
  const [alerts, setAlerts] = useState<TransactionItem[]>([]);
  const [filter, setFilter] = useState<'ALL' | 'BLOCK' | 'CHALLENGE'>('ALL');
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);

  const loadAlerts = useCallback(async () => {
    try {
      const res = await api.getFraudAlerts(filter, 100);
      setAlerts(res.items);
    } finally {
      setLoading(false);
    }
  }, [filter]);

  useEffect(() => {
    loadAlerts();
    const timer = window.setInterval(loadAlerts, 5000);
    return () => window.clearInterval(timer);
  }, [loadAlerts, refreshSignal]);

  const handleOverride = async (txId: string, decision: 'APPROVE' | 'BLOCK') => {
    setBusyId(txId);
    try {
      await api.overrideTransaction(
        txId,
        decision,
        decision === 'APPROVE' ? 'Analyst confirmed legitimate transaction.' : 'Analyst confirmed fraudulent pattern.'
      );
      await loadAlerts();
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className="panel p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          {(['ALL', 'BLOCK', 'CHALLENGE'] as const).map((tab) => (
            <button
              key={tab}
              onClick={() => setFilter(tab)}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
                filter === tab
                  ? 'bg-sky-500/15 border-sky-500/35 text-sky-300'
                  : 'bg-navy-850 border-navy-700 text-slate-400 hover:text-slate-200'
              }`}
            >
              {tab === 'ALL' ? 'All Alerts' : tab}
            </button>
          ))}
          <span className="text-xs font-mono text-slate-400 ml-2">{alerts.length} active</span>
        </div>

        <button onClick={loadAlerts} className="btn-secondary">
          <RefreshCw className="w-3.5 h-3.5" /> Refresh Queue
        </button>
      </div>

      {loading && alerts.length === 0 ? (
        <div className="panel p-10 text-center text-sm text-slate-400">Loading fraud alerts...</div>
      ) : alerts.length === 0 ? (
        <div className="panel p-10 text-center text-sm text-slate-400">
          No suspicious alerts flagged yet. Run the simulator to generate realistic fraud scenarios.
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {alerts.map((alert) => (
            <div key={alert.transaction_id} className="panel p-4 space-y-3 hover:border-navy-600 transition-colors">
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-center gap-2.5">
                  <div
                    className={`p-2 rounded-lg border ${
                      alert.decision === 'BLOCK'
                        ? 'bg-rose-500/10 border-rose-500/25 text-rose-400'
                        : 'bg-amber-500/10 border-amber-500/25 text-amber-400'
                    }`}
                  >
                    {alert.decision === 'BLOCK' ? (
                      <ShieldAlert className="w-4 h-4" />
                    ) : (
                      <AlertTriangle className="w-4 h-4" />
                    )}
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs font-semibold text-slate-100">{alert.transaction_id}</span>
                      <DecisionBadge decision={alert.decision} />
                      <RiskBadge level={alert.risk_level} />
                    </div>
                    <div className="text-[11px] text-slate-400 mt-0.5">
                      {alert.user_id} · {alert.city} · {alert.payment_method} · {formatDateTime(alert.timestamp)}
                    </div>
                  </div>
                </div>
                <div className="text-right">
                  <div className="font-mono text-sm font-semibold text-slate-100">{formatINR(alert.amount)}</div>
                  <div className="text-[10px] text-slate-400">
                    {alert.is_fraud_simulated === true
                      ? `Sim Label: Fraud (${alert.fraud_scenario || 'scenario'})`
                      : alert.is_fraud_simulated === false
                      ? 'Sim Label: Legitimate'
                      : 'Unlabeled live event'}
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3 text-xs bg-navy-850 rounded-lg p-2.5 border border-navy-700/70">
                <div>
                  <span className="text-[10px] text-slate-400 block mb-1">Combined Risk Score</span>
                  <ProbabilityBar value={alert.combined_risk_score} />
                </div>
                <div>
                  <span className="text-[10px] text-slate-400 block mb-1">XGBoost Probability</span>
                  <ProbabilityBar value={alert.fraud_probability} />
                </div>
              </div>

              <p className="text-xs text-slate-300 leading-relaxed">{alert.decision_explanation}</p>

              {alert.triggered_rules.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {alert.triggered_rules.map((r) => (
                    <span
                      key={r.rule_id}
                      className="px-2 py-0.5 rounded bg-navy-900 border border-navy-600 text-[10px] font-medium text-amber-300"
                      title={r.description}
                    >
                      {r.name} ({r.observed_value})
                    </span>
                  ))}
                </div>
              )}

              <div className="text-[11px] text-sky-300/90 bg-sky-500/8 border border-sky-500/20 rounded-lg px-3 py-1.5">
                <strong>Recommended:</strong> {alert.recommended_action}
              </div>

              <div className="flex items-center justify-between pt-1">
                <div className="text-[11px] text-slate-400">
                  {alert.analyst_override && (
                    <span className="text-sky-300 font-medium">
                      Analyst override: {alert.analyst_override}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    disabled={busyId === alert.transaction_id}
                    onClick={() => handleOverride(alert.transaction_id, 'APPROVE')}
                    className="btn-secondary !py-1 !px-2.5 text-emerald-300 hover:border-emerald-500/40"
                  >
                    <Check className="w-3 h-3" /> False Positive
                  </button>
                  <button
                    disabled={busyId === alert.transaction_id}
                    onClick={() => handleOverride(alert.transaction_id, 'BLOCK')}
                    className="btn-danger !py-1 !px-2.5"
                  >
                    <XCircle className="w-3 h-3" /> Confirm Fraud
                  </button>
                  <button onClick={() => onInvestigate(alert.transaction_id)} className="btn-primary !py-1 !px-2.5">
                    <Eye className="w-3 h-3" /> Investigate
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
