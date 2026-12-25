import type { Decision, RiskLevel } from '../types/fraud';

export function DecisionBadge({ decision }: { decision: Decision }) {
  const styles: Record<Decision, string> = {
    APPROVE: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
    CHALLENGE: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
    BLOCK: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  };
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-semibold tracking-wide border ${styles[decision]}`}
    >
      {decision}
    </span>
  );
}

export function RiskBadge({ level }: { level: RiskLevel }) {
  const styles: Record<RiskLevel, string> = {
    LOW: 'bg-slate-500/15 text-slate-300 border-slate-500/30',
    MEDIUM: 'bg-amber-500/10 text-amber-300 border-amber-500/25',
    HIGH: 'bg-orange-500/15 text-orange-300 border-orange-500/30',
    CRITICAL: 'bg-rose-600/20 text-rose-300 border-rose-500/40',
  };
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-md text-[10px] font-semibold tracking-wider border ${styles[level]}`}
    >
      {level}
    </span>
  );
}

export function StatusDot({ status }: { status: string }) {
  const ok = status === 'healthy' || status === 'running';
  const warn = status === 'standby' || status === 'degraded' || status === 'disabled';
  const color = ok ? 'bg-emerald-400' : warn ? 'bg-amber-400' : 'bg-rose-400';
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-300 capitalize">
      <span className={`w-2 h-2 rounded-full ${color}`} />
      {status}
    </span>
  );
}

export function ProbabilityBar({ value }: { value: number }) {
  const pct = Math.max(0, Math.min(100, Math.round(value * 100)));
  const color = pct >= 75 ? 'bg-rose-500' : pct >= 40 ? 'bg-amber-500' : 'bg-emerald-500';
  return (
    <div className="flex items-center gap-2 min-w-[92px]">
      <div className="flex-1 h-1.5 rounded-full bg-navy-700 overflow-hidden">
        <div className={`h-full rounded-full transition-all ${color}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs font-mono text-slate-200 w-9 text-right tabular-nums">{pct}%</span>
    </div>
  );
}
