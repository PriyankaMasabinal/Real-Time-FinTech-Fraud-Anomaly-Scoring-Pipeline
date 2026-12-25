import { useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Save, Upload } from 'lucide-react';
import { CurveLineChart } from '../charts/DashboardCharts';
import { api } from '../services/api';
import type { ModelMetadata, ThresholdConfig } from '../types/fraud';

export function ModelPerformancePage() {
  const [meta, setMeta] = useState<ModelMetadata | null>(null);
  const [thresholds, setThresholds] = useState<ThresholdConfig>({
    challenge_threshold: 0.4,
    block_threshold: 0.75,
    ml_weight: 0.65,
    rule_weight: 0.35,
  });
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [useSmote, setUseSmote] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    try {
      const m = await api.getModelMetrics();
      setMeta(m);
      if (m.active_thresholds) setThresholds(m.active_thresholds);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load model metrics');
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleSaveThresholds = async () => {
    setSaving(true);
    setNotice(null);
    setError(null);
    try {
      await api.updateThresholds(thresholds);
      setNotice('Decision thresholds updated live in the scoring engine.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update thresholds');
    } finally {
      setSaving(false);
    }
  };

  const handleCsvUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setNotice(null);
    setError(null);
    try {
      const res = await api.uploadAndTrain(file, useSmote);
      setMeta(res.metadata);
      setNotice(`Retrained successfully! Active model: ${res.metadata.selected_model} (${res.metadata.version})`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'CSV training failed');
    } finally {
      setUploading(false);
      e.target.value = '';
    }
  };

  if (error && !meta) {
    return <div className="panel p-6 text-sm text-rose-300">{error}</div>;
  }
  if (!meta) {
    return <div className="panel p-8 text-sm text-slate-400">Loading model evaluation metrics...</div>;
  }

  const m = meta.metrics;
  const cm = m.confusion_matrix;
  const comparisonData = Object.entries(meta.model_comparison).map(([name, vals]) => ({
    name,
    Precision: Number((vals.precision * 100).toFixed(1)),
    Recall: Number((vals.recall * 100).toFixed(1)),
    'F1-Score': Number((vals.f1_score * 100).toFixed(1)),
    'PR-AUC': Number((vals.pr_auc * 100).toFixed(1)),
    'ROC-AUC': Number((vals.roc_auc * 100).toFixed(1)),
  }));

  const metricCards = [
    { label: 'PR-AUC (Primary)', value: m.pr_auc.toFixed(4), desc: 'Imbalanced ranking score' },
    { label: 'ROC-AUC', value: m.roc_auc.toFixed(4), desc: 'Separation capability' },
    { label: 'Fraud Recall', value: `${(m.recall * 100).toFixed(2)}%`, desc: 'Attacks caught' },
    { label: 'Precision', value: `${(m.precision * 100).toFixed(2)}%`, desc: 'Alert purity' },
    { label: 'F1-Score', value: m.f1_score.toFixed(4), desc: 'Harmonic mean' },
    { label: 'Accuracy', value: `${(m.accuracy * 100).toFixed(2)}%`, desc: 'Reference only' },
  ];

  return (
    <div className="space-y-5">
      {/* Champion banner */}
      <div className="panel p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="text-[11px] uppercase tracking-wider text-sky-400 font-semibold">Champion Model</div>
          <h2 className="text-xl font-semibold text-slate-50 mt-0.5">{meta.selected_model}</h2>
          <p className="text-xs text-slate-400 mt-1">
            Version <span className="font-mono text-slate-200">{meta.version}</span> · Split: <span className="font-mono">{meta.split_method}</span> · Strategy: {meta.imbalance_strategy}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={useSmote}
              onChange={(e) => setUseSmote(e.target.checked)}
              className="rounded border-navy-600 bg-navy-900"
            />
            Use SMOTE
          </label>
          <label className="btn-primary cursor-pointer">
            <Upload className="w-3.5 h-3.5" />
            {uploading ? 'Training...' : 'Upload CSV & Retrain'}
            <input type="file" accept=".csv" onChange={handleCsvUpload} className="hidden" disabled={uploading} />
          </label>
        </div>
      </div>

      {notice && <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-300">{notice}</div>}
      {error && <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-300">{error}</div>}

      {/* Metrics row */}
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-4">
        {metricCards.map((c) => (
          <div key={c.label} className="panel p-4">
            <div className="text-[11px] text-slate-400">{c.label}</div>
            <div className="text-xl font-mono font-semibold text-slate-50 mt-1">{c.value}</div>
            <div className="text-[10px] text-slate-500 mt-1">{c.desc}</div>
          </div>
        ))}
      </div>

      {/* Model Comparison & Confusion Matrix */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-5">
        <div className="panel xl:col-span-2">
          <div className="panel-header">
            <h3 className="panel-title">Model Comparison (%)</h3>
            <span className="text-[11px] text-slate-400">Held-out test set ({meta.test_samples.toLocaleString()} tx, {meta.test_fraud_count} fraud)</span>
          </div>
          <div className="p-4 h-[270px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={comparisonData} margin={{ top: 8, right: 16, left: -12, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
                <XAxis dataKey="name" stroke="#94A3B8" tick={{ fontSize: 11 }} />
                <YAxis domain={[50, 100]} stroke="#64748B" tick={{ fontSize: 11 }} />
                <Tooltip contentStyle={{ backgroundColor: '#0F172A', border: '1px solid #334155', borderRadius: 8, fontSize: 12 }} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Bar dataKey="PR-AUC" fill="#38BDF8" radius={[3, 3, 0, 0]} />
                <Bar dataKey="Recall" fill="#10B981" radius={[3, 3, 0, 0]} />
                <Bar dataKey="Precision" fill="#F59E0B" radius={[3, 3, 0, 0]} />
                <Bar dataKey="F1-Score" fill="#94A3B8" radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="panel p-5 space-y-4">
          <h3 className="panel-title">Confusion Matrix (Threshold {m.threshold})</h3>
          <div className="grid grid-cols-2 gap-3 text-center">
            <div className="rounded-xl bg-emerald-500/10 border border-emerald-500/25 p-4">
              <div className="text-[10px] uppercase text-emerald-300">True Negative</div>
              <div className="text-2xl font-mono font-semibold text-slate-50 mt-1">{cm.tn.toLocaleString()}</div>
              <div className="text-[10px] text-slate-400">Legit → Approve</div>
            </div>
            <div className="rounded-xl bg-amber-500/10 border border-amber-500/25 p-4">
              <div className="text-[10px] uppercase text-amber-300">False Positive</div>
              <div className="text-2xl font-mono font-semibold text-slate-50 mt-1">{cm.fp.toLocaleString()}</div>
              <div className="text-[10px] text-slate-400">Legit → Flagged</div>
            </div>
            <div className="rounded-xl bg-rose-500/10 border border-rose-500/25 p-4">
              <div className="text-[10px] uppercase text-rose-300">False Negative</div>
              <div className="text-2xl font-mono font-semibold text-slate-50 mt-1">{cm.fn.toLocaleString()}</div>
              <div className="text-[10px] text-slate-400">Fraud → Missed</div>
            </div>
            <div className="rounded-xl bg-sky-500/12 border border-sky-500/30 p-4">
              <div className="text-[10px] uppercase text-sky-300">True Positive</div>
              <div className="text-2xl font-mono font-semibold text-slate-50 mt-1">{cm.tp.toLocaleString()}</div>
              <div className="text-[10px] text-slate-400">Fraud → Caught</div>
            </div>
          </div>
          <div className="text-[11px] text-slate-400 pt-1">
            Class Imbalance: <strong className="text-slate-200">{meta.eda.imbalance_ratio}:1</strong> ({(meta.eda.fraud_rate * 100).toFixed(2)}% fraud in {meta.eda.clean_rows.toLocaleString()} clean rows).
          </div>
        </div>
      </div>

      {/* ROC & PR Curves */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
        <div className="panel">
          <div className="panel-header">
            <h3 className="panel-title">Precision-Recall Curve (PR-AUC {m.pr_auc.toFixed(4)})</h3>
          </div>
          <div className="p-4">
            <CurveLineChart data={m.pr_curve} xLabel="Recall" yLabel="Precision" color="#38BDF8" />
          </div>
        </div>
        <div className="panel">
          <div className="panel-header">
            <h3 className="panel-title">ROC Curve (ROC-AUC {m.roc_auc.toFixed(4)})</h3>
          </div>
          <div className="p-4">
            <CurveLineChart data={m.roc_curve} xLabel="False Positive Rate" yLabel="True Positive Rate" color="#10B981" />
          </div>
        </div>
      </div>

      {/* Feature Importance + Threshold Tuner */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-5">
        <div className="panel xl:col-span-2">
          <div className="panel-header">
            <h3 className="panel-title">Top Feature Importances</h3>
            <span className="text-[11px] text-slate-400">Normalized gain importance</span>
          </div>
          <div className="p-4 h-[300px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={meta.feature_importance.slice(0, 12)} layout="vertical" margin={{ left: 30, right: 20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
                <XAxis type="number" stroke="#64748B" tick={{ fontSize: 11 }} />
                <YAxis type="category" dataKey="feature" width={145} stroke="#94A3B8" tick={{ fontSize: 11 }} />
                <Tooltip contentStyle={{ backgroundColor: '#0F172A', border: '1px solid #334155', borderRadius: 8, fontSize: 12 }} />
                <Bar dataKey="importance" fill="#0EA5E9" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="panel p-5 space-y-4">
          <h3 className="panel-title">Live Decision Thresholds</h3>
          <p className="text-xs text-slate-400">Adjust live hybrid scoring cutoffs applied immediately by the FastAPI engine.</p>

          <label className="block space-y-1.5 text-xs">
            <div className="flex justify-between">
              <span className="text-amber-300">CHALLENGE Threshold</span>
              <span className="font-mono text-slate-100">{thresholds.challenge_threshold.toFixed(2)}</span>
            </div>
            <input
              type="range"
              min="0.15"
              max="0.75"
              step="0.01"
              value={thresholds.challenge_threshold}
              onChange={(e) => setThresholds({ ...thresholds, challenge_threshold: parseFloat(e.target.value) })}
              className="w-full accent-amber-400"
            />
          </label>

          <label className="block space-y-1.5 text-xs">
            <div className="flex justify-between">
              <span className="text-rose-300">BLOCK Threshold</span>
              <span className="font-mono text-slate-100">{thresholds.block_threshold.toFixed(2)}</span>
            </div>
            <input
              type="range"
              min="0.35"
              max="0.95"
              step="0.01"
              value={thresholds.block_threshold}
              onChange={(e) => setThresholds({ ...thresholds, block_threshold: parseFloat(e.target.value) })}
              className="w-full accent-rose-500"
            />
          </label>

          <label className="block space-y-1.5 text-xs">
            <div className="flex justify-between">
              <span className="text-sky-300">ML Weight vs Rule Weight</span>
              <span className="font-mono text-slate-100">
                {(thresholds.ml_weight * 100).toFixed(0)}% / {(thresholds.rule_weight * 100).toFixed(0)}%
              </span>
            </div>
            <input
              type="range"
              min="0.2"
              max="0.9"
              step="0.05"
              value={thresholds.ml_weight}
              onChange={(e) => {
                const ml = parseFloat(e.target.value);
                setThresholds({ ...thresholds, ml_weight: ml, rule_weight: Number((1 - ml).toFixed(2)) });
              }}
              className="w-full accent-sky-400"
            />
          </label>

          <button onClick={handleSaveThresholds} disabled={saving} className="btn-primary w-full">
            <Save className="w-3.5 h-3.5" />
            {saving ? 'Applying...' : 'Apply Live Thresholds'}
          </button>
        </div>
      </div>
    </div>
  );
}
