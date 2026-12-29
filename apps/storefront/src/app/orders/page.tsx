"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { apiFetch, ApiError } from "@/lib/api";
import { formatMoney, type OrderResponse } from "@/lib/types";
import { useStorefrontSession } from "@/lib/useStorefrontSession";

export default function OrdersPage() {
  const { token, tenantSlug, ready } = useStorefrontSession();
  const [orders, setOrders] = useState<OrderResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!ready) return;
    if (!tenantSlug || !token) {
      Promise.resolve().then(() => setLoading(false));
      return;
    }

    let cancelled = false;
    apiFetch<OrderResponse[]>(
      `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/orders`,
      { token },
    )
      .then((data) => {
        if (!cancelled) {
          setOrders(data);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(
            err instanceof ApiError ? err.message : "Failed to load orders",
          );
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [ready, tenantSlug, token]);

  const tenantQuery = tenantSlug
    ? `?tenant=${encodeURIComponent(tenantSlug)}`
    : "";

  return (
    <div className="min-h-screen bg-slate-50">
      <Header surfaceName="Storefront" port={3000} tenantSlug={tenantSlug} />
      <main className="py-8">
        <Container className="space-y-6">
          <div className="flex items-center justify-between">
            <h1 className="text-xl font-semibold text-slate-900">
              Order History
            </h1>
            <Link
              href={`/${tenantQuery}`}
              className="text-xs font-medium text-slate-600 hover:text-slate-900"
            >
              ← Back to Catalog
            </Link>
          </div>

          <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
            {!tenantSlug || !token ? (
              <p className="text-sm text-slate-500">
                Select a tenant store and sign in on the Catalog page to view
                your orders.
              </p>
            ) : loading ? (
              <p className="text-sm text-slate-500">Loading orders...</p>
            ) : error ? (
              <p className="text-sm text-red-600">{error}</p>
            ) : orders.length === 0 ? (
              <p className="text-sm text-slate-500">No orders placed yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                    <tr>
                      <th className="py-2 pr-4">Order</th>
                      <th className="py-2 pr-4">Status</th>
                      <th className="py-2 pr-4">Total</th>
                      <th className="py-2 pr-4">Created</th>
                      <th className="py-2 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {orders.map((order) => (
                      <tr key={order.id}>
                        <td className="py-3 pr-4 font-mono text-xs font-medium text-slate-900">
                          {order.order_number}
                        </td>
                        <td className="py-3 pr-4">
                          <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-xs font-medium text-slate-700">
                            {order.status}
                          </span>
                        </td>
                        <td className="py-3 pr-4 font-mono text-xs text-slate-800">
                          {formatMoney(order.total_minor, order.currency)}
                        </td>
                        <td className="py-3 pr-4 text-xs text-slate-500">
                          {new Date(order.created_at).toLocaleString()}
                        </td>
                        <td className="py-3 text-right">
                          <Link
                            href={`/orders/${order.id}${tenantQuery}`}
                            className="text-xs font-medium text-slate-700 underline decoration-slate-300 underline-offset-4 hover:text-slate-900"
                          >
                            View Details
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </Container>
      </main>
    </div>
  );
}
