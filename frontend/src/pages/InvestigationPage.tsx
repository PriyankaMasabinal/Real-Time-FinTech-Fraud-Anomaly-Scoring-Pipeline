import { useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { MapPin, Search, Shield, Smartphone, User } from 'lucide-react';
import { DecisionBadge, ProbabilityBar, RiskBadge } from '../components/Badges';
import { api, formatDateTime, formatINR } from '../services/api';
import type { TransactionDetailResponse } from '../types/fraud';

interface Props {
  selectedTxId: string | null;
  onSelectTxId: (txId: string) => void;
}

export function InvestigationPage({ selectedTxId, onSelectTxId }: Props) {
  const [searchId, setSearchId] = useState(selectedTxId || '');
  const [detail, setDetail] = useState<TransactionDetailResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadTransaction = async (id: string) => {
    if (!id.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.getTransactionDetail(id.trim());
      setDetail(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Transaction not found');
      setDetail(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (selectedTxId) {
      setSearchId(selectedTxId);
      loadTransaction(selectedTxId);
    } else {
      // Load the latest suspicious or recent transaction automatically so the page is immediately informative
      api
        .getTransactions({ limit: 1 })
        .then((res) => {
          if (res.items.length > 0) {
            const firstId = res.items[0].transaction_id;
            setSearchId(firstId);
            onSelectTxId(firstId);
          }
        })
        .catch(() => {});
    }
  }, [selectedTxId]);

  const tx = detail?.transaction;
  const contribData = (tx?.contributing_features || []).map((c) => ({
    feature: c.feature,
    contribution: Number(c.contribution.toFixed(3)),
    value: c.value,
  }));

  return (
    <div className="space-y-5">
      {/* Lookup bar */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSelectTxId(searchId);
          loadTransaction(searchId);
        }}
        className="panel p-4 flex items-center gap-3"
      >
        <div className="relative flex-1 max-w-md">
          <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-2.5" />
          <input
            value={searchId}
            onChange={(e) => setSearchId(e.target.value)}
            placeholder="Enter Transaction ID (e.g. TXN-...)"
            className="input-dark w-full pl-9 py-2 font-mono"
          />
        </div>
        <button type="submit" className="btn-primary">Investigate Transaction</button>
      </form>

      {loading && <div className="panel p-10 text-center text-sm text-slate-400">Loading investigation dossier...</div>}
      {error && <div className="panel p-6 text-sm text-rose-300 border-rose-500/30">{error}</div>}

      {!loading && tx && detail && (
        <div className="space-y-5">
          {/* Header Dossier */}
          <div className="panel p-5 flex flex-wrap items-start justify-between gap-4">
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2.5">
                <h2 className="text-lg font-mono font-semibold text-slate-50">{tx.transaction_id}</h2>
                <DecisionBadge decision={tx.decision} />
                <RiskBadge level={tx.risk_level} />
                {tx.is_late_event && (
                  <span className="px-2 py-0.5 rounded bg-amber-500/15 border border-amber-500/30 text-[10px] font-semibold text-amber-300">
                    LATE EVENT
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-300 max-w-3xl leading-relaxed">{tx.decision_explanation}</p>
              <div className="text-[11px] text-slate-400 flex flex-wrap gap-x-4 gap-y-1 pt-1">
                <span>Model: <strong className="font-mono text-slate-200">{tx.model_version}</strong></span>
                <span>Timestamp: <strong className="font-mono text-slate-200">{formatDateTime(tx.timestamp)}</strong></span>
                <span>Total Latency: <strong className="font-mono text-sky-300">{tx.latency.total_latency_ms.toFixed(2)} ms</strong></span>
                <span>Simulated Label: <strong className="text-slate-200">
                  {tx.is_fraud_simulated === true ? `Fraud (${tx.fraud_scenario})` : tx.is_fraud_simulated === false ? 'Legitimate' : 'Unlabeled'}
                </strong></span>
              </div>
            </div>

            <div className="text-right space-y-1">
              <div className="text-2xl font-mono font-semibold text-slate-50">{formatINR(tx.amount)}</div>
              <div className="text-xs text-slate-400">{tx.payment_method} · {tx.merchant_category}</div>
              <div className="text-[11px] font-mono text-slate-400">{tx.location || tx.city}</div>
            </div>
          </div>

          {/* Score Decomposition + User Baseline */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
            <div className="panel p-5 space-y-4">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <Shield className="w-4 h-4 text-sky-400" /> Risk Score Breakdown
              </div>
              <div className="space-y-3 text-xs">
                <div>
                  <div className="flex justify-between mb-1 text-slate-400">
                    <span>XGBoost Fraud Probability</span>
                    <span className="font-mono text-slate-100">{(tx.fraud_probability * 100).toFixed(2)}%</span>
                  </div>
                  <ProbabilityBar value={tx.fraud_probability} />
                </div>
                <div>
                  <div className="flex justify-between mb-1 text-slate-400">
                    <span>Rule Engine Risk Score</span>
                    <span className="font-mono text-slate-100">{(tx.rule_risk_score * 100).toFixed(2)}%</span>
                  </div>
                  <ProbabilityBar value={tx.rule_risk_score} />
                </div>
                <div>
                  <div className="flex justify-between mb-1 text-slate-400">
                    <span>Combined Hybrid Score</span>
                    <span className="font-mono text-slate-100">{(tx.combined_risk_score * 100).toFixed(2)}%</span>
                  </div>
                  <ProbabilityBar value={tx.combined_risk_score} />
                </div>
              </div>
              <div className="grid grid-cols-3 gap-2 pt-2 border-t border-navy-700 text-[11px]">
                <div>
                  <div className="text-slate-400">Redis Fetch</div>
                  <div className="font-mono text-slate-200">{tx.latency.feature_retrieval_ms.toFixed(2)}ms</div>
                </div>
                <div>
                  <div className="text-slate-400">XGBoost</div>
                  <div className="font-mono text-slate-200">{tx.latency.model_inference_ms.toFixed(2)}ms</div>
                </div>
                <div>
                  <div className="text-slate-400">Rules</div>
                  <div className="font-mono text-slate-200">{tx.latency.rule_engine_ms.toFixed(2)}ms</div>
                </div>
              </div>
            </div>

            <div className="panel p-5 space-y-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <User className="w-4 h-4 text-emerald-400" /> User Spending Baseline
              </div>
              <div className="text-xs font-mono text-sky-300">{detail.user_profile.user_id}</div>
              <div className="grid grid-cols-2 gap-3 text-xs">
                <div className="bg-navy-850 p-3 rounded-lg border border-navy-700/70">
                  <div className="text-[10px] text-slate-400">Avg Transaction</div>
                  <div className="font-mono font-semibold text-slate-100 mt-0.5">{formatINR(detail.user_profile.avg_amount)}</div>
                </div>
                <div className="bg-navy-850 p-3 rounded-lg border border-navy-700/70">
                  <div className="text-[10px] text-slate-400">Historical Max</div>
                  <div className="font-mono font-semibold text-slate-100 mt-0.5">{formatINR(detail.user_profile.max_amount)}</div>
                </div>
                <div className="bg-navy-850 p-3 rounded-lg border border-navy-700/70">
                  <div className="text-[10px] text-slate-400">Total Transactions</div>
                  <div className="font-mono font-semibold text-slate-100 mt-0.5">{detail.user_profile.total_transactions}</div>
                </div>
                <div className="bg-navy-850 p-3 rounded-lg border border-navy-700/70">
                  <div className="text-[10px] text-slate-400">Deviation Ratio</div>
                  <div className="font-mono font-semibold text-amber-300 mt-0.5">
                    {tx.feature_snapshot?.amount_deviation_ratio?.toFixed(2) || '1.00'}×
                  </div>
                </div>
              </div>
            </div>

            <div className="panel p-5 space-y-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <Smartphone className="w-4 h-4 text-amber-400" /> Device &amp; Network Context
              </div>
              <div className="space-y-2 text-xs">
                <div className="flex justify-between">
                  <span className="text-slate-400">Device ID</span>
                  <span className="font-mono text-slate-100">{tx.device_id}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-400">IP Address</span>
                  <span className="font-mono text-slate-100">{tx.ip_address}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-400">Known Devices (24h)</span>
                  <span className="font-mono text-slate-100">{tx.feature_snapshot?.unique_devices_24h ?? 1}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-400">Geo Jump Distance</span>
                  <span className="font-mono text-slate-100">{tx.feature_snapshot?.geo_distance_km?.toFixed(0) ?? 0} km</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-400">Implied Speed</span>
                  <span className="font-mono text-amber-300">{tx.feature_snapshot?.geo_velocity_kmh?.toFixed(0) ?? 0} km/h</span>
                </div>
              </div>
              <div className="pt-2 border-t border-navy-700 flex flex-wrap gap-1">
                {detail.user_profile.known_devices.slice(0, 6).map((d) => (
                  <span key={d} className="px-2 py-0.5 rounded bg-navy-900 text-[10px] font-mono text-slate-300 border border-navy-700">
                    {d}
                  </span>
                ))}
              </div>
            </div>
          </div>

          {/* SHAP Contributions + Triggered Rules */}
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
            <div className="panel">
              <div className="panel-header">
                <h3 className="panel-title">ML Feature Contributions (TreeSHAP)</h3>
                <span className="text-[11px] text-slate-400">Red pushes toward fraud · Emerald toward legitimate</span>
              </div>
              <div className="p-4 h-[280px]">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={contribData} layout="vertical" margin={{ left: 30, right: 16 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
                    <XAxis type="number" stroke="#64748B" tick={{ fontSize: 11 }} />
                    <YAxis type="category" dataKey="feature" width={145} stroke="#94A3B8" tick={{ fontSize: 10 }} />
                    <Tooltip
                      contentStyle={{ backgroundColor: '#0F172A', border: '1px solid #334155', borderRadius: 8, fontSize: 12 }}
                    />
                    <Bar dataKey="contribution" radius={[0, 4, 4, 0]}>
                      {contribData.map((entry, idx) => (
                        <Cell key={idx} fill={entry.contribution >= 0 ? '#EF4444' : '#10B981'} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="panel overflow-hidden">
              <div className="panel-header">
                <h3 className="panel-title">Triggered Fraud Rules ({tx.triggered_rules.length})</h3>
                <span className="text-[11px] text-slate-400">Deterministic layer</span>
              </div>
              {tx.triggered_rules.length === 0 ? (
                <div className="p-8 text-center text-xs text-slate-400">
                  No deterministic fraud rules triggered for this transaction.
                </div>
              ) : (
                <div className="divide-y divide-navy-700/60">
                  {tx.triggered_rules.map((r) => (
                    <div key={r.rule_id} className="p-4 space-y-1">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-semibold text-amber-300">{r.name}</span>
                        <span className="text-[11px] font-mono text-slate-300">Weight +{r.weight.toFixed(2)}</span>
                      </div>
                      <p className="text-[11px] text-slate-400">{r.description}</p>
                      <div className="text-[11px] font-mono text-slate-200">
                        Observed: <span className="text-rose-300">{r.observed_value}</span> · Threshold: {r.threshold_value}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Geo Trail & Recent Activity */}
          <div className="grid grid-cols-1 xl:grid-cols-3 gap-5">
            <div className="panel p-5 space-y-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <MapPin className="w-4 h-4 text-sky-400" /> Geographical Timeline
              </div>
              <div className="space-y-2.5 max-h-[260px] overflow-y-auto pr-1">
                {detail.geo_trail.slice(-10).reverse().map((g) => (
                  <div key={g.transaction_id} className="flex items-center justify-between text-xs border-l-2 border-sky-500/40 pl-3 py-1">
                    <div>
                      <div className="font-medium text-slate-100">{g.city}</div>
                      <div className="text-[10px] font-mono text-slate-400">{formatDateTime(g.timestamp)} · {g.device_id}</div>
                    </div>
                    <DecisionBadge decision={g.decision} />
                  </div>
                ))}
              </div>
            </div>

            <div className="panel xl:col-span-2 overflow-hidden">
              <div className="panel-header">
                <h3 className="panel-title">Recent Activity for {detail.user_profile.user_id}</h3>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-navy-700 bg-navy-850/70 text-[10px] uppercase text-slate-400">
                      <th className="py-2 px-4">Transaction ID</th>
                      <th className="py-2 px-3">Amount</th>
                      <th className="py-2 px-3">City</th>
                      <th className="py-2 px-3">Time</th>
                      <th className="py-2 px-3">Decision</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-navy-700/60">
                    {detail.recent_activity.slice(0, 10).map((r) => (
                      <tr
                        key={r.transaction_id}
                        onClick={() => onSelectTxId(r.transaction_id)}
                        className="hover:bg-navy-750/70 cursor-pointer"
                      >
                        <td className="py-2 px-4 font-mono text-sky-300">{r.transaction_id}</td>
                        <td className="py-2 px-3 font-mono text-slate-100">{formatINR(r.amount)}</td>
                        <td className="py-2 px-3 text-slate-300">{r.city}</td>
                        <td className="py-2 px-3 font-mono text-slate-400">{formatDateTime(r.timestamp)}</td>
                        <td className="py-2 px-3"><DecisionBadge decision={r.decision} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
