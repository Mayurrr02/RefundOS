"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { apiFetch, ApiError } from "@/lib/api";
import { formatMoney, type ProductResponse } from "@/lib/types";
import { useStorefrontSession } from "@/lib/useStorefrontSession";

export default function ProductDetailPage() {
  const params = useParams<{ productId: string }>();
  const productId = params.productId;
  const { token, tenantSlug, ready } = useStorefrontSession();

  const [product, setProduct] = useState<ProductResponse | null>(null);
  const [quantity, setQuantity] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!ready) return;
    if (!tenantSlug) {
      Promise.resolve().then(() => {
        setError("No tenant slug selected.");
        setLoading(false);
      });
      return;
    }

    let cancelled = false;
    apiFetch<ProductResponse>(
      `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/products/${encodeURIComponent(productId)}`,
    )
      .then((item) => {
        if (!cancelled) {
          setProduct(item);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.message : "Product not found");
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [ready, tenantSlug, productId]);

  const handleAdd = async () => {
    if (!tenantSlug || !token || !product) return;
    setSubmitting(true);
    setMessage(null);
    try {
      await apiFetch(
        `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/cart/items`,
        {
          method: "POST",
          token,
          body: JSON.stringify({ product_id: product.id, quantity }),
        },
      );
      setMessage(`Added ${quantity} × ${product.name} to cart.`);
    } catch (err) {
      setMessage(err instanceof ApiError ? err.message : "Failed to add item");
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
            <Link
              href={`/${tenantQuery}`}
              className="text-xs font-medium text-slate-600 hover:text-slate-900"
            >
              ← Back to Catalog
            </Link>
            <Link
              href={`/cart${tenantQuery}`}
              className="text-xs font-medium text-slate-700 underline decoration-slate-300 underline-offset-4 hover:text-slate-900"
            >
              Go to Cart
            </Link>
          </div>

          <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
            {loading ? (
              <p className="text-sm text-slate-500">Loading product...</p>
            ) : error || !product ? (
              <p className="text-sm text-red-600">{error ?? "Product not found"}</p>
            ) : (
              <div className="space-y-5">
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div>
                    <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
                      {product.name}
                    </h1>
                    {product.sku ? (
                      <p className="mt-1 font-mono text-xs text-slate-500">
                        SKU: {product.sku}
                      </p>
                    ) : null}
                  </div>
                  <p className="font-mono text-xl font-semibold text-slate-900">
                    {formatMoney(product.price_minor, product.currency)}
                  </p>
                </div>

                {product.description ? (
                  <p className="text-sm leading-6 text-slate-600">
                    {product.description}
                  </p>
                ) : null}

                <p className="text-xs text-slate-500">
                  Availability:{" "}
                  <span className="font-medium text-slate-700">
                    {product.stock_quantity > 0
                      ? `${product.stock_quantity} available`
                      : "Out of stock"}
                  </span>
                </p>

                <div className="flex flex-wrap items-center gap-3 border-t border-slate-100 pt-4">
                  <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
                    Qty
                    <input
                      type="number"
                      min={1}
                      max={Math.max(1, product.stock_quantity)}
                      value={quantity}
                      onChange={(e) =>
                        setQuantity(Math.max(1, Number(e.target.value) || 1))
                      }
                      className="w-20 rounded-md border border-slate-300 px-2.5 py-1.5 text-sm text-slate-900"
                    />
                  </label>
                  <button
                    type="button"
                    disabled={
                      !token || product.stock_quantity <= 0 || submitting
                    }
                    onClick={() => void handleAdd()}
                    className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {submitting
                      ? "Adding..."
                      : !token
                        ? "Sign in on Catalog to Buy"
                        : "Add to Cart"}
                  </button>
                  {message ? (
                    <span className="text-xs font-medium text-slate-700">
                      {message}
                    </span>
                  ) : null}
                </div>
              </div>
            )}
          </section>
        </Container>
      </main>
    </div>
  );
}
