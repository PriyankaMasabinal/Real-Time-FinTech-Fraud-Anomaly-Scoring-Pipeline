import type {
  AuditLogEntry,
  DashboardSummary,
  DLQEvent,
  FraudRule,
  ModelMetadata,
  SimulatorStatus,
  SystemHealth,
  ThresholdConfig,
  TransactionDetailResponse,
  TransactionItem,
} from '../types/fraud';

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: {
      ...(init?.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
      ...(init?.headers || {}),
    },
    ...init,
  });
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      msg = data.detail || msg;
    } catch {
      // ignore parse errors
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getDashboardSummary: () => request<DashboardSummary>('/api/v1/dashboard/summary'),

  getTransactions: (params: Record<string, string | number | undefined>) => {
    const sp = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== '' && v !== 'ALL') sp.set(k, String(v));
    });
    return request<{ total: number; page: number; limit: number; items: TransactionItem[] }>(
      `/api/v1/transactions?${sp.toString()}`
    );
  },

  getTransactionDetail: (id: string) =>
    request<TransactionDetailResponse>(`/api/v1/transactions/${encodeURIComponent(id)}`),

  scoreTransaction: (payload: Record<string, unknown>) =>
    request<TransactionItem>('/api/v1/transactions/score', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  overrideTransaction: (id: string, override_decision: string, notes: string) =>
    request(`/api/v1/transactions/${encodeURIComponent(id)}/override`, {
      method: 'POST',
      body: JSON.stringify({ override_decision, notes, actor: 'fraud_analyst' }),
    }),

  getFraudAlerts: (decision?: string, limit = 100) => {
    const sp = new URLSearchParams({ limit: String(limit) });
    if (decision && decision !== 'ALL') sp.set('decision', decision);
    return request<{ total: number; items: TransactionItem[] }>(`/api/v1/fraud/alerts?${sp.toString()}`);
  },

  getModelMetrics: () => request<ModelMetadata>('/api/v1/model/metrics'),

  uploadAndTrain: (file: File, useSmote = true) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<{ status: string; metadata: ModelMetadata }>(
      `/api/v1/model/upload-train?use_smote=${useSmote}`,
      { method: 'POST', body: fd }
    );
  },

  getSystemHealth: () => request<SystemHealth>('/api/v1/system/health'),

  getSimulatorStatus: () => request<SimulatorStatus>('/api/v1/simulator/status'),

  startSimulator: (tps: number, fraud_rate: number, scenario?: string | null) =>
    request<SimulatorStatus>('/api/v1/simulator/start', {
      method: 'POST',
      body: JSON.stringify({ tps, fraud_rate, scenario: scenario || null }),
    }),

  stopSimulator: () =>
    request<SimulatorStatus>('/api/v1/simulator/stop', { method: 'POST' }),

  getUserFeatures: (userId: string) =>
    request<Record<string, any>>(`/api/v1/features/${encodeURIComponent(userId)}`),

  getRules: () => request<{ items: FraudRule[] }>('/api/v1/rules'),

  updateRule: (ruleId: string, body: Partial<FraudRule>) =>
    request(`/api/v1/rules/${encodeURIComponent(ruleId)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    }),

  getThresholds: () => request<ThresholdConfig>('/api/v1/config/thresholds'),

  updateThresholds: (body: ThresholdConfig) =>
    request<ThresholdConfig>('/api/v1/config/thresholds', {
      method: 'PUT',
      body: JSON.stringify(body),
    }),

  getDLQ: () => request<{ total: number; items: DLQEvent[] }>('/api/v1/dlq'),

  replayDLQ: (body: { event_ids?: number[]; replay_all_pending?: boolean }) =>
    request<{ replayed: number; failed: number; requested: number }>('/api/v1/dlq/replay', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  getAuditLogs: (limit = 60) =>
    request<{ items: AuditLogEntry[] }>(`/api/v1/audit-logs?limit=${limit}`),
};

export function getWebSocketUrl(): string {
  if (import.meta.env.VITE_WS_URL) return import.meta.env.VITE_WS_URL;
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${proto}//${window.location.host}/ws/transactions`;
}

export function formatINR(value: number): string {
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: value >= 1000 ? 0 : 2,
  }).format(value);
}

export function formatTime(iso: string): string {
  try {
    const d = new Date(iso);
    return d.toLocaleTimeString('en-IN', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' });
  } catch {
    return iso;
  }
}

export function formatDateTime(iso: string): string {
  try {
    const d = new Date(iso);
    return d.toLocaleString('en-IN', {
      month: 'short',
      day: '2-digit',
      hour12: false,
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
  } catch {
    return iso;
  }
}
