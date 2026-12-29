"use client";

import Link from "next/link";
import { useState } from "react";
import { AuthPanel } from "@/components/AuthPanel";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { StatusCard } from "@/components/StatusCard";
import { ApiError, getApiBaseUrl } from "@/lib/api";
import { useSupportSession } from "@/lib/useSupportSession";

export default function SupportHomePage() {
  const {
    token,
    user,
    memberships,
    currentTenant,
    reviewerCheck,
    handleAuthChange,
    switchTenant,
  } = useSupportSession();

  const [switchingId, setSwitchingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleSwitch = async (tenantId: string) => {
    setSwitchingId(tenantId);
    setError(null);
    try {
      await switchTenant(tenantId);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to switch tenant",
      );
    } finally {
      setSwitchingId(null);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50">
      <Header
        surfaceName="Support"
        tenantSlug={currentTenant?.slug}
      />
      <main className="py-8">
        <Container className="space-y-6">
          <section className="welcome">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Support
            </p>
            <h1 className="mt-1 text-2xl font-semibold tracking-tight text-slate-900">
              Refund review
            </h1>
            <p className="mt-1 text-sm text-slate-600">
              Check order details and decide which refund requests to approve.
            </p>
          </section>

          <AuthPanel
            token={token}
            user={user}
            onAuthChange={handleAuthChange}
          />

          {token && user ? (
            <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div>
                  <h2 className="text-sm font-semibold text-slate-900">
                    Your stores
                  </h2>
                  <p className="mt-1 text-xs text-slate-500">
                    {currentTenant
                      ? `Active: ${currentTenant.name} (${currentTenant.slug})`
                      : "Choose a store to continue."}
                  </p>
                </div>
                {currentTenant ? (
                  <div className="flex items-center gap-3">
                    {reviewerCheck ? (
                      <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700">
                        Verified role: {reviewerCheck.role}
                      </span>
                    ) : null}
                    <Link
                      href="/orders"
                      className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
                    >
                      Inspect Orders
                    </Link>
                  </div>
                ) : null}
              </div>

              {memberships.length > 0 ? (
                <div className="mt-4 divide-y divide-slate-100 border-t border-slate-100">
                  {memberships.map((m) => {
                    const isActive = currentTenant?.id === m.tenant_id;
                    return (
                      <div
                        key={m.membership_id}
                        className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm"
                      >
                        <div>
                          <span className="font-medium text-slate-900">
                            {m.tenant_name}
                          </span>{" "}
                          <span className="font-mono text-xs text-slate-500">
                            ({m.tenant_slug})
                          </span>
                          <span className="ml-2 rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs text-slate-600">
                            {m.role}
                          </span>
                        </div>
                        <button
                          type="button"
                          disabled={isActive || switchingId === m.tenant_id}
                          onClick={() => void handleSwitch(m.tenant_id)}
                          className="rounded-md border border-slate-300 bg-white px-3 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-default disabled:bg-slate-100 disabled:text-slate-400"
                        >
                          {isActive
                            ? "Active"
                            : switchingId === m.tenant_id
                              ? "Switching..."
                              : "Switch"}
                        </button>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <p className="mt-4 text-xs text-slate-500">
                  No tenant memberships assigned to this account.
                </p>
              )}
              {error ? (
                <p className="mt-3 text-xs font-medium text-red-600">{error}</p>
              ) : null}
            </section>
          ) : null}

          <details className="diagnostics">
            <summary>Connection details</summary>
            <StatusCard apiUrl={getApiBaseUrl()} />
          </details>
        </Container>
      </main>
    </div>
  );
}
