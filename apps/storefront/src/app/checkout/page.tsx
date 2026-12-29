"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { apiFetch, ApiError } from "@/lib/api";
import type { CheckoutResponse } from "@/lib/types";
import { useStorefrontSession } from "@/lib/useStorefrontSession";

export default function CheckoutPage() {
  const router = useRouter();
  const { token, tenantSlug } = useStorefrontSession();

  const [idempotencyKey, setIdempotencyKey] = useState(() =>
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `chk-${Date.now()}-key`,
  );
  const [line1, setLine1] = useState("");
  const [city, setCity] = useState("");
  const [postalCode, setPostalCode] = useState("");
  const [country, setCountry] = useState("IN");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleCheckout = async (e: FormEvent) => {
    e.preventDefault();
    if (!tenantSlug || !token) return;
    setSubmitting(true);
    setError(null);

    const address = {
      line1: line1.trim(),
      city: city.trim(),
      postal_code: postalCode.trim(),
      country: country.trim().toUpperCase(),
    };

    try {
      const res = await apiFetch<CheckoutResponse>(
        `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/checkout`,
        {
          method: "POST",
          token,
          body: JSON.stringify({
            idempotency_key: idempotencyKey.trim(),
            shipping_address: address,
            billing_address: address,
          }),
        },
      );
      router.push(
        `/orders/${res.order.id}?tenant=${encodeURIComponent(tenantSlug)}&checkout=1`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Checkout failed");
    } finally {
      setSubmitting(false);
    }
  };

  const tenantQuery = tenantSlug
    ? `?tenant=${encodeURIComponent(tenantSlug)}`
    : "";

  return (
    <div className="min-h-screen bg-slate-50">
      <Header surfaceName="Storefront" port={3000} tenantSlug={tenantSlug} />
      <main className="py-8">
        <Container className="space-y-6">
          <div className="flex items-center justify-between">
            <h1 className="text-xl font-semibold text-slate-900">Checkout</h1>
            <Link
              href={`/cart${tenantQuery}`}
              className="text-xs font-medium text-slate-600 hover:text-slate-900"
            >
              ← Back to Cart
            </Link>
          </div>

          <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
            {!tenantSlug || !token ? (
              <p className="text-sm text-slate-500">
                Please select a tenant store and sign in on the Catalog page
                before checking out.
              </p>
            ) : (
              <form
                onSubmit={(e) => void handleCheckout(e)}
                className="space-y-5"
              >
                <div>
                  <label className="block text-xs font-medium uppercase tracking-wider text-slate-500">
                    Idempotency Key
                  </label>
                  <div className="mt-1 flex gap-2">
                    <input
                      type="text"
                      required
                      minLength={8}
                      maxLength={128}
                      value={idempotencyKey}
                      onChange={(e) => setIdempotencyKey(e.target.value)}
                      className="w-full rounded-md border border-slate-300 px-3 py-2 font-mono text-xs text-slate-800"
                    />
                    <button
                      type="button"
                      onClick={() =>
                        setIdempotencyKey(
                          typeof crypto !== "undefined" &&
                            typeof crypto.randomUUID === "function"
                            ? crypto.randomUUID()
                            : `chk-${Date.now()}-key`,
                        )
                      }
                      className="shrink-0 rounded-md border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                    >
                      Regenerate
                    </button>
                  </div>
                </div>

                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="sm:col-span-2">
                    <label className="block text-xs font-medium uppercase tracking-wider text-slate-500">
                      Address Line 1
                    </label>
                    <input
                      type="text"
                      required
                      placeholder="123 MG Road"
                      value={line1}
                      onChange={(e) => setLine1(e.target.value)}
                      className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium uppercase tracking-wider text-slate-500">
                      City
                    </label>
                    <input
                      type="text"
                      required
                      placeholder="Bengaluru"
                      value={city}
                      onChange={(e) => setCity(e.target.value)}
                      className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium uppercase tracking-wider text-slate-500">
                      Postal Code
                    </label>
                    <input
                      type="text"
                      required
                      placeholder="560001"
                      value={postalCode}
                      onChange={(e) => setPostalCode(e.target.value)}
                      className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium uppercase tracking-wider text-slate-500">
                      Country
                    </label>
                    <input
                      type="text"
                      required
                      maxLength={2}
                      value={country}
                      onChange={(e) => setCountry(e.target.value)}
                      className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900"
                    />
                  </div>
                </div>

                <div className="rounded-md border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
                  Totals, tax (18%), and shipping are calculated authoritatively
                  by the backend. Payment confirmation is finalized only via
                  backend/webhook verification.
                </div>

                {error ? (
                  <p className="text-xs font-medium text-red-600">{error}</p>
                ) : null}

                <button
                  type="submit"
                  disabled={submitting}
                  className="rounded-md bg-slate-900 px-5 py-2.5 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                >
                  {submitting ? "Placing Order..." : "Place Order & Initiate Payment"}
                </button>
              </form>
            )}
          </section>
        </Container>
      </main>
    </div>
  );
}
