"use client";

import { useEffect, useState } from "react";

type HealthState = "checking" | "healthy" | "unreachable";

interface StatusCardProps {
  apiUrl: string;
}

export function StatusCard({ apiUrl }: StatusCardProps) {
  const normalizedUrl = apiUrl.replace(/\/+$/, "");
  const healthEndpoint = `${normalizedUrl}/health`;
  const docsEndpoint = `${normalizedUrl}/docs`;

  const [status, setStatus] = useState<HealthState>("checking");
  const [detail, setDetail] = useState<string>("Checking backend health...");
  const [refreshTick, setRefreshTick] = useState(0);

  const handleRecheck = () => {
    setStatus("checking");
    setDetail("Checking backend health...");
    setRefreshTick((tick) => tick + 1);
  };

  useEffect(() => {
    const controller = new AbortController();
    fetch(healthEndpoint, {
      method: "GET",
      signal: controller.signal,
      cache: "no-store",
    })
      .then((res) => {
        if (res.ok) {
          setStatus("healthy");
          setDetail(`HTTP ${res.status} OK`);
        } else {
          setStatus("unreachable");
          setDetail(`HTTP ${res.status}`);
        }
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        setStatus("unreachable");
        setDetail("Connection failed or CORS/server unavailable");
      });

    return () => controller.abort();
  }, [healthEndpoint, refreshTick]);

  const badgeStyles: Record<HealthState, string> = {
    checking: "border-slate-200 bg-slate-100 text-slate-700",
    healthy: "border-emerald-200 bg-emerald-50 text-emerald-700",
    unreachable: "border-amber-200 bg-amber-50 text-amber-800",
  };

  const dotStyles: Record<HealthState, string> = {
    checking: "bg-slate-400",
    healthy: "bg-emerald-500",
    unreachable: "bg-amber-500",
  };

  const labels: Record<HealthState, string> = {
    checking: "Checking",
    healthy: "Connected",
    unreachable: "Unavailable",
  };

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">
            Backend API Connectivity
          </h2>
          <p className="mt-1 text-sm text-slate-500">
            Configured via <code className="font-mono text-xs text-slate-700">NEXT_PUBLIC_API_URL</code>
          </p>
        </div>
        <span
          className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium ${badgeStyles[status]}`}
        >
          <span className={`h-2 w-2 rounded-full ${dotStyles[status]}`} />
          {labels[status]}
        </span>
      </div>

      <dl className="mt-5 grid gap-4 border-t border-slate-100 pt-5 sm:grid-cols-2">
        <div>
          <dt className="text-xs font-medium uppercase tracking-wider text-slate-500">
            API Base URL
          </dt>
          <dd className="mt-1 font-mono text-sm text-slate-800">{normalizedUrl}</dd>
        </div>
        <div>
          <dt className="text-xs font-medium uppercase tracking-wider text-slate-500">
            Health Probe
          </dt>
          <dd className="mt-1 text-sm text-slate-700">{detail}</dd>
        </div>
      </dl>

      <div className="mt-5 flex flex-wrap items-center gap-3 border-t border-slate-100 pt-4 text-sm">
        <button
          type="button"
          onClick={handleRecheck}
          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          Re-check health
        </button>
        <a
          href={healthEndpoint}
          target="_blank"
          rel="noreferrer"
          className="text-xs font-medium text-slate-700 underline decoration-slate-300 underline-offset-4 hover:text-slate-900"
        >
          Open /health
        </a>
        <a
          href={docsEndpoint}
          target="_blank"
          rel="noreferrer"
          className="text-xs font-medium text-slate-700 underline decoration-slate-300 underline-offset-4 hover:text-slate-900"
        >
          Open API Docs
        </a>
      </div>
    </section>
  );
}
