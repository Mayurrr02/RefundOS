"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { SandboxPayment } from "@/components/SandboxPayment";
import { OrderRefundPanel } from "@/components/OrderRefundPanel";
import { apiFetch, ApiError } from "@/lib/api";
import { formatMoney, type OrderResponse } from "@/lib/types";
import { useStorefrontSession } from "@/lib/useStorefrontSession";

export default function OrderDetailPage() {
  const params = useParams<{ orderId: string }>();
  const orderId = params.orderId;
  const { token, tenantSlug, ready } = useStorefrontSession();

  const [order, setOrder] = useState<OrderResponse | null>(null);
  const [outcome, setOutcome] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!ready) return;
    const search = new URLSearchParams(window.location.search);
    const result = search.get("checkout");

    if (!tenantSlug || !token) {
      Promise.resolve().then(() => {
        setOutcome(result);
        setLoading(false);
      });
      return;
    }

    let cancelled = false;
    apiFetch<OrderResponse>(
      `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/orders/${encodeURIComponent(orderId)}`,
      { token },
    )
      .then((data) => {
        if (!cancelled) {
          setOutcome(result);
          setOrder(data);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setOutcome(result);
          setError(
            err instanceof ApiError ? err.message : "Failed to load order",
          );
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [ready, tenantSlug, token, orderId]);

  const tenantQuery = tenantSlug
    ? `?tenant=${encodeURIComponent(tenantSlug)}`
    : "";

  return (
    <div className="min-h-screen bg-slate-50">
      <Header surfaceName="Storefront" tenantSlug={tenantSlug} />
      <main className="py-8">
        <Container className="space-y-6">
          <div className="flex items-center justify-between">
            <h1 className="text-xl font-semibold text-slate-900">
              Order Details
            </h1>
            <Link
              href={`/orders${tenantQuery}`}
              className="text-xs font-medium text-slate-600 hover:text-slate-900"
            >
              ← All Orders
            </Link>
          </div>

          {order?.payment_attempts.some((attempt) => attempt.provider === "demo") ? (
            <section className="rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900">
              Demo order · Payment and refunds are simulated. No money moves.
            </section>
          ) : null}

          <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
            {!tenantSlug || !token ? (
              <p className="text-sm text-slate-500">
                Please sign in on the Catalog page to view this order.
              </p>
            ) : loading ? (
              <p className="text-sm text-slate-500">Loading order...</p>
            ) : error || !order ? (
              <p className="text-sm text-red-600">
                {error ?? "Order not found"}
              </p>
            ) : (
              <div className="space-y-6">
                <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
                  <div>
                    <p className="font-mono text-sm font-semibold text-slate-900">
                      {order.order_number}
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      Placed {new Date(order.created_at).toLocaleString()}
                    </p>
                  </div>
                  <span className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700">
                    {order.status}
                  </span>
                </div>

                {order.status === "pending_payment" &&
                  order.payment_attempts.some((a) => a.provider === "razorpay") && (
                    <SandboxPayment
                      key={order.id}
                      order={order}
                      token={token}
                      tenant={tenantSlug}
                      initialOutcome={outcome}
                      onRefresh={setOrder}
                    />
                  )}

                <div>
                  <h2 className="text-sm font-semibold text-slate-900">Items</h2>
                  <div className="mt-2 divide-y divide-slate-100">
                    {order.items.map((item) => (
                      <div
                        key={item.id}
                        className="flex items-center justify-between py-2.5 text-sm"
                      >
                        <div>
                          <p className="font-medium text-slate-900">
                            {item.product_name}
                          </p>
                          <p className="text-xs text-slate-500">
                            {item.quantity} ×{" "}
                            {formatMoney(item.unit_price_minor, order.currency)}
                          </p>
                        </div>
                        <span className="font-mono text-xs font-semibold text-slate-900">
                          {formatMoney(item.line_total_minor, order.currency)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>

                <dl className="grid gap-2 border-t border-slate-100 pt-4 text-sm sm:grid-cols-2">
                  <div className="flex justify-between sm:col-span-2">
                    <dt className="text-slate-500">Subtotal</dt>
                    <dd className="font-mono text-slate-800">
                      {formatMoney(order.subtotal_minor, order.currency)}
                    </dd>
                  </div>
                  <div className="flex justify-between sm:col-span-2">
                    <dt className="text-slate-500">Tax</dt>
                    <dd className="font-mono text-slate-800">
                      {formatMoney(order.tax_minor, order.currency)}
                    </dd>
                  </div>
                  <div className="flex justify-between sm:col-span-2">
                    <dt className="text-slate-500">Shipping</dt>
                    <dd className="font-mono text-slate-800">
                      {formatMoney(order.shipping_minor, order.currency)}
                    </dd>
                  </div>
                  <div className="flex justify-between border-t border-slate-200 pt-2 font-semibold sm:col-span-2">
                    <dt className="text-slate-900">Total</dt>
                    <dd className="font-mono text-slate-900">
                      {formatMoney(order.total_minor, order.currency)}
                    </dd>
                  </div>
                </dl>

                <div className="border-t border-slate-100 pt-4">
                  <h2 className="text-sm font-semibold text-slate-900">
                    Payment Attempts
                  </h2>
                  {order.payment_attempts.length === 0 ? (
                    <p className="mt-2 text-xs text-slate-500">
                      No payment attempts recorded.
                    </p>
                  ) : (
                    <div className="mt-2 space-y-2">
                      {order.payment_attempts.map((attempt) => (
                        <div
                          key={attempt.id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200 bg-slate-50 p-3 text-xs"
                        >
                          <div>
                            <span className="font-medium uppercase text-slate-700">
                              {attempt.provider}
                            </span>{" "}
                            <span className="font-mono text-slate-500">
                              {attempt.provider_order_id ?? attempt.id}
                            </span>
                            {attempt.failure_reason ? (
                              <p className="mt-1 text-red-600">
                                {attempt.failure_reason}
                              </p>
                            ) : null}
                          </div>
                          <div className="flex items-center gap-3">
                            <span className="font-mono font-medium text-slate-800">
                              {formatMoney(
                                attempt.amount_minor,
                                attempt.currency,
                              )}
                            </span>
                            <span className="rounded-full border border-slate-200 bg-white px-2.5 py-0.5 font-medium text-slate-700">
                              {attempt.status}
                            </span>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}
          </section>

          {order && token && tenantSlug ? (
            <OrderRefundPanel
              tenantSlug={tenantSlug}
              token={token}
              order={order}
            />
          ) : null}
        </Container>
      </main>
    </div>
  );
}
