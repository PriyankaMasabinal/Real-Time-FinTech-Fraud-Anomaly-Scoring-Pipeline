import React from 'react';
import {
  Activity,
  AlertTriangle,
  Cpu,
  LayoutDashboard,
  Play,
  Plus,
  Search,
  Server,
  Shield,
  Square,
  Wifi,
  WifiOff,
} from 'lucide-react';
import type { SimulatorStatus } from '../types/fraud';

export type PageKey = 'overview' | 'live' | 'alerts' | 'investigation' | 'model' | 'system';

interface LayoutProps {
  activePage: PageKey;
  onNavigate: (page: PageKey) => void;
  wsConnected: boolean;
  liveTps: number;
  simulator: SimulatorStatus | null;
  onToggleSimulator: () => void;
  simulatorBusy: boolean;
  onOpenTestModal: () => void;
  children: React.ReactNode;
}

const NAV_ITEMS: Array<{ key: PageKey; label: string; icon: React.ComponentType<{ className?: string }> }> = [
  { key: 'overview', label: 'Overview', icon: LayoutDashboard },
  { key: 'live', label: 'Live Monitor', icon: Activity },
  { key: 'alerts', label: 'Fraud Alerts', icon: AlertTriangle },
  { key: 'investigation', label: 'Investigation', icon: Search },
  { key: 'model', label: 'Model Performance', icon: Cpu },
  { key: 'system', label: 'System Health', icon: Server },
];

export function Layout({
  activePage,
  onNavigate,
  wsConnected,
  liveTps,
  simulator,
  onToggleSimulator,
  simulatorBusy,
  onOpenTestModal,
  children,
}: LayoutProps) {
  return (
    <div className="min-h-screen flex bg-navy-900 text-slate-100">
      {/* Sidebar */}
      <aside className="w-60 shrink-0 bg-navy-950 border-r border-navy-700/80 flex flex-col">
        <div className="h-16 px-5 flex items-center gap-3 border-b border-navy-700/70">
          <div className="w-8 h-8 rounded-lg bg-sky-500/15 border border-sky-400/30 flex items-center justify-center">
            <Shield className="w-4 h-4 text-sky-400" />
          </div>
          <div>
            <div className="text-sm font-semibold tracking-tight text-slate-50">SentinelPay</div>
            <div className="text-[10px] font-medium uppercase tracking-widest text-slate-400">Fraud Ops</div>
          </div>
        </div>

        <nav className="flex-1 p-3 space-y-1">
          {NAV_ITEMS.map(({ key, label, icon: Icon }) => {
            const active = activePage === key;
            return (
              <button
                key={key}
                id={`nav-${key}`}
                onClick={() => onNavigate(key)}
                className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-xs font-medium transition-all ${
                  active
                    ? 'bg-sky-500/12 text-sky-300 border border-sky-500/25'
                    : 'text-slate-400 hover:text-slate-100 hover:bg-navy-800 border border-transparent'
                }`}
              >
                <Icon className="w-4 h-4 shrink-0" />
                <span>{label}</span>
              </button>
            );
          })}
        </nav>

        <div className="p-4 border-t border-navy-700/70 space-y-3">
          <div className="rounded-lg bg-navy-850 border border-navy-700 p-3 space-y-1.5">
            <div className="flex items-center justify-between text-[11px]">
              <span className="text-slate-400">WebSocket Feed</span>
              {wsConnected ? (
                <span className="inline-flex items-center gap-1 text-emerald-400 font-medium">
                  <Wifi className="w-3 h-3" /> Live
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 text-amber-400 font-medium">
                  <WifiOff className="w-3 h-3" /> Reconnecting
                </span>
              )}
            </div>
            <div className="flex items-center justify-between text-[11px]">
              <span className="text-slate-400">Throughput</span>
              <span className="font-mono text-slate-100">{liveTps.toFixed(1)} tx/s</span>
            </div>
            <div className="flex items-center justify-between text-[11px]">
              <span className="text-slate-400">Simulator</span>
              <span className={`font-medium ${simulator?.running ? 'text-emerald-400' : 'text-slate-400'}`}>
                {simulator?.running ? 'Running' : 'Idle'}
              </span>
            </div>
          </div>
          <div className="text-[10px] text-slate-500 px-1">
            Hybrid XGBoost + Rule Engine
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-16 px-6 bg-navy-950/80 backdrop-blur border-b border-navy-700/80 flex items-center justify-between sticky top-0 z-30">
          <div>
            <h1 className="text-base font-semibold text-slate-50 tracking-tight">
              {NAV_ITEMS.find((i) => i.key === activePage)?.label}
            </h1>
            <p className="text-[11px] text-slate-400">Real-Time UPI &amp; Card Fraud Anomaly Scoring Platform</p>
          </div>

          <div className="flex items-center gap-2.5">
            <button id="btn-test-tx" onClick={onOpenTestModal} className="btn-secondary">
              <Plus className="w-3.5 h-3.5" />
              Score Test Tx
            </button>
            <button
              id="btn-toggle-simulator"
              onClick={onToggleSimulator}
              disabled={simulatorBusy}
              className={simulator?.running ? 'btn-danger' : 'btn-primary'}
            >
              {simulator?.running ? (
                <>
                  <Square className="w-3.5 h-3.5" />
                  Stop Simulator
                </>
              ) : (
                <>
                  <Play className="w-3.5 h-3.5" />
                  Start Simulator
                </>
              )}
            </button>
          </div>
        </header>

        <main className="flex-1 p-6 max-w-[1600px] w-full mx-auto">{children}</main>
      </div>
    </div>
  );
}
