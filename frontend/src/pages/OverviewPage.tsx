import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Gauge,
  RefreshCw,
  ShieldAlert,
  TrendingUp,
} from 'lucide-react';
import {
  AmountDistributionChart,
  DecisionDonutChart,
  FraudByCityChart,
  VolumeOverTimeChart,
} from '../charts/DashboardCharts';
import { api } from '../services/api';
import type { DashboardSummary } from '../types/fraud';

interface Props {
  liveTps: number;
  refreshSignal: number;
}

export function OverviewPage({ liveTps, refreshSignal }: Props) {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadSummary = useCallback(async () => {
    try {
      setError(null);
      const data = await api.getDashboardSummary();
      setSummary(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load dashboard summary');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadSummary();
    const timer = window.setInterval(loadSummary, 4000);
    return () => window.clearInterval(timer);
  }, [loadSummary, refreshSignal]);

  if (loading && !summary) {
    return (
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4 animate-pulse">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="panel h-24 bg-navy-800/70" />
        ))}
      </div>
    );
  }

  if (error && !summary) {
    return (
      <div className="panel p-6 text-sm text-rose-300 border-rose-500/30">
        Unable to load dashboard metrics: {error}
      </div>
    );
  }

  const k = summary!.kpis;
  const kpiCards = [
    {
      label: 'Total Transactions',
      value: k.total_transactions.toLocaleString(),
      sub: `${k.transactions_per_second || liveTps} tx/sec live`,
      icon: Activity,
      tone: 'text-sky-400',
    },
    {
      label: 'Approved',
      value: k.approved_transactions.toLocaleString(),
      sub: k.total_transactions ? `${((k.approved_transactions / k.total_transactions) * 100).toFixed(1)}% of traffic` : '0%',
      icon: CheckCircle2,
      tone: 'text-emerald-400',
    },
    {
      label: 'Suspicious / Challenged',
      value: k.challenged_transactions.toLocaleString(),
      sub: 'Step-up OTP required',
      icon: AlertTriangle,
      tone: 'text-amber-400',
    },
    {
      label: 'Blocked Fraud',
      value: k.blocked_transactions.toLocaleString(),
      sub: `${k.fraud_detection_rate.toFixed(1)}% simulated recall`,
      icon: ShieldAlert,
      tone: 'text-rose-400',
    },
  ];

  return (
    <div className="space-y-5">
      {/* Primary KPI row */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        {kpiCards.map(({ label, value, sub, icon: Icon, tone }) => (
          <div key={label} className="panel p-4 flex items-start justify-between">
            <div>
              <div className="text-xs font-medium text-slate-400">{label}</div>
              <div className="metric-value mt-1.5">{value}</div>
              <div className="text-[11px] text-slate-400 mt-1">{sub}</div>
            </div>
            <div className={`p-2 rounded-lg bg-navy-900 border border-navy-700 ${tone}`}>
              <Icon className="w-4 h-4" />
            </div>
          </div>
        ))}
      </div>

      {/* Secondary operational metrics strip */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="panel px-5 py-3.5 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <TrendingUp className="w-4 h-4 text-sky-400" />
            <div>
              <div className="text-[11px] text-slate-400">Fraud Detection Rate (vs Sim Labels)</div>
              <div className="text-sm font-mono font-semibold text-slate-100">
                {k.fraud_detection_rate.toFixed(2)}% ({k.caught_fraud_count}/{k.labeled_fraud_count})
              </div>
            </div>
          </div>
        </div>
        <div className="panel px-5 py-3.5 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Clock className="w-4 h-4 text-emerald-400" />
            <div>
              <div className="text-[11px] text-slate-400">Avg Scoring Latency</div>
              <div className="text-sm font-mono font-semibold text-slate-100">
                {k.avg_scoring_latency_ms.toFixed(2)} ms
              </div>
            </div>
          </div>
        </div>
        <div className="panel px-5 py-3.5 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Gauge className="w-4 h-4 text-amber-400" />
            <div>
              <div className="text-[11px] text-slate-400">Live Throughput (10s window)</div>
              <div className="text-sm font-mono font-semibold text-slate-100">
                {Math.max(k.transactions_per_second, liveTps).toFixed(2)} tx/s
              </div>
            </div>
          </div>
          <button onClick={loadSummary} className="btn-secondary !p-1.5" title="Refresh now">
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Main charts grid */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-5">
        <div className="panel xl:col-span-2">
          <div className="panel-header">
            <h2 className="panel-title">Transaction Volume &amp; Suspicious Activity Over Time</h2>
            <span className="text-[11px] text-slate-400">Recent window</span>
          </div>
          <div className="p-4">
            <VolumeOverTimeChart data={summary!.volume_over_time} />
          </div>
        </div>

        <div className="panel">
          <div className="panel-header">
            <h2 className="panel-title">Decision Distribution</h2>
            <span className="text-[11px] text-slate-400">Hybrid engine</span>
          </div>
          <div className="p-4">
            <DecisionDonutChart data={summary!.decision_distribution} />
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
        <div className="panel">
          <div className="panel-header">
            <h2 className="panel-title">Fraud Trends by Location</h2>
            <span className="text-[11px] text-slate-400">Top cities by flagged volume</span>
          </div>
          <div className="p-4">
            <FraudByCityChart data={summary!.fraud_by_city} />
          </div>
        </div>

        <div className="panel">
          <div className="panel-header">
            <h2 className="panel-title">Transaction Amount Distribution (INR)</h2>
            <span className="text-[11px] text-slate-400">Approved vs flagged</span>
          </div>
          <div className="p-4">
            <AmountDistributionChart data={summary!.amount_distribution} />
          </div>
        </div>
      </div>
    </div>
  );
}
