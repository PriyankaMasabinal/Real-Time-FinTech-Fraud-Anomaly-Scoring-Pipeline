import { useEffect, useRef, useState } from 'react';
import { getWebSocketUrl } from '../services/api';
import type { SimulatorStatus, TransactionItem } from '../types/fraud';

interface TelemetryPayload {
  metrics?: {
    tps_10s: number;
    events_processed: number;
    latency_ms: { avg: number; p95: number; p99: number };
  };
  simulator?: SimulatorStatus;
}

export function useLiveStream(onTransaction?: (tx: TransactionItem) => void) {
  const [connected, setConnected] = useState(false);
  const [liveTps, setLiveTps] = useState(0);
  const [simulator, setSimulator] = useState<SimulatorStatus | null>(null);
  const callbackRef = useRef(onTransaction);
  callbackRef.current = onTransaction;

  useEffect(() => {
    let active = true;
    let ws: WebSocket | null = null;
    let reconnectTimer: number | undefined;
    let pingTimer: number | undefined;

    const connect = () => {
      if (!active) return;
      try {
        ws = new WebSocket(getWebSocketUrl());
        ws.onopen = () => {
          if (!active) return;
          setConnected(true);
          pingTimer = window.setInterval(() => {
            if (ws && ws.readyState === WebSocket.OPEN) {
              ws.send('ping');
            }
          }, 20000);
        };
        ws.onmessage = (event) => {
          if (!active) return;
          try {
            const msg = JSON.parse(event.data);
            if (msg.type === 'transaction' && msg.data) {
              callbackRef.current?.(msg.data as TransactionItem);
            } else if ((msg.type === 'telemetry' || msg.type === 'connected') && msg.data) {
              const payload = msg.data as TelemetryPayload;
              if (payload.metrics) setLiveTps(payload.metrics.tps_10s);
              if (payload.simulator) setSimulator(payload.simulator);
            }
          } catch {
            // ignore malformed frames
          }
        };
        ws.onclose = () => {
          if (!active) return;
          setConnected(false);
          if (pingTimer) window.clearInterval(pingTimer);
          reconnectTimer = window.setTimeout(connect, 2500);
        };
        ws.onerror = () => {
          ws?.close();
        };
      } catch {
        setConnected(false);
        reconnectTimer = window.setTimeout(connect, 3000);
      }
    };

    connect();
    return () => {
      active = false;
      if (pingTimer) window.clearInterval(pingTimer);
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, []);

  return { connected, liveTps, simulator, setSimulator };
}
