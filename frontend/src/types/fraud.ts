export type Decision = 'APPROVE' | 'CHALLENGE' | 'BLOCK';
export type RiskLevel = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';

export interface TriggeredRule {
  rule_id: string;
  name: string;
  category: string;
  weight: number;
  observed_value: number | string;
  threshold_value: number | string;
  description: string;
}

export interface FeatureContribution {
  feature: string;
  value: number;
  contribution: number;
  direction: 'increases_risk' | 'decreases_risk';
}

export interface LatencyBreakdown {
  feature_retrieval_ms: number;
  model_inference_ms: number;
  rule_engine_ms: number;
  total_latency_ms: number;
}

export interface TransactionItem {
  transaction_id: string;
  user_id: string;
  amount: number;
  currency: string;
  transaction_type?: string;
  merchant_id?: string;
  merchant_category?: string;
  location?: string;
  city: string;
  device_id?: string;
  ip_address?: string;
  timestamp: string;
  payment_method: string;
  transaction_status?: string;
  is_fraud_simulated?: boolean | null;
  fraud_scenario?: string | null;
  is_late_event?: boolean;
  is_duplicate?: boolean;
  fraud_probability: number;
  rule_risk_score: number;
  combined_risk_score: number;
  risk_level: RiskLevel;
  decision: Decision;
  analyst_override?: Decision | null;
  analyst_notes?: string | null;
  triggered_rules: TriggeredRule[];
  contributing_features?: FeatureContribution[];
  feature_snapshot?: Record<string, number>;
  decision_explanation: string;
  model_version: string;
  recommended_action?: string;
  latency: LatencyBreakdown;
}

export interface TransactionDetailResponse {
  transaction: TransactionItem;
  user_profile: {
    user_id: string;
    total_transactions: number;
    avg_amount: number;
    max_amount: number;
    total_volume: number;
    known_devices: string[];
    online_features: Record<string, any>;
  };
  recent_activity: TransactionItem[];
  geo_trail: Array<{
    transaction_id: string;
    city: string;
    timestamp: string;
    amount: number;
    device_id: string;
    decision: Decision;
  }>;
}

export interface DashboardSummary {
  kpis: {
    total_transactions: number;
    approved_transactions: number;
    challenged_transactions: number;
    suspicious_transactions: number;
    blocked_transactions: number;
    fraud_detection_rate: number;
    avg_scoring_latency_ms: number;
    transactions_per_second: number;
    labeled_fraud_count: number;
    caught_fraud_count: number;
  };
  decision_distribution: Array<{ name: Decision; value: number }>;
  volume_over_time: Array<{
    time: string;
    total: number;
    legitimate: number;
    suspicious: number;
    approved: number;
    challenged: number;
    blocked: number;
    amount: number;
  }>;
  fraud_by_city: Array<{
    city: string;
    total: number;
    flagged: number;
    blocked: number;
    legitimate: number;
  }>;
  amount_distribution: Array<{
    bucket: string;
    legitimate: number;
    flagged: number;
    total: number;
  }>;
}

export interface ModelMetricsDetail {
  threshold: number;
  accuracy: number;
  precision: number;
  recall: number;
  f1_score: number;
  roc_auc: number;
  pr_auc: number;
  confusion_matrix: { tn: number; fp: number; fn: number; tp: number };
  roc_curve: Array<{ x: number; y: number }>;
  pr_curve: Array<{ x: number; y: number }>;
  optimal_f2_threshold?: number;
  at_optimal_threshold?: {
    threshold: number;
    precision: number;
    recall: number;
    f1_score: number;
    confusion_matrix: { tn: number; fp: number; fn: number; tp: number };
  };
}

export interface ModelMetadata {
  version: string;
  selected_model: string;
  trained_at: string;
  split_method: string;
  imbalance_strategy: string;
  train_samples: number;
  resampled_train_samples: number;
  test_samples: number;
  test_fraud_count: number;
  metrics: ModelMetricsDetail;
  model_comparison: Record<string, ModelMetricsDetail>;
  feature_importance: Array<{ feature: string; importance: number }>;
  eda: {
    raw_rows: number;
    clean_rows: number;
    duplicates_removed: number;
    missing_values_handled: number;
    fraud_count: number;
    legit_count: number;
    fraud_rate: number;
    imbalance_ratio: number;
    unique_users: number;
    amount_stats: Record<string, number>;
    scenario_distribution: Record<string, number>;
    payment_method_distribution: Record<string, number>;
  };
  active_thresholds: ThresholdConfig;
}

export interface ThresholdConfig {
  challenge_threshold: number;
  block_threshold: number;
  ml_weight: number;
  rule_weight: number;
}

export interface FraudRule {
  rule_id: string;
  name: string;
  description: string;
  category: string;
  weight: number;
  threshold_value: number;
  secondary_threshold: number | null;
  enabled: boolean;
  updated_at?: string | null;
}

export interface SimulatorStatus {
  running: boolean;
  mode: string;
  tps: number;
  fraud_rate: number;
  scenario: string | null;
  emitted_total: number;
  started_at: string | null;
}

export interface SystemHealth {
  status: 'healthy' | 'degraded';
  timestamp: string;
  stream_backend: string;
  services: {
    database: Record<string, any>;
    redis: Record<string, any>;
    kafka: Record<string, any>;
    model: Record<string, any>;
    worker: Record<string, any>;
    all_workers: Array<Record<string, any>>;
  };
  counts: {
    total_transactions: number;
    dlq_pending: number;
    dlq_total: number;
    ws_clients: number;
  };
  metrics: {
    uptime_sec: number;
    events_processed: number;
    processing_failures: number;
    duplicates_blocked: number;
    late_events_count: number;
    kafka_messages_produced: number;
    kafka_messages_consumed: number;
    tps_10s: number;
    tps_60s: number;
    latency_ms: { avg: number; p50: number; p95: number; p99: number; max: number };
    inference_ms: { avg: number; p50: number; p95: number; p99: number; max: number };
    feature_retrieval_ms: { avg: number; p50: number; p95: number; p99: number; max: number };
    rule_engine_ms: { avg: number; p50: number; p95: number; p99: number; max: number };
  };
  simulator: SimulatorStatus;
}

export interface DLQEvent {
  id: number;
  kafka_topic: string;
  kafka_partition: number | null;
  kafka_offset: number | null;
  transaction_id: string | null;
  error_type: string;
  error_message: string;
  raw_payload: Record<string, any>;
  retry_count: number;
  status: string;
  created_at: string;
  replayed_at: string | null;
}

export interface AuditLogEntry {
  id: number;
  event_type: string;
  entity_id: string | null;
  actor: string;
  severity: string;
  details: Record<string, any>;
  created_at: string;
}
