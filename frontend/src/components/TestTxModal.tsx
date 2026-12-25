import { useState } from 'react';
import { X, Send, CheckCircle2, AlertTriangle, ShieldAlert } from 'lucide-react';
import { api, formatINR } from '../services/api';
import type { TransactionItem } from '../types/fraud';
import { DecisionBadge } from './Badges';

interface Props {
  open: boolean;
  onClose: () => void;
  onScored: (tx: TransactionItem) => void;
  onInvestigate: (txId: string) => void;
}

const CITIES = ['Mumbai', 'Delhi', 'Bengaluru', 'Hyderabad', 'Chennai', 'Kolkata', 'Pune', 'Dubai', 'Singapore', 'London'];
const CATEGORIES = ['grocery', 'retail', 'dining', 'travel', 'electronics', 'crypto_exchange', 'jewelry', 'international_wire', 'gaming', 'p2p_transfer'];

export function TestTxModal({ open, onClose, onScored, onInvestigate }: Props) {
  const [userId, setUserId] = useState('USR-00042');
  const [amount, setAmount] = useState('42500');
  const [city, setCity] = useState('Dubai');
  const [deviceId, setDeviceId] = useState('DEV-ROGUE-9911');
  const [category, setCategory] = useState('crypto_exchange');
  const [method, setMethod] = useState('UPI');
  const [status, setStatus] = useState('SUCCESS');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<TransactionItem | null>(null);

  if (!open) return null;

  const applyPreset = (preset: 'normal' | 'spike' | 'foreign') => {
    setResult(null);
    if (preset === 'normal') {
      setUserId('USR-00010');
      setAmount('850');
      setCity('Mumbai');
      setDeviceId('DEV-00010-A');
      setCategory('grocery');
      setMethod('UPI');
      setStatus('SUCCESS');
    } else if (preset === 'spike') {
      setUserId('USR-00042');
      setAmount('98000');
      setCity('Delhi');
      setDeviceId('DEV-NEW-777');
      setCategory('jewelry');
      setMethod('CREDIT_CARD');
      setStatus('SUCCESS');
    } else {
      setUserId('USR-00042');
      setAmount('65000');
      setCity('Dubai');
      setDeviceId('DEV-ROGUE-8841');
      setCategory('crypto_exchange');
      setMethod('CREDIT_CARD');
      setStatus('FAILED');
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const txId = `TXN-TEST-${Math.random().toString(16).slice(2, 10).toUpperCase()}`;
      const res = await api.scoreTransaction({
        transaction_id: txId,
        user_id: userId.trim(),
        amount: parseFloat(amount),
        currency: 'INR',
        city,
        device_id: deviceId.trim(),
        merchant_category: category,
        payment_method: method,
        transaction_status: status,
        transaction_type: 'TRANSFER',
        ip_address: city === 'Dubai' ? '185.22.14.9' : '103.42.19.12',
        timestamp: new Date().toISOString(),
      });
      setResult(res);
      onScored(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to score transaction');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
      <div className="panel w-full max-w-xl overflow-hidden">
        <div className="panel-header">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">Submit Live Transaction for Scoring</h2>
            <p className="text-xs text-slate-400">Hits POST /api/v1/transactions/score with real Redis + XGBoost + Rule Engine</p>
          </div>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-200 p-1 rounded-lg hover:bg-navy-700">
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          <div className="flex flex-wrap gap-2">
            <span className="text-[11px] text-slate-400 self-center mr-1">Presets:</span>
            <button type="button" onClick={() => applyPreset('normal')} className="btn-secondary !py-1 !px-2.5">Normal Grocery</button>
            <button type="button" onClick={() => applyPreset('spike')} className="btn-secondary !py-1 !px-2.5">High-Value Spike</button>
            <button type="button" onClick={() => applyPreset('foreign')} className="btn-secondary !py-1 !px-2.5">Foreign Crypto Risk</button>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="text-[11px] text-slate-400">User ID</span>
              <input value={userId} onChange={(e) => setUserId(e.target.value)} className="input-dark w-full font-mono" required />
            </label>
            <label className="block space-y-1">
              <span className="text-[11px] text-slate-400">Amount (INR)</span>
              <input type="number" min="1" step="any" value={amount} onChange={(e) => setAmount(e.target.value)} className="input-dark w-full font-mono" required />
            </label>
            <label className="block space-y-1">
              <span className="text-[11px] text-slate-400">City</span>
              <select value={city} onChange={(e) => setCity(e.target.value)} className="input-dark w-full">
                {CITIES.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </label>
            <label className="block space-y-1">
              <span className="text-[11px] text-slate-400">Device ID</span>
              <input value={deviceId} onChange={(e) => setDeviceId(e.target.value)} className="input-dark w-full font-mono" required />
            </label>
            <label className="block space-y-1">
              <span className="text-[11px] text-slate-400">Merchant Category</span>
              <select value={category} onChange={(e) => setCategory(e.target.value)} className="input-dark w-full">
                {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </label>
            <label className="block space-y-1">
              <span className="text-[11px] text-slate-400">Method / Status</span>
              <div className="flex gap-2">
                <select value={method} onChange={(e) => setMethod(e.target.value)} className="input-dark w-full">
                  <option value="UPI">UPI</option>
                  <option value="CREDIT_CARD">CREDIT_CARD</option>
                  <option value="DEBIT_CARD">DEBIT_CARD</option>
                </select>
                <select value={status} onChange={(e) => setStatus(e.target.value)} className="input-dark w-28">
                  <option value="SUCCESS">SUCCESS</option>
                  <option value="FAILED">FAILED</option>
                </select>
              </div>
            </label>
          </div>

          {error && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">{error}</div>
          )}

          {result && (
            <div className="rounded-xl border border-navy-600 bg-navy-900/90 p-4 space-y-2.5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  {result.decision === 'APPROVE' && <CheckCircle2 className="w-4 h-4 text-emerald-400" />}
                  {result.decision === 'CHALLENGE' && <AlertTriangle className="w-4 h-4 text-amber-400" />}
                  {result.decision === 'BLOCK' && <ShieldAlert className="w-4 h-4 text-rose-400" />}
                  <span className="text-xs font-mono text-slate-200">{result.transaction_id}</span>
                  <DecisionBadge decision={result.decision} />
                </div>
                <span className="text-xs font-mono text-sky-400">{result.latency.total_latency_ms.toFixed(1)} ms</span>
              </div>
              <div className="grid grid-cols-3 gap-2 text-xs">
                <div className="bg-navy-800 rounded-lg p-2">
                  <div className="text-slate-400 text-[10px]">ML Probability</div>
                  <div className="font-mono font-semibold text-slate-100">{(result.fraud_probability * 100).toFixed(1)}%</div>
                </div>
                <div className="bg-navy-800 rounded-lg p-2">
                  <div className="text-slate-400 text-[10px]">Rule Score</div>
                  <div className="font-mono font-semibold text-slate-100">{(result.rule_risk_score * 100).toFixed(1)}%</div>
                </div>
                <div className="bg-navy-800 rounded-lg p-2">
                  <div className="text-slate-400 text-[10px]">Amount</div>
                  <div className="font-mono font-semibold text-slate-100">{formatINR(result.amount)}</div>
                </div>
              </div>
              <p className="text-xs text-slate-300 leading-relaxed">{result.decision_explanation}</p>
              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => {
                    onInvestigate(result.transaction_id);
                    onClose();
                  }}
                  className="text-xs text-sky-400 hover:text-sky-300 font-medium"
                >
                  Open Full Investigation →
                </button>
              </div>
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={onClose} className="btn-secondary">Close</button>
            <button type="submit" disabled={submitting} className="btn-primary">
              <Send className="w-3.5 h-3.5" />
              {submitting ? 'Scoring...' : 'Score Transaction'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
