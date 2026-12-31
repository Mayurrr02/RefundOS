"use client";

import { currencyInput } from "../../../../../packages/ui/money";
import Link from "next/link";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { apiFetch, ApiError } from "@/lib/api";
import { formatMoney, type ProductResponse } from "@/lib/types";
import { useAdminSession } from "@/lib/useAdminSession";

export default function AdminProductsPage() {
  const { token, currentTenant, ready } = useAdminSession();

  const [products, setProducts] = useState<ProductResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [sku, setSku] = useState("");
  const [fallbackCurrency, setCurrency] = useState("INR");
  const currency = currentTenant?.store?.currency ?? fallbackCurrency;
  const [price, setPrice] = useState("");
  const [stockQty, setStockQty] = useState("10");
  const [description, setDescription] = useState("");
  const [creating, setCreating] = useState(false);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [editPrice, setEditPrice] = useState("");
  const [editStockQty, setEditStockQty] = useState("");
  const [savingId, setSavingId] = useState<string | null>(null);

  const loadProducts = useCallback(async () => {
    if (!token || !currentTenant) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<ProductResponse[]>("/api/v1/products", {
        token,
      });
      setProducts(data);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load products",
      );
    } finally {
      setLoading(false);
    }
  }, [token, currentTenant]);

  useEffect(() => {
    if (!ready) return;
    void Promise.resolve().then(() => loadProducts());
  }, [ready, loadProducts]);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    if (!token) return;
    const priceMinor = currencyInput(currency).toMinor(price);
    if (priceMinor === null) {
      setError(`Enter a valid price in ${currency}.`);
      return;
    }
    setCreating(true);
    setError(null);
    try {
      await apiFetch<ProductResponse>("/api/v1/products", {
        method: "POST",
        token,
        body: JSON.stringify({
          name: name.trim(),
          slug: slug.trim().toLowerCase(),
          sku: sku.trim() || null,
          price_minor: priceMinor,
          currency,
          stock_quantity: Number.parseInt(stockQty, 10) || 0,
          description: description.trim() || null,
          is_active: true,
        }),
      });
      setName("");
      setSlug("");
      setSku("");
      setPrice("");
      setDescription("");
      await loadProducts();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to create product",
      );
    } finally {
      setCreating(false);
    }
  };

  const handleToggleActive = async (product: ProductResponse) => {
    if (!token) return;
    setSavingId(product.id);
    setError(null);
    try {
      await apiFetch<ProductResponse>(`/api/v1/products/${product.id}`, {
        method: "PATCH",
        token,
        body: JSON.stringify({ is_active: !product.is_active }),
      });
      await loadProducts();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to update product",
      );
    } finally {
      setSavingId(null);
    }
  };

  const startEdit = (product: ProductResponse) => {
    setEditingId(product.id);
    setEditName(product.name);
    setEditPrice(currencyInput(product.currency).fromMinor(product.price_minor));
    setEditStockQty(String(product.stock_quantity));
  };

  const handleSaveEdit = async (product: ProductResponse) => {
    if (!token) return;
    const priceMinor = currencyInput(product.currency).toMinor(editPrice);
    if (priceMinor === null) {
      setError(`Enter a valid price in ${product.currency}.`);
      return;
    }
    setSavingId(product.id);
    setError(null);
    try {
      await apiFetch<ProductResponse>(`/api/v1/products/${product.id}`, {
        method: "PATCH",
        token,
        body: JSON.stringify({
          name: editName.trim(),
          price_minor: priceMinor,
          stock_quantity: Number.parseInt(editStockQty, 10) || 0,
        }),
      });
      setEditingId(null);
      await loadProducts();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to save product",
      );
    } finally {
      setSavingId(null);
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
          <div className="flex items-center justify-between">
            <h1 className="text-xl font-semibold text-slate-900">
              Product Catalog Management
            </h1>
            <Link
              href="/"
              className="text-xs font-medium text-slate-600 hover:text-slate-900"
            >
              ← Workspace Overview
            </Link>
          </div>

          {!token || !currentTenant ? (
            <section className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-500 shadow-xs">
              Sign in and select an active tenant on the{" "}
              <Link href="/" className="underline">
                Overview
              </Link>{" "}
              page to manage products.
            </section>
          ) : (
            <>
              <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
                <h2 className="text-sm font-semibold text-slate-900">
                  Add Product
                </h2>
                <form
                  onSubmit={(e) => void handleCreate(e)}
                  className="mt-4 grid gap-3 sm:grid-cols-3"
                >
                  <input
                    type="text"
                    required
                    placeholder="Product name"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    className="rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900"
                  />
                  <input
                    type="text"
                    required
                    pattern="^[a-z0-9]+(?:-[a-z0-9]+)*$"
                    placeholder="Slug (e.g. wireless-mouse)"
                    value={slug}
                    onChange={(e) => setSlug(e.target.value)}
                    className="rounded-md border border-slate-300 px-3 py-2 font-mono text-sm text-slate-900"
                  />
                  <input
                    type="text"
                    placeholder="SKU (optional)"
                    value={sku}
                    onChange={(e) => setSku(e.target.value)}
                    className="rounded-md border border-slate-300 px-3 py-2 font-mono text-sm text-slate-900"
                  />
                  <div className="flex gap-2">
                    {!currentTenant.store?.currency && (
                      <select
                        aria-label="Product currency"
                        value={currency}
                        onChange={(e) => setCurrency(e.target.value)}
                        className="rounded-md border border-slate-300 px-2 text-sm text-slate-900"
                      >
                        <option value="INR">₹ INR</option>
                        <option value="USD">$ USD</option>
                      </select>
                    )}
                    <input
                      type="number"
                      required
                      min={0}
                      step={currencyInput(currency).step}
                      aria-label={`Price (${currency})`}
                      placeholder={`Price (${currency})`}
                      value={price}
                      onChange={(e) => setPrice(e.target.value)}
                      className="min-w-0 flex-1 rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900"
                    />
                  </div>
                  <input
                    type="number"
                    required
                    min={0}
                    placeholder="Stock quantity"
                    value={stockQty}
                    onChange={(e) => setStockQty(e.target.value)}
                    className="rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900"
                  />
                  <input
                    type="text"
                    placeholder="Description (optional)"
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    className="rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900"
                  />
                  <div className="sm:col-span-3">
                    <button
                      type="submit"
                      disabled={creating}
                      className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                    >
                      {creating ? "Creating..." : "Create Product"}
                    </button>
                  </div>
                </form>
                {error ? (
                  <p className="mt-3 text-xs font-medium text-red-600">
                    {error}
                  </p>
                ) : null}
              </section>

              <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
                <h2 className="text-sm font-semibold text-slate-900">
                  Products ({products.length})
                </h2>
                {loading ? (
                  <p className="mt-4 text-sm text-slate-500">
                    Loading products...
                  </p>
                ) : products.length === 0 ? (
                  <p className="mt-4 text-sm text-slate-500">
                    No products created yet.
                  </p>
                ) : (
                  <div className="mt-4 overflow-x-auto">
                    <table className="w-full text-left text-sm">
                      <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                        <tr>
                          <th className="py-2 pr-4">Product</th>
                          <th className="py-2 pr-4">Price</th>
                          <th className="py-2 pr-4">Stock</th>
                          <th className="py-2 pr-4">Status</th>
                          <th className="py-2 text-right">Actions</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {products.map((product) => {
                          const isEditing = editingId === product.id;
                          return (
                            <tr key={product.id}>
                              <td className="py-3 pr-4">
                                {isEditing ? (
                                  <input
                                    type="text"
                                    value={editName}
                                    onChange={(e) =>
                                      setEditName(e.target.value)
                                    }
                                    className="w-44 rounded border border-slate-300 px-2 py-1 text-xs"
                                  />
                                ) : (
                                  <div>
                                    <p className="font-medium text-slate-900">
                                      {product.name}
                                    </p>
                                    <p className="font-mono text-xs text-slate-500">
                                      {product.slug}
                                      {product.sku ? ` · ${product.sku}` : ""}
                                    </p>
                                  </div>
                                )}
                              </td>
                              <td className="py-3 pr-4 font-mono text-xs text-slate-800">
                                {isEditing ? (
                                  <input
                                    type="number"
                                    min={0}
                                    step={currencyInput(product.currency).step}
                                    aria-label={`Price (${product.currency})`}
                                    value={editPrice}
                                    onChange={(e) =>
                                      setEditPrice(e.target.value)
                                    }
                                    className="w-24 rounded border border-slate-300 px-2 py-1 text-xs"
                                  />
                                ) : (
                                  formatMoney(
                                    product.price_minor,
                                    product.currency,
                                  )
                                )}
                              </td>
                              <td className="py-3 pr-4 font-mono text-xs text-slate-800">
                                {isEditing ? (
                                  <input
                                    type="number"
                                    min={0}
                                    value={editStockQty}
                                    onChange={(e) =>
                                      setEditStockQty(e.target.value)
                                    }
                                    className="w-20 rounded border border-slate-300 px-2 py-1 text-xs"
                                  />
                                ) : (
                                  product.stock_quantity
                                )}
                              </td>
                              <td className="py-3 pr-4">
                                <span
                                  className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                                    product.is_active
                                      ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                                      : "border-slate-200 bg-slate-100 text-slate-600"
                                  }`}
                                >
                                  {product.is_active ? "Active" : "Inactive"}
                                </span>
                              </td>
                              <td className="py-3 text-right">
                                <div className="flex justify-end gap-2">
                                  {isEditing ? (
                                    <>
                                      <button
                                        type="button"
                                        disabled={savingId === product.id}
                                        onClick={() =>
                                          void handleSaveEdit(product)
                                        }
                                        className="rounded border border-slate-300 bg-slate-900 px-2.5 py-1 text-xs font-medium text-white"
                                      >
                                        Save
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => setEditingId(null)}
                                        className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700"
                                      >
                                        Cancel
                                      </button>
                                    </>
                                  ) : (
                                    <>
                                      <button
                                        type="button"
                                        onClick={() => startEdit(product)}
                                        className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                                      >
                                        Edit
                                      </button>
                                      <button
                                        type="button"
                                        disabled={savingId === product.id}
                                        onClick={() =>
                                          void handleToggleActive(product)
                                        }
                                        className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                                      >
                                        {product.is_active
                                          ? "Deactivate"
                                          : "Activate"}
                                      </button>
                                    </>
                                  )}
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </>
          )}
        </Container>
      </main>
    </div>
  );
}
