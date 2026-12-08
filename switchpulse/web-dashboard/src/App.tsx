import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowLeftRight,
  Bell,
  ChevronDown,
  CircleHelp,
  Clock3,
  ExternalLink,
  Gauge,
  LayoutDashboard,
  RefreshCw,
  Search,
  Server,
  ShieldAlert,
  UsersRound,
} from "lucide-react";
import type { ReactNode } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type {
  AlertEntry,
  DashboardData,
  LatencyValues,
  LogEntry,
  ParticipantStatus,
  ServiceStatus,
  SourceStatus,
} from "./types";

type Range = "15m" | "1h" | "6h" | "24h";
type RefreshRate = "10" | "30" | "60" | "manual";

const navigation = [
  { label: "Overview", href: "#overview", icon: LayoutDashboard },
  { label: "Transactions", href: "#transactions", icon: ArrowLeftRight },
  { label: "Participants", href: "#participants", icon: UsersRound },
  { label: "Service health", href: "#services", icon: Server },
  { label: "Performance", href: "#performance", icon: Gauge },
  { label: "Alerts & incidents", href: "#alerts", icon: Bell },
  { label: "Logs & diagnostics", href: "#logs", icon: Activity },
];

const formatNumber = (value: number | null | undefined, digits = 1) =>
  value === null || value === undefined || !Number.isFinite(value)
    ? "NO DATA"
    : value.toLocaleString(undefined, { maximumFractionDigits: digits });

const formatLatency = (seconds: number | null | undefined) =>
  seconds === null || seconds === undefined || !Number.isFinite(seconds)
    ? "NO DATA"
    : seconds < 1
      ? `${(seconds * 1000).toFixed(0)} ms`
      : `${seconds.toFixed(2)} s`;

const formatDate = (timestamp: number | null | undefined) =>
  timestamp
    ? new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "medium",
      }).format(timestamp)
    : "Not updated";

function SourcePill({ source, name }: { source: SourceStatus; name: string }) {
  const styles: Record<string, string> = {
    CONNECTED: "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
    "NO DATA": "border-slate-500/30 bg-slate-500/10 text-slate-300",
    BLOCKED: "border-amber-500/30 bg-amber-500/10 text-amber-300",
    ERROR: "border-rose-500/30 bg-rose-500/10 text-rose-300",
  };
  return (
    <span
      className={`inline-flex items-center gap-2 rounded-full border px-2.5 py-1 text-[11px] font-semibold tracking-wide ${styles[source.status]}`}
      title={source.message}
    >
      <span className="h-1.5 w-1.5 rounded-full bg-current" />
      {name}: {source.status}
    </span>
  );
}

function PanelTitle({
  eyebrow,
  title,
  description,
  action,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="mb-5 flex items-start justify-between gap-4">
      <div>
        {eyebrow && (
          <div className="mb-1 text-[10px] font-bold uppercase tracking-[0.18em] text-pulse-300">
            {eyebrow}
          </div>
        )}
        <h2 className="text-base font-semibold text-slate-100">{title}</h2>
        {description && <p className="mt-1 text-xs leading-5 text-slate-400">{description}</p>}
      </div>
      {action}
    </div>
  );
}

function EmptyState({ title, message }: { title: string; message: string }) {
  return (
    <div className="flex min-h-40 flex-col items-center justify-center rounded-xl border border-dashed border-slate-700 bg-navy-950/60 px-5 py-8 text-center">
      <CircleHelp className="mb-3 h-5 w-5 text-slate-500" />
      <div className="text-xs font-bold tracking-widest text-slate-300">{title}</div>
      <p className="mt-2 max-w-lg text-xs leading-5 text-slate-500">{message}</p>
    </div>
  );
}

