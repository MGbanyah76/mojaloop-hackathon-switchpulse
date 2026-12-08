export type SourceState = "CONNECTED" | "NO DATA" | "BLOCKED" | "ERROR";

export interface SourceStatus {
  status: SourceState;
  message: string;
}

export interface LatencyValues {
  p50: number | null;
  p95: number | null;
  p99: number | null;
}

export interface ParticipantStatus {
  participant: string;
  status: string;
  callbackAttempts5m: number | null;
  callbackFailurePct5m: number | null;
  callbackLatencySeconds5m: number | null;
  minimumAttemptsForRate: number;
}

export interface ServiceStatus {
  name: string;
  namespace: string;
  kind: string;
  flows: string[];
  mappingStatus: string;
  available: number | null;
  desired: number | null;
  status: "UP" | "DOWN" | "WARNING" | "NO DATA";
}

export interface IstioServiceMetrics {
  name: string;
  p95LatencySeconds: number | null;
  response5xxPct: number | null;
}

export interface PerformancePoint {
  timestamp: number;
  prepareP95Seconds?: number;
  fulfilP95Seconds?: number;
  prepareRequestsPerSecond?: number;
}

export interface LogEntry {
  timestamp: number | null;
  service: string;
  level: "error" | "warning";
  errorCode: string | null;
  transferId: string | null;
  message: string;
}

export interface AlertEntry {
  name: string;
  severity: string;
  state: string;
  startedAt?: string;
  service?: string;
  participant?: string;
  summary: string;
}

export interface DashboardData {
  generatedAt: number;
  lastSuccessfulAt: number | null;
  range: string;
  grafanaUrl: string;
  sources: {
    prometheus: SourceStatus;
    loki: SourceStatus;
    alerts: SourceStatus;
  };
  overview: {
    prepareSamples5m: number | null;
    prepareRequestsPerSecond: number | null;
    latency: {
      prepare: LatencyValues;
      fulfil: LatencyValues;
    };
    terminalOutcomes: {
      status: string;
      reason: string;
    };
  };
  participants: ParticipantStatus[];
  services: ServiceStatus[];
  istioServices: IstioServiceMetrics[];
  performanceTrend: PerformancePoint[];
  trendError?: string;
  logs: LogEntry[];
  alerts: AlertEntry[];
}
