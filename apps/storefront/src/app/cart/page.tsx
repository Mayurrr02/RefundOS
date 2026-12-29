"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { apiFetch, ApiError } from "@/lib/api";
import { formatMoney, type CartResponse } from "@/lib/types";
import { useStorefrontSession } from "@/lib/useStorefrontSession";

export default function CartPage() {
  const { token, tenantSlug, ready } = useStorefrontSession();
  const [cart, setCart] = useState<CartResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [removingId, setRemovingId] = useState<string | null>(null);

  const loadCart = useCallback(async () => {
    if (!tenantSlug || !token) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<CartResponse>(
        `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/cart`,
        { token },
      );
      setCart(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load cart");
    } finally {
      setLoading(false);
    }
  }, [tenantSlug, token]);

  useEffect(() => {
    if (!ready) return;
    void Promise.resolve().then(() => loadCart());
  }, [ready, loadCart]);

  const handleRemove = async (productId: string) => {
    if (!tenantSlug || !token) return;
    setRemovingId(productId);
    try {
      const updated = await apiFetch<CartResponse>(
        `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/cart/items/${encodeURIComponent(productId)}`,
        { method: "DELETE", token },
      );
      setCart(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to remove item");
    } finally {
      setRemovingId(null);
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
            <h1 className="text-xl font-semibold text-slate-900">
              Shopping Cart
            </h1>
            <Link
              href={`/${tenantQuery}`}
              className="text-xs font-medium text-slate-600 hover:text-slate-900"
            >
              ← Continue Shopping
            </Link>
          </div>

          <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
            {!tenantSlug ? (
              <p className="text-sm text-slate-500">
                Select a tenant store on the Catalog page first.
              </p>
            ) : !token ? (
              <p className="text-sm text-slate-500">
                Please sign in on the Catalog page to view your cart.
              </p>
            ) : loading ? (
              <p className="text-sm text-slate-500">Loading cart...</p>
            ) : error ? (
              <p className="text-sm text-red-600">{error}</p>
            ) : !cart || cart.items.length === 0 ? (
              <p className="text-sm text-slate-500">Your cart is empty.</p>
            ) : (
              <div className="space-y-5">
                <div className="divide-y divide-slate-100">
                  {cart.items.map((item) => (
                    <div
                      key={item.id}
                      className="flex flex-wrap items-center justify-between gap-4 py-3"
                    >
                      <div>
                        <p className="text-sm font-medium text-slate-900">
                          {item.product_name}
                        </p>
                        <p className="mt-0.5 text-xs text-slate-500">
                          {item.quantity} ×{" "}
                          {formatMoney(item.unit_price_minor, item.currency)}
                        </p>
                      </div>
                      <div className="flex items-center gap-4">
                        <span className="font-mono text-sm font-semibold text-slate-900">
                          {formatMoney(item.line_total_minor, item.currency)}
                        </span>
                        <button
                          type="button"
                          disabled={removingId === item.product_id}
                          onClick={() => void handleRemove(item.product_id)}
                          className="text-xs font-medium text-red-600 hover:text-red-700 disabled:opacity-50"
                        >
                          {removingId === item.product_id
                            ? "Removing..."
                            : "Remove"}
                        </button>
                      </div>
                    </div>
                  ))}
                </div>

                <div className="flex flex-wrap items-center justify-between gap-4 border-t border-slate-200 pt-4">
                  <div>
                    <p className="text-xs uppercase tracking-wider text-slate-500">
                      Subtotal (before tax & shipping)
                    </p>
                    <p className="mt-1 font-mono text-lg font-semibold text-slate-900">
                      {formatMoney(cart.subtotal_minor, cart.currency)}
                    </p>
                  </div>
                  <Link
                    href={`/checkout${tenantQuery}`}
                    className="rounded-md bg-slate-900 px-5 py-2.5 text-sm font-medium text-white hover:bg-slate-800"
                  >
                    Proceed to Checkout
                  </Link>
                </div>
              </div>
            )}
          </section>
        </Container>
      </main>
    </div>
  );
}
