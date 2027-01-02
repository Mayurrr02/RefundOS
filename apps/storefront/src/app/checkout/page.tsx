"use client";

import { SampleOrders } from "@/components/SampleOrders";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { apiFetch, ApiError } from "@/lib/api";
import { pay, payableAttempt, type PaymentMode } from "@/lib/razorpay";
import { formatMoney, type CartResponse, type CheckoutResponse } from "@/lib/types";
import { useStorefrontSession } from "@/lib/useStorefrontSession";

export default function CheckoutPage() {
  const router = useRouter();
  const { token, tenantSlug } = useStorefrontSession();

  const [idempotencyKey] = useState(() =>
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

  const [mode, setMode] = useState<PaymentMode>();
  const provider = mode?.payment_provider;
  const demo = provider === "demo";
  useEffect(() => {
    const controller = new AbortController();
    apiFetch<PaymentMode>("/api/v1/status", { signal: controller.signal })
      .then((data) => {
        if (data.payment_provider === "demo" ||
            (data.payment_provider === "razorpay" && data.razorpay_key_id?.startsWith("rzp_test_"))) {
          setMode(data);
        } else {
          setError("Sandbox payments are unavailable. No order has been placed.");
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setError("Could not verify payment mode. Refresh to retry.");
      });
    return () => controller.abort();
  }, []);

  const [quote, setQuote] = useState<{ cart: CartResponse; tenant: string; token: string }>();
  const cart = quote && quote.tenant === tenantSlug && quote.token === token ? quote.cart : undefined;
  useEffect(() => {
    if (!tenantSlug || !token) return;
    const controller = new AbortController();
    apiFetch<CartResponse>(`/api/v1/storefront/${encodeURIComponent(tenantSlug)}/cart`, {
      token, signal: controller.signal,
    }).then((data) => {
      if (controller.signal.aborted) return;
      if (!data.items.length) setError("Your cart is empty.");
      else if (!Number.isSafeInteger(data.total_minor)) setError("Could not confirm your total. Refresh to retry.");
      else setQuote({ cart: data, tenant: tenantSlug, token });
    }).catch(() => {
      if (!controller.signal.aborted) setError("Could not load your total. Refresh to retry.");
    });
    return () => controller.abort();
  }, [tenantSlug, token]);

  const handleCheckout = async (e: FormEvent) => {
    e.preventDefault();
    if (!tenantSlug || !token || !mode || !provider || !cart || submitting) return;
    setSubmitting(true);
    setError(null);

    const address = demo ? { demo: true } : {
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
            expected_total_minor: cart.total_minor,
            expected_currency: cart.currency,
            shipping_address: address,
            billing_address: address,
          }),
        },
      );
      const outcome = !demo && payableAttempt(res.order)
        ? await pay(res.order, mode, tenantSlug, token)
        : "1";
      router.replace(
        `/orders/${res.order.id}?tenant=${encodeURIComponent(tenantSlug)}&checkout=${outcome}`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Checkout failed");

      setSubmitting(false);
    }
  };

  const tenantQuery = tenantSlug
    ? `?tenant=${encodeURIComponent(tenantSlug)}`
    : "";

  return (
    <div className="min-h-screen bg-slate-50">
      <Header surfaceName="Storefront" tenantSlug={tenantSlug} />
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

          <SampleOrders />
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
                {demo ? (
                  <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-5 text-sm text-emerald-900">
                    <h2>Simulated checkout</h2>
                    <p className="mt-2">Use a sample payment to test a complete purchase and refund. No charge or shipment will occur.</p>
                  </div>
                ) : provider ? (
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

                ) : !error ? <p>Checking payment mode…</p> : null}

                {error ? (
                  <p className="text-xs font-medium text-red-600">{error}</p>
                ) : null}

                {cart ? (
                  <dl aria-label="Order summary" className="space-y-2 rounded-lg bg-slate-50 p-4 text-sm text-slate-800">
                    {([["Subtotal", cart.subtotal_minor], ["Tax", cart.tax_minor],
                       ["Shipping", cart.shipping_minor], ["Total", cart.total_minor]] as const).map(([label, value]) => (
                      <div key={label} className="flex justify-between last:border-t last:pt-2 last:font-semibold">
                        <dt>{label}</dt><dd>{formatMoney(value, cart.currency)}</dd>
                      </div>
                    ))}
                  </dl>
                ) : !error && <p>Calculating total…</p>}
                <button
                  type="submit"
                  disabled={submitting || !provider || !cart}
                  className="rounded-md bg-slate-900 px-5 py-2.5 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                >
                  {submitting ? "Placing order…" : demo ? "Place demo order" : "Start sandbox payment"}
                </button>
              </form>
            )}
          </section>
        </Container>
      </main>
    </div>
  );
}
