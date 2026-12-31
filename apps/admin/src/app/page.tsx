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
    const fieldsForm = e.currentTarget as HTMLFormElement;
    const fields = new FormData(fieldsForm);
    setCreating(true);
    setError(null);
    try {
      const created = await apiFetch<TenantWithMembershipResponse>(
        "/api/v1/tenants",
        {
          method: "POST",
          token,
          body: JSON.stringify({
            store: {currency: fields.get("currency"),time_zone:fields.get("zone"),
              tax_bps:Math.round(Number(fields.get("tax"))*100),
              shipping_minor:Number(fields.get("shipping")),
              free_shipping_minor:fields.get("free") ? Number(fields.get("free")) : null},
            auto_refund_threshold_minor:Number(fields.get("threshold")),
            return_window_days:Number(fields.get("days")),
            require_photo:fields.has("photo"),require_video:fields.has("video"),
            name: tenantName.trim(),
            slug: tenantSlug.trim().toLowerCase(),
          }),
        },
      );
      fieldsForm.reset();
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
        tenantSlug={currentTenant?.slug}
      />
      <main className="py-8">
        <Container className="space-y-6">
          <section className="welcome">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Administration
            </p>
            <h1 className="mt-1 text-2xl font-semibold tracking-tight text-slate-900">
              Store management
            </h1>
            <p className="mt-1 text-sm text-slate-600">
              Manage inventory, orders and refund activity across your stores.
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
                        : "Choose a store to continue."}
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
                  Set up a store
                </h2>
                <form
                  onSubmit={(e) => void handleCreateTenant(e)}
                  className="mt-4 grid gap-3 sm:grid-cols-2"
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
                  <fieldset className="col-span-full grid gap-3 sm:grid-cols-2 lg:grid-cols-3 text-sm text-slate-700">
                    <legend className="mb-2 font-semibold">Store settings</legend>
                    <label>Currency
                      <input list="store-currencies" name="currency" required pattern="[A-Za-z]{3}" defaultValue="INR" className="block w-full rounded-md border p-2 uppercase" />
                    </label>
                    <datalist id="store-currencies">
                      {["INR","GBP","AED","USD","EUR","CAD","JPY","KWD","SGD","AUD","NZD","SAR"].map(code => <option value={code} key={code}/>)}
                    </datalist>
                    <label>Time zone
                      <input list="store-zones" name="zone" required defaultValue={Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"} className="block w-full rounded-md border p-2" />
                    </label>
                    <datalist id="store-zones">
                      {["UTC","Asia/Kolkata","Asia/Dubai","Europe/London","Europe/Paris","America/New_York","America/Los_Angeles","Asia/Tokyo","Australia/Sydney"].map(zone => <option value={zone} key={zone}/>)}
                    </datalist>
                    <p className="col-span-full text-xs">Use a three-letter currency code and an IANA zone such as Europe/London. Enter money in minor units (100 USD cents = $1, 100 JPY = ¥100). Set tax and shipping for your store.</p>
                    {([["tax","Flat tax (%)",0],["shipping","Shipping fee",0],["free","Free shipping from",""],["days","Return window (days)",30],["threshold","Auto-refund limit",0]] as const).map(([name,label,value])=>(
                      <label key={name}>{label}<input type="number" name={name} min="0" step={name==="tax"?0.01:1} max={name==="tax"?100:name==="days"?365:undefined} required={name!=="free"} defaultValue={value} className="block w-full rounded-md border p-2" /></label>
                    ))}
                    <p className="col-span-full text-xs">Zero disables automatic refunds. Required uploads always go to a reviewer. Leave the free shipping threshold blank to charge the fee on all orders.</p>
                    <label><input name="photo" type="checkbox" /> Require photo</label>
                    <label><input name="video" type="checkbox" /> Require MP4 video</label>
                  </fieldset>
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

          <details className="diagnostics">
            <summary>Connection details</summary>
            <StatusCard apiUrl={getApiBaseUrl()} />
          </details>
        </Container>
      </main>
    </div>
  );
}
