"use client";

import { SampleOrders } from "@/components/SampleOrders";
import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { ProductIllustration } from "@/components/ProductIllustration";
import { AuthPanel } from "@/components/AuthPanel";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { StatusCard } from "@/components/StatusCard";
import { apiFetch, ApiError, getApiBaseUrl } from "@/lib/api";
import { formatMoney, type ProductResponse } from "@/lib/types";
import { useStorefrontSession } from "@/lib/useStorefrontSession";

export default function StorefrontHomePage() {
  const { token, user, tenantSlug, ready, updateTenantSlug, handleAuthChange } =
    useStorefrontSession();

  const [slugInput, setSlugInput] = useState<string | null>(null);
  const [products, setProducts] = useState<ProductResponse[]>([]);
  const [loadingProducts, setLoadingProducts] = useState(false);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [addingId, setAddingId] = useState<string | null>(null);

  useEffect(() => {
    if (!ready || !tenantSlug) {
      return;
    }
    let cancelled = false;
    Promise.resolve().then(() => {
      if (!cancelled) {
        setLoadingProducts(true);
        setCatalogError(null);
      }
    });
    apiFetch<ProductResponse[]>(
      `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/products`,
    )
      .then((items) => {
        if (!cancelled) {
          setProducts(items);
          setLoadingProducts(false);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setProducts([]);
          setCatalogError(
            err instanceof ApiError ? err.message : "Failed to load catalog",
          );
          setLoadingProducts(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [ready, tenantSlug]);

  const handleLoadStore = (e: FormEvent) => {
    e.preventDefault();
    setActionMessage(null);
    updateTenantSlug(slugInput ?? tenantSlug);
  };

  const handleAddToCart = async (productId: string) => {
    if (!tenantSlug || !token) return;
    setAddingId(productId);
    setActionMessage(null);
    try {
      await apiFetch(
        `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/cart/items`,
        {
          method: "POST",
          token,
          body: JSON.stringify({ product_id: productId, quantity: 1 }),
        },
      );
      setActionMessage("Added 1 item to cart.");
    } catch (err) {
      setActionMessage(
        err instanceof ApiError ? err.message : "Failed to add item to cart",
      );
    } finally {
      setAddingId(null);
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
          <section className="welcome">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                  Storefront
                </p>
                <h1 className="mt-1 text-2xl font-semibold tracking-tight text-slate-900">
                  {tenantSlug ? tenantSlug.split("-").map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join(" ") : "Find your store"}
                </h1>
                <p className="mt-1 text-sm text-slate-600">
                  Browse products, check your orders and track refunds.
                </p>
              </div>
              <form
                onSubmit={handleLoadStore}
                className="flex flex-wrap items-center gap-2"
              >
                <input
                  type="text"
                  required
                  aria-label="Store address"
                  placeholder="Store address, e.g. acme-store"
                  value={slugInput ?? tenantSlug}
                  onChange={(e) => setSlugInput(e.target.value)}
                  className="w-56 rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-500 focus:outline-none"
                />
                <button
                  type="submit"
                  className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800"
                >
                  Load Store
                </button>
              </form>
            </div>
          </section>
          <SampleOrders />

          <AuthPanel
            token={token}
            user={user}
            onAuthChange={handleAuthChange}
          />

          <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-base font-semibold text-slate-900">
                Product Catalog
              </h2>
              {actionMessage ? (
                <div className="flex items-center gap-3 text-xs font-medium text-slate-700">
                  <span>{actionMessage}</span>
                  {tenantSlug ? (
                    <Link
                      href={`/cart${tenantQuery}`}
                      className="underline decoration-slate-300 underline-offset-4 hover:text-slate-900"
                    >
                      View Cart
                    </Link>
                  ) : null}
                </div>
              ) : null}
            </div>

            {!tenantSlug ? (
              <p className="mt-4 text-sm text-slate-500">
                Enter the store address above to see its products.
              </p>
            ) : loadingProducts ? (
              <p className="mt-4 text-sm text-slate-500">Loading products...</p>
            ) : catalogError ? (
              <p className="mt-4 text-sm text-red-600">{catalogError}</p>
            ) : products.length === 0 ? (
              <p className="mt-4 text-sm text-slate-500">
                No active products found for{" "}
                <span className="font-mono">{tenantSlug}</span>.
              </p>
            ) : (
              <div className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {products.map((product) => (
                  <article
                    key={product.id}
                    className="product-card flex flex-col justify-between rounded-lg border border-slate-200 p-4"
                  >
                    <div>
                      <ProductIllustration name={product.name} />
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <h3 className="text-sm font-semibold text-slate-900">
                          {product.name}
                        </h3>
                        <span className="font-mono text-sm font-semibold text-slate-900">
                          {formatMoney(product.price_minor, product.currency)}
                        </span>
                      </div>
                      {product.description ? (
                        <p className="mt-2 line-clamp-2 text-xs leading-5 text-slate-600">
                          {product.description}
                        </p>
                      ) : null}
                      <p className="mt-2 text-xs text-slate-500">
                        {product.stock_quantity > 0
                          ? `${product.stock_quantity} in stock`
                          : "Out of stock"}
                      </p>
                    </div>

                    <div className="mt-4 flex items-center justify-between gap-2 border-t border-slate-100 pt-3">
                      <Link
                        href={`/products/${product.id}${tenantQuery}`}
                        className="text-xs font-medium text-slate-700 underline decoration-slate-300 underline-offset-4 hover:text-slate-900"
                      >
                        Details
                      </Link>
                      <button
                        type="button"
                        disabled={
                          !token ||
                          product.stock_quantity <= 0 ||
                          addingId === product.id
                        }
                        onClick={() => void handleAddToCart(product.id)}
                        className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        {addingId === product.id
                          ? "Adding..."
                          : !token
                            ? "Sign in to buy"
                            : "Add to Cart"}
                      </button>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>

          <details className="diagnostics">
            <summary>Connection details</summary>
            <StatusCard apiUrl={getApiBaseUrl()} />
          </details>
        </Container>
      </main>
    </div>
  );
}
