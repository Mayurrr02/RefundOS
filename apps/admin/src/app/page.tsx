"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { AuthPanel } from "@/components/AuthPanel";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { StatusCard } from "@/components/StatusCard";
import { apiFetch, ApiError, getApiBaseUrl } from "@/lib/api";
import type { TenantWithMembershipResponse } from "@/lib/types";
import { useAdminSession } from "@/lib/useAdminSession";

export default function AdminHomePage() {
  const {
    token,
    user,
    memberships,
    currentTenant,
    handleAuthChange,
    switchTenant,
  } = useAdminSession();

  const [tenantName, setTenantName] = useState("");
  const [tenantSlug, setTenantSlug] = useState("");
  const [creating, setCreating] = useState(false);
  const [switchingId, setSwitchingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleCreateTenant = async (e: FormEvent) => {
    e.preventDefault();
    if (!token) return;
    setCreating(true);
    setError(null);
    try {
      const created = await apiFetch<TenantWithMembershipResponse>(
        "/api/v1/tenants",
        {
          method: "POST",
          token,
          body: JSON.stringify({
            name: tenantName.trim(),
            slug: tenantSlug.trim().toLowerCase(),
          }),
        },
      );
      setTenantName("");
      setTenantSlug("");
      await switchTenant(created.tenant.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create tenant");
    } finally {
      setCreating(false);
    }
  };

  const handleSwitch = async (tenantId: string) => {
    setSwitchingId(tenantId);
    setError(null);
    try {
      await switchTenant(tenantId);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to switch tenant");
    } finally {
      setSwitchingId(null);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50">
      <Header
        surfaceName="Admin"
        port={3001}
        tenantSlug={currentTenant?.slug}
      />
      <main className="py-8">
        <Container className="space-y-6">
          <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Tenant Administration Console
            </p>
            <h1 className="mt-1 text-2xl font-semibold tracking-tight text-slate-900">
              RefundOS Admin
            </h1>
            <p className="mt-1 text-sm text-slate-600">
              Manage your tenant workspace, product catalog, inventory, and
              tenant-scoped orders.
            </p>
          </section>

          <AuthPanel
            token={token}
            user={user}
            onAuthChange={handleAuthChange}
          />

          {token && user ? (
            <>
              <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <h2 className="text-sm font-semibold text-slate-900">
                      Active Tenant Workspace
                    </h2>
                    <p className="mt-1 text-xs text-slate-500">
                      {currentTenant
                        ? `Active: ${currentTenant.name} (${currentTenant.slug})`
                        : "Select a tenant below to issue a tenant-scoped JWT."}
                    </p>
                  </div>
                  {currentTenant ? (
                    <div className="flex gap-2">
                      <Link
                        href="/products"
                        className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
                      >
                        Manage Products
                      </Link>
                      <Link
                        href="/orders"
                        className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        View Orders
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
                    No tenant memberships yet. Create a tenant below.
                  </p>
                )}
              </section>

              <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
                <h2 className="text-sm font-semibold text-slate-900">
                  Create New Tenant
                </h2>
                <form
                  onSubmit={(e) => void handleCreateTenant(e)}
                  className="mt-4 grid gap-3 sm:grid-cols-3"
                >
                  <input
                    type="text"
                    required
                    minLength={2}
                    placeholder="Business name (e.g. Acme Store)"
                    value={tenantName}
                    onChange={(e) => setTenantName(e.target.value)}
                    className="rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900"
                  />
                  <input
                    type="text"
                    required
                    minLength={2}
                    pattern="^[a-z0-9]+(?:-[a-z0-9]+)*$"
                    placeholder="Slug (e.g. acme-store)"
                    value={tenantSlug}
                    onChange={(e) => setTenantSlug(e.target.value)}
                    className="rounded-md border border-slate-300 px-3 py-2 font-mono text-sm text-slate-900"
                  />
                  <button
                    type="submit"
                    disabled={creating}
                    className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                  >
                    {creating ? "Creating..." : "Create Tenant"}
                  </button>
                </form>
                {error ? (
                  <p className="mt-3 text-xs font-medium text-red-600">
                    {error}
                  </p>
                ) : null}
              </section>
            </>
          ) : null}

          <StatusCard apiUrl={getApiBaseUrl()} />
        </Container>
      </main>
    </div>
  );
}