function StatCard({
  label,
  value,
  detail,
  icon: Icon,
  accent = "blue",
}: {
  label: string;
  value: string;
  detail: string;
  icon: typeof Activity;
  accent?: "blue" | "green" | "amber" | "slate";
}) {
  const colors = {
    blue: "bg-blue-500/10 text-blue-300",
    green: "bg-emerald-500/10 text-emerald-300",
    amber: "bg-amber-500/10 text-amber-300",
    slate: "bg-slate-500/10 text-slate-300",
  };
  return (
    <article className="panel-card min-w-0 p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-xs font-medium text-slate-400">{label}</p>
          <p className={`mt-3 truncate text-2xl font-semibold tracking-tight ${value === "NO DATA" ? "text-slate-500" : "text-white"}`}>
            {value}
          </p>
        </div>
        <div className={`rounded-lg p-2.5 ${colors[accent]}`}>
          <Icon className="h-4 w-4" />
        </div>
      </div>
      <p className="mt-2 text-[11px] leading-4 text-slate-500">{detail}</p>
    </article>
  );
}

function LatencyCard({ label, data }: { label: string; data: LatencyValues }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-navy-950/50 p-4">
      <div className="mb-4 flex items-center justify-between">
        <h3 className="text-sm font-semibold text-slate-200">{label}</h3>
        <span className="text-[10px] uppercase tracking-wider text-slate-500">rolling 5m</span>
      </div>
      <div className="grid grid-cols-3 gap-3">
        {(["p50", "p95", "p99"] as const).map((percentile) => (
          <div key={percentile}>
            <div className="text-[10px] uppercase tracking-widest text-slate-500">{percentile}</div>
            <div className="mt-1 text-sm font-semibold text-slate-100">{formatLatency(data[percentile])}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

function ParticipantCard({ participant }: { participant: ParticipantStatus }) {
  const hasActivity = participant.status === "CALLBACK ACTIVITY";
  return (
    <div className="rounded-xl border border-slate-800 bg-navy-950/50 p-4">
      <div className="flex items-center justify-between gap-3">
        <div>
          <div className="font-semibold text-slate-100">{participant.participant}</div>
          <div className="mt-1 text-[11px] text-slate-500">Assigned DFSP</div>
        </div>
        <span className={`rounded-full px-2.5 py-1 text-[10px] font-bold tracking-wide ${hasActivity ? "bg-blue-500/10 text-blue-300" : "bg-slate-700/60 text-slate-300"}`}>
          {participant.status}
        </span>
      </div>
      <div className="mt-5 grid grid-cols-2 gap-3 border-t border-slate-800 pt-3">
        <div>
          <div className="text-[10px] uppercase tracking-wider text-slate-500">Callbacks · 5m</div>
          <div className="mt-1 text-sm font-semibold text-slate-200">
            {formatNumber(participant.callbackAttempts5m, 0)}
          </div>
        </div>
        <div>
          <div className="text-[10px] uppercase tracking-wider text-slate-500">Callback latency</div>
          <div className="mt-1 text-sm font-semibold text-slate-200">
            {participant.callbackLatencySeconds5m === null
              ? "NO DATA"
              : formatLatency(participant.callbackLatencySeconds5m)}
          </div>
        </div>
      </div>
      <div className="mt-3 text-[10px] leading-4 text-slate-500">
        Callback failure rate appears only after {participant.minimumAttemptsForRate} or more observed attempts in 5 minutes:{" "}
        {participant.callbackFailurePct5m === null ? "NO DATA" : `${participant.callbackFailurePct5m.toFixed(1)}%`}.
      </div>
      <p className="mt-3 text-[10px] leading-4 text-slate-500">
        Callback activity is not a general participant health check. No recent callbacks do not mean the DFSP is inactive.
      </p>
    </div>
  );
}

function ServiceBadge({ status }: { status: ServiceStatus["status"] }) {
  const classes: Record<ServiceStatus["status"], string> = {
    UP: "bg-emerald-500/10 text-emerald-300",
    WARNING: "bg-amber-500/10 text-amber-300",
    DOWN: "bg-rose-500/10 text-rose-300",
    "NO DATA": "bg-slate-700/60 text-slate-300",
  };
  return <span className={`rounded-full px-2 py-1 text-[10px] font-bold tracking-wide ${classes[status]}`}>{status}</span>;
}

function AlertsPanel({
  status,
  alerts,
}: {
  status: SourceStatus;
  alerts: AlertEntry[];
}) {
  if (status.status === "BLOCKED" || status.status === "ERROR") {
    return <EmptyState title={status.status} message={status.message} />;
  }
  if (alerts.length === 0) {
    return (
      <EmptyState
        title="NO ACTIVE ALERTS"
        message={status.status === "CONNECTED" ? "Grafana returned no currently firing alerts. This is not a statement that all services or transfers are healthy." : status.message}
      />
    );
  }
  return (
    <div className="space-y-2">
      {alerts.map((alert, index) => (
        <div key={`${alert.name}-${alert.startedAt ?? index}`} className="flex flex-col gap-3 rounded-xl border border-amber-500/20 bg-amber-500/[0.04] p-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex min-w-0 gap-3">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
            <div className="min-w-0">
              <div className="font-medium text-slate-100">{alert.name}</div>
              <div className="mt-1 text-xs text-slate-400">{alert.summary || "No alert description provided."}</div>
              <div className="mt-2 text-[10px] text-slate-500">
                {[alert.service, alert.participant].filter(Boolean).join(" · ") || "Scope not supplied"}
              </div>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-3 text-[10px] uppercase tracking-wider text-slate-400">
            <span>{alert.severity}</span>
            <span>{alert.state}</span>
            <span>{alert.startedAt ? formatDate(Date.parse(alert.startedAt)) : "Time unavailable"}</span>
          </div>
        </div>
      ))}
    </div>
  );
}

function LogTable({ entries }: { entries: LogEntry[] }) {
  const [search, setSearch] = useState("");
  const [severity, setSeverity] = useState("all");
  const filtered = useMemo(() => entries.filter((entry) => {
    const text = `${entry.service} ${entry.message} ${entry.errorCode ?? ""} ${entry.transferId ?? ""}`.toLowerCase();
    return text.includes(search.toLowerCase()) && (severity === "all" || entry.level === severity);
  }), [entries, search, severity]);

  return (
    <>
      <div className="mb-4 flex flex-col gap-2 sm:flex-row">
        <label className="relative min-w-0 flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
          <input
            aria-label="Search diagnostics logs"
            className="control-input pl-9"
            placeholder="Search service, error code, transfer ID or message"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </label>
        <label className="relative sm:w-40">
          <select aria-label="Filter logs by severity" className="control-input appearance-none pr-8" value={severity} onChange={(event) => setSeverity(event.target.value)}>
            <option value="all">All severities</option>
            <option value="error">Errors</option>
            <option value="warning">Warnings</option>
          </select>
          <ChevronDown className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
        </label>
      </div>
      {filtered.length === 0 ? (
        <EmptyState title="NO MATCHING LOGS" message="No matching diagnostic log lines were returned for this time range and filter." />
      ) : (
        <div className="overflow-x-auto">
          <table className="data-table min-w-[860px]">
            <thead>
              <tr><th>Time</th><th>Service</th><th>Level</th><th>Error code</th><th>Transfer ID</th><th>Message</th></tr>
            </thead>
            <tbody>
              {filtered.map((entry, index) => (
                <tr key={`${entry.timestamp}-${index}`}>
                  <td className="whitespace-nowrap text-slate-400">{formatDate(entry.timestamp)}</td>
                  <td className="font-medium text-slate-200">{entry.service}</td>
                  <td><span className={entry.level === "error" ? "text-rose-300" : "text-amber-300"}>{entry.level.toUpperCase()}</span></td>
                  <td className="font-mono text-slate-300">{entry.errorCode ?? "—"}</td>
                  <td className="max-w-[200px] truncate font-mono text-slate-400" title={entry.transferId ?? undefined}>{entry.transferId ?? "—"}</td>
                  <td className="max-w-[420px] whitespace-normal text-slate-400">{entry.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function App() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [range, setRange] = useState<Range>("1h");
  const [refreshRate, setRefreshRate] = useState<RefreshRate>("30");
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestInFlight = useRef(false);

  const refresh = useCallback(async () => {
    if (requestInFlight.current) return;
    requestInFlight.current = true;
    setRefreshing(true);
    try {
      const response = await fetch(`/api/dashboard?range=${range}`, { cache: "no-store" });
      if (!response.ok) throw new Error(`Dashboard API returned HTTP ${response.status}`);
      const payload = (await response.json()) as DashboardData;
      setData(payload);
      setError(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Dashboard API request failed.");
    } finally {
      requestInFlight.current = false;
      setRefreshing(false);
    }
  }, [range]);

  useEffect(() => {
    void refresh();
    if (refreshRate === "manual") return undefined;
    const timer = window.setInterval(() => void refresh(), Number(refreshRate) * 1000);
    return () => window.clearInterval(timer);
  }, [refresh, refreshRate]);

  const serviceCounts = useMemo(() => {
    const initial = { UP: 0, WARNING: 0, DOWN: 0, "NO DATA": 0 };
    for (const service of data?.services ?? []) initial[service.status] += 1;
    return initial;
  }, [data?.services]);

  const prepareLatency = data?.overview.latency.prepare;
  const fulfilLatency = data?.overview.latency.fulfil;
  const trend = data?.performanceTrend ?? [];
  const sources = data?.sources;

  return (
    <div className="min-h-screen bg-navy-950 text-slate-100">
      <aside className="sidebar fixed inset-y-0 left-0 z-30 flex w-60 flex-col border-r border-slate-800/80 bg-navy-900 px-4 py-5">
        <a href="#overview" className="mb-8 flex items-center gap-3 px-2">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-pulse-500 text-white shadow-lg shadow-blue-950/50">
            <Activity className="h-5 w-5" />
          </div>
          <div>
            <div className="text-base font-bold tracking-tight text-white">SwitchPulse</div>
            <div className="text-[10px] tracking-wide text-slate-500">HUB OPERATIONS</div>
          </div>
        </a>
        <div className="mb-2 px-3 text-[10px] font-bold uppercase tracking-[0.18em] text-slate-600">Monitor</div>
        <nav className="space-y-1">
          {navigation.map(({ label, href, icon: Icon }, index) => (
            <a key={href} href={href} className={`nav-link ${index === 0 ? "nav-link-active" : ""}`}>
              <Icon className="h-4 w-4 shrink-0" />
              <span>{label}</span>
            </a>
          ))}
        </nav>
        <div className="mt-auto space-y-3">
          <a
            href={GRAFANA_DASHBOARD_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="nav-link border border-slate-700/80 bg-slate-800/40 text-slate-200 hover:bg-slate-800"
          >
            <Gauge className="h-4 w-4" />
            <span>Grafana</span>
            <ExternalLink className="ml-auto h-3.5 w-3.5 text-slate-500" />
          </a>
          <div className="rounded-xl border border-slate-800 bg-navy-950/60 p-3">
            <div className="flex items-center gap-2 text-xs font-medium text-slate-300">
              <ShieldAlert className="h-4 w-4 text-pulse-300" />
              Read-only monitor
            </div>
            <p className="mt-2 text-[10px] leading-4 text-slate-500">
              This dashboard reads monitoring data only. It cannot initiate transactions or change shared infrastructure.
            </p>
          </div>
        </div>
      </aside>

      <main className="main-content min-h-screen">
        <header className="sticky top-0 z-20 border-b border-slate-800/80 bg-navy-950/95 backdrop-blur">
          <div className="topbar mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-3 px-6 py-3">
            <div className="flex min-w-0 items-center gap-3">
              <div className="min-w-0">
                <div className="text-sm font-semibold text-white">Hub Operations &amp; Observability</div>
                <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[10px] text-slate-500">
                  <span className="rounded bg-blue-500/10 px-1.5 py-0.5 font-semibold tracking-wide text-blue-300">HACKATHON SANDBOX</span>
                  <span>Team 2 · team2 → wallet2</span>
                </div>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <a
                href={GRAFANA_DASHBOARD_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="refresh-button"
              >
                <Gauge className="h-3.5 w-3.5" />
                <span>Grafana</span>
                <ExternalLink className="h-3 w-3 text-slate-500" />
              </a>
              <label className="relative">
                <span className="sr-only">Time range</span>
                <select className="control-select" value={range} onChange={(event) => setRange(event.target.value as Range)}>
                  <option value="15m">Last 15 minutes</option>
                  <option value="1h">Last 1 hour</option>
                  <option value="6h">Last 6 hours</option>
                  <option value="24h">Last 24 hours</option>
                </select>
                <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
              </label>
              <label className="relative">
                <span className="sr-only">Automatic refresh interval</span>
                <select className="control-select pr-7" value={refreshRate} onChange={(event) => setRefreshRate(event.target.value as RefreshRate)}>
                  <option value="10">Refresh · 10s</option>
                  <option value="30">Refresh · 30s</option>
                  <option value="60">Refresh · 1m</option>
                  <option value="manual">Manual</option>
                </select>
                <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
              </label>
              <button onClick={() => void refresh()} disabled={refreshing} className="refresh-button" aria-label="Refresh dashboard">
                <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
                <span className="hidden sm:inline">{refreshing ? "Refreshing" : "Refresh"}</span>
              </button>
            </div>
          </div>
          <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-2 px-6 pb-3">
            <div className="flex flex-wrap gap-2">
              {sources ? (
                <>
                  <SourcePill name="Prometheus" source={sources.prometheus} />
                  <SourcePill name="Loki" source={sources.loki} />
                  <SourcePill name="Alerts" source={sources.alerts} />
                </>
              ) : (
                <span className="text-[11px] text-slate-500">Connecting to the local read-only API…</span>
              )}
            </div>
            <div className="flex items-center gap-1.5 text-[10px] text-slate-500">
              <Clock3 className="h-3 w-3" />
              Last successful update: {formatDate(data?.lastSuccessfulAt)}
            </div>
          </div>
        </header>

        <div className="mx-auto max-w-[1600px] space-y-8 px-6 py-7">
          {error && (
            <div role="alert" className="flex items-center gap-3 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              {error}
            </div>
          )}
          {sources && (sources.prometheus.status === "BLOCKED" || sources.loki.status === "BLOCKED") && (
            <div className="flex flex-col gap-3 rounded-xl border border-amber-500/25 bg-amber-500/[0.06] p-4 sm:flex-row sm:items-start">
              <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-amber-300" />
              <div>
                <div className="text-sm font-semibold text-amber-100">Server-side Grafana access is not configured</div>
                <p className="mt-1 text-xs leading-5 text-amber-100/70">
                  Add GRAFANA_URL and a read-only GRAFANA_TOKEN to the ignored switchpulse/.env file. The token stays on the Python backend and is never sent to this browser.
                </p>
              </div>
            </div>
          )}

          <section id="overview" className="scroll-mt-32">
            <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
              <div>
                <div className="section-eyebrow">Operational snapshot</div>
                <h1 className="mt-1 text-2xl font-semibold tracking-tight text-white">Operations overview</h1>
                <p className="mt-1 text-xs text-slate-500">Observed telemetry only · no synthetic transaction or health data</p>
              </div>
              <div className="text-[10px] text-slate-500">Checked {formatDate(data?.generatedAt)}</div>
            </div>
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-6">
              <StatCard
                label="Prepare p95 latency"
                value={formatLatency(prepareLatency?.p95)}
                detail="Successful prepare-leg histogram · rolling 5m"
                icon={Activity}
                accent="blue"
              />
              <StatCard
                label="Fulfil p95 latency"
                value={formatLatency(fulfilLatency?.p95)}
                detail="Successful fulfil-leg histogram · rolling 5m"
                icon={Gauge}
                accent="green"
              />
              <StatCard
                label="Prepare samples"
                value={data?.overview.prepareSamples5m == null ? "NO DATA" : formatNumber(data.overview.prepareSamples5m, 0)}
                detail="Observed prepare samples in 5m, not completed transfers"
                icon={ArrowLeftRight}
                accent="blue"
              />
              <StatCard
                label="Prepare request rate"
                value={data?.overview.prepareRequestsPerSecond == null ? "NO DATA" : `${formatNumber(data.overview.prepareRequestsPerSecond, 2)}/s`}
                detail="Prepare-leg requests, not end-to-end throughput"
                icon={Activity}
                accent="amber"
              />
              <StatCard
                label="Active participants"
                value="NO DATA"
                detail="Callback traffic alone cannot prove participant availability"
                icon={UsersRound}
                accent="slate"
              />
              <StatCard
                label="Terminal outcomes"
                value="NO DATA"
                detail="Completed, failed and pending transfers are not exposed by available telemetry"
                icon={CircleHelp}
                accent="slate"
              />
            </div>
            <div className="mt-3 flex flex-wrap gap-2 rounded-xl border border-slate-800 bg-navy-900/50 px-4 py-3 text-[11px]">
              <span className="font-semibold text-slate-300">Hub service replicas</span>
              <span className="text-emerald-300">{serviceCounts.UP} UP</span>
              <span className="text-amber-300">{serviceCounts.WARNING} WARNING</span>
              <span className="text-rose-300">{serviceCounts.DOWN} DOWN</span>
              <span className="text-slate-400">{serviceCounts["NO DATA"]} NO DATA</span>
              <span className="ml-auto text-slate-500">Kubernetes replica state is not transaction success</span>
            </div>
          </section>

          <section id="transactions" className="scroll-mt-32">
            <PanelTitle
              eyebrow="Transfer visibility"
              title="Transaction monitoring"
              description="Transfer-level identifiers, participant roles and terminal states are not present in the available Prometheus metrics."
            />
            <div className="panel-card grid gap-5 p-5 md:grid-cols-[1fr_auto] md:items-center">
              <div>
                <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
                  <ArrowLeftRight className="h-4 w-4 text-slate-400" />
                  Authoritative transaction feed
                </div>
                <p className="mt-2 max-w-3xl text-xs leading-5 text-slate-400">
                  NO DATA — the current monitoring sources do not expose a complete transfer ledger. Prepare metrics and error logs cannot establish a transfer’s final outcome, payer/payee corridor, or pending state. No transaction records are inferred.
                </p>
              </div>
              <div className="rounded-lg border border-slate-700 bg-navy-950 px-4 py-3 text-center">
                <div className="text-[10px] font-bold tracking-widest text-slate-500">TRANSFER OUTCOMES</div>
                <div className="mt-1 text-sm font-semibold text-slate-300">NO DATA</div>
              </div>
            </div>
          </section>

          <section id="participants" className="scroll-mt-32">
            <PanelTitle
              eyebrow="Assigned participants"
              title="Participant monitoring"
              description="Callback evidence is shown separately from general DFSP availability."
            />
            <div className="grid gap-3 md:grid-cols-2">
              {(data?.participants ?? ["team2", "wallet2"].map((participant) => ({
                participant,
                status: "NO DATA",
                callbackAttempts5m: null,
                callbackFailurePct5m: null,
                callbackLatencySeconds5m: null,
                minimumAttemptsForRate: 10,
              }))).map((participant) => (
                <ParticipantCard key={participant.participant} participant={participant} />
              ))}
            </div>
            <div className="mt-3 rounded-xl border border-slate-800 bg-navy-900/50 px-4 py-3 text-xs leading-5 text-slate-400">
              Liquidity and utilisation: <span className="font-semibold text-slate-300">NO DATA</span>. The monitored sources do not expose participant positions, limits, or periodic balance snapshots.
            </div>
          </section>

          <section id="services" className="scroll-mt-32">
            <PanelTitle
              eyebrow="Infrastructure"
              title="Hub service health"
              description="Replica availability from kube-state-metrics. Configured service-to-flow relationships are proposals, not live dependency traces."
            />
            <div className="panel-card overflow-hidden p-4">
              {(data?.services ?? []).length === 0 ? (
                <EmptyState title="NO DATA" message="No Kubernetes replica series are available from the configured Prometheus data source." />
              ) : (
                <div className="max-h-[440px] overflow-auto">
                  <table className="data-table min-w-[720px]">
                    <thead>
                      <tr><th>Component</th><th>Namespace</th><th>Flow mapping</th><th>Replicas</th><th>Status</th></tr>
                    </thead>
                    <tbody>
                      {data?.services.map((service) => (
                        <ServiceRow key={`${service.namespace}/${service.name}`} service={service} />
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
            <div className="panel-card mt-3 p-5">
              <PanelTitle
                title="Istio request telemetry"
                description="Service-level request latency and HTTP 5xx share. These are not Mojaloop transaction failure rates."
              />
              {(data?.istioServices ?? []).length === 0 ? (
                <EmptyState title="NO DATA" message="No matching Istio request series were returned for the configured workloads and time window." />
              ) : (
                <div className="overflow-x-auto">
                  <table className="data-table min-w-[560px]">
                    <thead><tr><th>Workload</th><th>Request p95</th><th>HTTP 5xx share</th></tr></thead>
                    <tbody>
                      {data?.istioServices.map((service) => (
                        <tr key={service.name}>
                          <td className="font-medium text-slate-200">{service.name}</td>
                          <td className="text-slate-300">{formatLatency(service.p95LatencySeconds)}</td>
                          <td className="text-slate-300">{service.response5xxPct == null ? "NO DATA" : `${service.response5xxPct.toFixed(2)}%`}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </section>

          <section id="performance" className="scroll-mt-32">
            <PanelTitle
              eyebrow="Real-time performance"
              title="Latency & throughput"
              description="Prometheus histograms provide prepare and fulfil leg latency; these are not end-to-end transfer durations."
            />
            <div className="grid gap-3 lg:grid-cols-2">
              <div className="panel-card p-5">
                <PanelTitle title="Rolling latency percentiles" description="Successful observations · seconds converted for display" />
                <div className="grid gap-3 sm:grid-cols-2">
                  <LatencyCard label="Prepare leg" data={data?.overview.latency.prepare ?? { p50: null, p95: null, p99: null }} />
                  <LatencyCard label="Fulfil leg" data={data?.overview.latency.fulfil ?? { p50: null, p95: null, p99: null }} />
                </div>
              </div>
              <div className="panel-card p-5">
                <PanelTitle title="P95 latency trend" description={`Selected range: ${range} · rolling 5-minute histogram quantile`} />
                {trend.filter((point) => point.prepareP95Seconds !== undefined || point.fulfilP95Seconds !== undefined).length === 0 ? (
                  <EmptyState title="NO DATA" message={data?.trendError ?? "No successful prepare or fulfil histogram samples were returned for this range."} />
                ) : (
                  <div className="h-56 w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={trend} margin={{ top: 8, right: 12, bottom: 0, left: -18 }}>
                        <CartesianGrid stroke="#1e2d40" strokeDasharray="3 3" vertical={false} />
                        <XAxis dataKey="timestamp" tickFormatter={(value: number) => new Date(value).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} stroke="#64748b" tick={{ fontSize: 10 }} minTickGap={24} />
                        <YAxis tickFormatter={(value: number) => `${(value * 1000).toFixed(0)}ms`} stroke="#64748b" tick={{ fontSize: 10 }} />
                        <Tooltip
                          labelFormatter={(value) => formatDate(Number(value))}
                          formatter={(value) => [formatLatency(Number(value)), ""]}
                          contentStyle={{ background: "#0b1728", border: "1px solid #26384e", borderRadius: 10, fontSize: 11 }}
                        />
                        <Line type="monotone" dataKey="prepareP95Seconds" name="Prepare p95" stroke="#55aaff" strokeWidth={2} dot={false} connectNulls={false} />
                        <Line type="monotone" dataKey="fulfilP95Seconds" name="Fulfil p95" stroke="#38d6ae" strokeWidth={2} dot={false} connectNulls={false} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                )}
              </div>
              <div className="panel-card p-5 lg:col-span-2">
                <PanelTitle title="Prepare-leg request rate" description="Infrastructure/operation counter rate; not a completed-transaction count" />
                {trend.filter((point) => point.prepareRequestsPerSecond !== undefined).length === 0 ? (
                  <EmptyState title="NO DATA" message="No prepare-counter samples were returned for the selected range." />
                ) : (
                  <div className="h-48 w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={trend} margin={{ top: 8, right: 12, bottom: 0, left: -18 }}>
                        <CartesianGrid stroke="#1e2d40" strokeDasharray="3 3" vertical={false} />
                        <XAxis dataKey="timestamp" tickFormatter={(value: number) => new Date(value).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} stroke="#64748b" tick={{ fontSize: 10 }} minTickGap={24} />
                        <YAxis stroke="#64748b" tick={{ fontSize: 10 }} />
                        <Tooltip labelFormatter={(value) => formatDate(Number(value))} formatter={(value) => [`${formatNumber(Number(value), 3)}/s`, "Prepare rate"]} contentStyle={{ background: "#0b1728", border: "1px solid #26384e", borderRadius: 10, fontSize: 11 }} />
                        <Line type="monotone" dataKey="prepareRequestsPerSecond" name="Prepare requests/s" stroke="#e9b65b" strokeWidth={2} dot={false} connectNulls={false} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                )}
              </div>
            </div>
          </section>

          <section id="alerts" className="scroll-mt-32">
            <PanelTitle
              eyebrow="Incident response"
              title="Alerts & incidents"
              description="Current Grafana alert state only; alert rules and notifications are not assumed to be configured."
              action={<div className="flex items-center gap-1.5 text-[10px] text-slate-500"><Bell className="h-3.5 w-3.5" /> Read-only</div>}
            />
            <div className="panel-card p-5">
              {data ? (
                <AlertsPanel status={data.sources.alerts} alerts={data.alerts} />
              ) : (
                <EmptyState title="LOADING" message="Reading current Grafana alert state." />
              )}
            </div>
          </section>

          <section id="logs" className="scroll-mt-32">
            <PanelTitle
              eyebrow="Diagnostics"
              title="Logs & diagnostics"
              description={sources?.loki.message ?? "Loki log lines are queried through the existing Grafana data source."}
            />
            <div className="panel-card p-5">
              {sources?.loki.status === "BLOCKED" || sources?.loki.status === "ERROR" ? (
                <EmptyState title={sources.loki.status} message={sources.loki.message} />
              ) : (
                <LogTable entries={data?.logs ?? []} />
              )}
              <div className="mt-4 border-t border-slate-800 pt-3 text-[10px] leading-4 text-slate-500">
                Log matches are diagnostic samples, not a complete transaction or failure ledger. Sensitive token/key patterns are redacted before display.
              </div>
            </div>
          </section>

          <footer className="flex flex-col gap-2 border-t border-slate-800 py-5 text-[10px] text-slate-600 sm:flex-row sm:items-center sm:justify-between">
            <span>SwitchPulse · Hub Operations &amp; Observability</span>
            <span>Prometheus + Loki through Grafana · read-only · no transaction initiation</span>
          </footer>
        </div>
      </main>
    </div>
  );
}

function ServiceRow({ service }: { service: ServiceStatus }) {
  return (
    <tr>
      <td className="font-medium text-slate-200">{service.name}</td>
      <td className="text-slate-400">{service.namespace}</td>
      <td className="text-slate-400">
        <span>{service.flows.join(", ") || "—"}</span>
        {service.mappingStatus === "assumed" && <span className="ml-2 text-[9px] uppercase tracking-wider text-amber-400">assumed</span>}
      </td>
      <td className="text-slate-300">
        {service.available == null || service.desired == null ? "NO DATA" : `${service.available} / ${service.desired}`}
      </td>
      <td><ServiceBadge status={service.status} /></td>
    </tr>
  );
}

export default App;

const GRAFANA_DASHBOARD_URL =
  "https://grafana.hackathon.paynana.org/d/team2-switchpulse/switchpulse-e28094-hub-operations-team2?orgId=1&from=now-7d&to=now&timezone=browser&refresh=10s";
