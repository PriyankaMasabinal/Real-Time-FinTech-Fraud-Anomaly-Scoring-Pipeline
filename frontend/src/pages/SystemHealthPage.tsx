import { useCallback, useEffect, useState } from 'react';
import { Database, Radio, RefreshCw, RotateCcw, Server, Zap } from 'lucide-react';
import { StatusDot } from '../components/Badges';
import { api, formatDateTime } from '../services/api';
import type { AuditLogEntry, DLQEvent, FraudRule, SystemHealth } from '../types/fraud';

export function SystemHealthPage() {
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [dlq, setDlq] = useState<DLQEvent[]>([]);
  const [rules, setRules] = useState<FraudRule[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadAll = useCallback(async () => {
    const [h, d, r, a] = await Promise.all([
      api.getSystemHealth(),
      api.getDLQ(),
      api.getRules(),
      api.getAuditLogs(30),
    ]);
    setHealth(h);
    setDlq(d.items);
    setRules(r.items);
    setAuditLogs(a.items);
  }, []);

  useEffect(() => {
    loadAll();
    const t = window.setInterval(loadAll, 5000);
    return () => window.clearInterval(t);
  }, [loadAll]);

  const handleReplayAll = async () => {
    setBusy(true);
    setNotice(null);
    try {
      const res = await api.replayDLQ({ replay_all_pending: true });
      setNotice(`DLQ Replay finished: ${res.replayed} replayed, ${res.failed} failed.`);
      await loadAll();
    } finally {
      setBusy(false);
    }
  };

  const toggleRule = async (rule: FraudRule) => {
    await api.updateRule(rule.rule_id, { enabled: !rule.enabled });
    await loadAll();
  };

  const updateRuleWeight = async (rule: FraudRule, weight: number) => {
    await api.updateRule(rule.rule_id, { weight });
    await loadAll();
  };

  if (!health) {
    return <div className="panel p-8 text-sm text-slate-400">Loading system telemetry...</div>;
  }

  const m = health.metrics;

  return (
    <div className="space-y-5">
      {notice && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-300">
          {notice}
        </div>
      )}

      {/* Service Health Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4">
        {[
          {
            title: 'PostgreSQL Database',
            status: health.services.database.status,
            icon: Database,
            detail: `${health.counts.total_transactions.toLocaleString()} stored tx (${health.services.database.dialect || 'pg'})`,
          },
          {
            title: 'Redis Feature Store',
            status: health.services.redis.status,
            icon: Zap,
            detail: `${health.services.redis.backend} · ${health.services.redis.ping_ms ?? 0}ms ping · ${health.services.redis.keys_count ?? 0} keys`,
          },
          {
            title: 'Kafka / Redpanda',
            status: health.services.kafka.status,
            icon: Radio,
            detail: `Prod ${m.kafka_messages_produced} · Cons ${m.kafka_messages_consumed}`,
          },
          {
            title: 'Stream Worker',
            status: health.services.worker.status,
            icon: Server,
            detail: `${health.services.worker.worker_id} · ${health.services.worker.processed_count ?? 0} processed`,
          },
        ].map(({ title, status, icon: Icon, detail }) => (
          <div key={title} className="panel p-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-slate-300 flex items-center gap-2">
                <Icon className="w-4 h-4 text-sky-400" /> {title}
              </span>
              <StatusDot status={status} />
            </div>
            <div className="text-[11px] font-mono text-slate-400">{detail}</div>
          </div>
        ))}
      </div>

      {/* Measured Latency & Reliability Telemetry */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
        <div className="panel">
          <div className="panel-header">
            <h3 className="panel-title">Measured Scoring Latency (ms)</h3>
            <button onClick={loadAll} className="btn-secondary !py-1 !px-2">
              <RefreshCw className="w-3 h-3" />
            </button>
          </div>
          <div className="p-4 grid grid-cols-2 sm:grid-cols-4 gap-3 text-center">
            {[
              { label: 'Average', val: m.latency_ms.avg, target: '' },
              { label: 'p50 Median', val: m.latency_ms.p50, target: '' },
              { label: 'p95', val: m.latency_ms.p95, target: '' },
              { label: 'p99', val: m.latency_ms.p99, target: 'target < 50ms' },
            ].map((item) => (
              <div key={item.label} className="rounded-lg bg-navy-850 border border-navy-700 p-3">
                <div className="text-[10px] uppercase text-slate-400">{item.label}</div>
                <div className={`text-xl font-mono font-semibold mt-1 ${item.val > 50 && item.label === 'p99' ? 'text-amber-300' : 'text-slate-50'}`}>
                  {item.val.toFixed(1)}
                </div>
                <div className="text-[10px] text-slate-500">{item.target || 'ms'}</div>
              </div>
            ))}
          </div>
          <div className="px-4 pb-4 grid grid-cols-3 gap-3 text-[11px] font-mono">
            <div className="bg-navy-900 rounded-lg p-2.5 border border-navy-700/60">
              <span className="text-slate-400 block">Redis Feature Avg</span>
              <span className="text-slate-100">{m.feature_retrieval_ms.avg.toFixed(2)} ms</span>
            </div>
            <div className="bg-navy-900 rounded-lg p-2.5 border border-navy-700/60">
              <span className="text-slate-400 block">XGBoost Infer Avg</span>
              <span className="text-slate-100">{m.inference_ms.avg.toFixed(2)} ms</span>
            </div>
            <div className="bg-navy-900 rounded-lg p-2.5 border border-navy-700/60">
              <span className="text-slate-400 block">Rule Engine Avg</span>
              <span className="text-slate-100">{m.rule_engine_ms.avg.toFixed(2)} ms</span>
            </div>
          </div>
        </div>

        <div className="panel">
          <div className="panel-header">
            <h3 className="panel-title">Pipeline Counters &amp; Reliability</h3>
            <span className="text-[11px] font-mono text-slate-400">Uptime {Math.round(m.uptime_sec)}s</span>
          </div>
          <div className="p-4 grid grid-cols-2 sm:grid-cols-3 gap-3 text-xs">
            {[
              { label: 'Events Processed', val: m.events_processed },
              { label: 'Throughput (10s)', val: `${m.tps_10s.toFixed(2)} tx/s` },
              { label: 'Duplicates Blocked', val: m.duplicates_blocked },
              { label: 'Late Events', val: m.late_events_count },
              { label: 'Processing Failures', val: m.processing_failures },
              { label: 'DLQ Pending', val: health.counts.dlq_pending },
            ].map((item) => (
              <div key={item.label} className="rounded-lg bg-navy-850 border border-navy-700 p-3">
                <div className="text-[10px] text-slate-400">{item.label}</div>
                <div className="text-lg font-mono font-semibold text-slate-100 mt-1">{item.val}</div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Dead-Letter Queue */}
      <div className="panel overflow-hidden">
        <div className="panel-header">
          <div>
            <h3 className="panel-title">Dead-Letter Queue (DLQ) — {health.counts.dlq_pending} Pending</h3>
          </div>
          <button
            disabled={busy || health.counts.dlq_pending === 0}
            onClick={handleReplayAll}
            className="btn-primary !py-1.5"
          >
            <RotateCcw className="w-3.5 h-3.5" /> Replay Pending Events
          </button>
        </div>
        {dlq.length === 0 ? (
          <div className="p-6 text-center text-xs text-slate-400">No dead-letter events recorded. All pipeline messages processed cleanly.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-navy-700 bg-navy-850/70 text-[10px] uppercase text-slate-400">
                  <th className="py-2 px-4">ID</th>
                  <th className="py-2 px-3">Transaction ID</th>
                  <th className="py-2 px-3">Error Type</th>
                  <th className="py-2 px-3">Message</th>
                  <th className="py-2 px-3">Retries</th>
                  <th className="py-2 px-3">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-navy-700/60">
                {dlq.map((ev) => (
                  <tr key={ev.id}>
                    <td className="py-2 px-4 font-mono text-slate-400">#{ev.id}</td>
                    <td className="py-2 px-3 font-mono text-slate-200">{ev.transaction_id || '—'}</td>
                    <td className="py-2 px-3 text-rose-300 font-mono">{ev.error_type}</td>
                    <td className="py-2 px-3 text-slate-300 max-w-md truncate">{ev.error_message}</td>
                    <td className="py-2 px-3 font-mono">{ev.retry_count}</td>
                    <td className="py-2 px-3 font-semibold text-amber-300">{ev.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Configurable Fraud Rules + Audit Logs */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
        <div className="panel overflow-hidden">
          <div className="panel-header">
            <h3 className="panel-title">Configurable Rule Engine</h3>
            <span className="text-[11px] text-slate-400">Toggle &amp; weight live</span>
          </div>
          <div className="divide-y divide-navy-700/60 max-h-[340px] overflow-y-auto">
            {rules.map((rule) => (
              <div key={rule.rule_id} className="px-4 py-3 flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-medium text-slate-100">{rule.name}</span>
                    <span className="text-[10px] uppercase px-1.5 py-0.5 rounded bg-navy-900 border border-navy-700 text-slate-400">
                      {rule.category}
                    </span>
                  </div>
                  <div className="text-[11px] text-slate-400 truncate">Threshold: {rule.threshold_value}</div>
                </div>
                <div className="flex items-center gap-3 shrink-0">
                  <input
                    type="number"
                    min="0"
                    max="1"
                    step="0.02"
                    value={rule.weight}
                    onChange={(e) => updateRuleWeight(rule, parseFloat(e.target.value) || 0)}
                    className="input-dark w-16 text-center font-mono"
                    title="Rule weight"
                  />
                  <button
                    onClick={() => toggleRule(rule)}
                    className={`px-2.5 py-1 rounded-md text-[10px] font-semibold border transition-colors ${
                      rule.enabled
                        ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                        : 'bg-navy-900 text-slate-500 border-navy-700'
                    }`}
                  >
                    {rule.enabled ? 'ON' : 'OFF'}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="panel overflow-hidden">
          <div className="panel-header">
            <h3 className="panel-title">Recent Audit Logs</h3>
          </div>
          <div className="divide-y divide-navy-700/60 max-h-[340px] overflow-y-auto">
            {auditLogs.length === 0 ? (
              <div className="p-6 text-center text-xs text-slate-400">No audit events yet.</div>
            ) : (
              auditLogs.map((log) => (
                <div key={log.id} className="px-4 py-2.5 flex items-center justify-between gap-2 text-xs">
                  <div className="min-w-0">
                    <div className="font-mono text-[11px] text-sky-300">{log.event_type}</div>
                    <div className="text-[10px] text-slate-400 truncate">
                      {log.entity_id || 'system'} · actor: {log.actor}
                    </div>
                  </div>
                  <span className="text-[10px] font-mono text-slate-500 shrink-0">{formatDateTime(log.created_at)}</span>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
