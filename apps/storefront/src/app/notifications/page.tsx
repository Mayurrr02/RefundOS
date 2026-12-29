"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { apiFetch, ApiError } from "@/lib/api";
import type {
  InAppNotificationResponse,
  NotificationPreferenceResponse,
} from "@/lib/types";
import { useStorefrontSession } from "@/lib/useStorefrontSession";

export default function StorefrontNotificationsPage() {
  const { token, tenantSlug, ready } = useStorefrontSession();
  const [notifications, setNotifications] = useState<
    InAppNotificationResponse[]
  >([]);
  const [prefs, setPrefs] = useState<NotificationPreferenceResponse | null>(
    null,
  );
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [savingPrefs, setSavingPrefs] = useState(false);

  const loadNotifications = useCallback(async () => {
    if (!token || !tenantSlug) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const headers = { "X-Tenant-Slug": tenantSlug };
      const [list, prefData] = await Promise.all([
        apiFetch<InAppNotificationResponse[]>("/api/v1/notifications", {
          token,
          headers,
        }),
        apiFetch<NotificationPreferenceResponse>(
          "/api/v1/notifications/preferences",
          { token, headers },
        ),
      ]);
      setNotifications(list);
      setPrefs(prefData);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load notifications",
      );
    } finally {
      setLoading(false);
    }
  }, [token, tenantSlug]);

  useEffect(() => {
    if (!ready) return;
    void Promise.resolve().then(() => loadNotifications());
  }, [ready, loadNotifications]);

  const handleMarkRead = async (id: string) => {
    if (!token || !tenantSlug) return;
    try {
      const updated = await apiFetch<InAppNotificationResponse>(
        `/api/v1/notifications/${encodeURIComponent(id)}/read`,
        {
          method: "POST",
          token,
          headers: { "X-Tenant-Slug": tenantSlug },
        },
      );
      setNotifications((prev) =>
        prev.map((item) => (item.id === id ? updated : item)),
      );
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to mark as read",
      );
    }
  };

  const handleTogglePref = async (
    key: "in_app_enabled" | "email_enabled",
    value: boolean,
  ) => {
    if (!token || !tenantSlug || !prefs || savingPrefs) return;
    setSavingPrefs(true);
    try {
      const updated = await apiFetch<NotificationPreferenceResponse>(
        "/api/v1/notifications/preferences",
        {
          method: "PUT",
          token,
          headers: { "X-Tenant-Slug": tenantSlug },
          body: JSON.stringify({
            in_app_enabled:
              key === "in_app_enabled" ? value : prefs.in_app_enabled,
            email_enabled:
              key === "email_enabled" ? value : prefs.email_enabled,
          }),
        },
      );
      setPrefs(updated);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to save preferences",
      );
    } finally {
      setSavingPrefs(false);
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
              Notifications
            </h1>
            <Link
              href={`/${tenantQuery}`}
              className="text-xs font-medium text-slate-600 hover:text-slate-900"
            >
              ← Back to Catalog
            </Link>
          </div>

          {!token || !tenantSlug ? (
            <section className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-500 shadow-xs">
              Select a tenant store and sign in on the Catalog page to view
              notifications.
            </section>
          ) : loading ? (
            <section className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-500 shadow-xs">
              Loading notifications...
            </section>
          ) : (
            <>
              {error ? (
                <div
                  role="alert"
                  className="rounded-md border border-red-200 bg-red-50 p-3 text-xs font-medium text-red-700"
                >
                  {error}
                </div>
              ) : null}

              {prefs ? (
                <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-xs">
                  <h2 className="text-sm font-semibold text-slate-900">
                    Notification Preferences
                  </h2>
                  <div className="mt-3 flex flex-wrap gap-6 text-xs text-slate-700">
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={prefs.in_app_enabled}
                        disabled={savingPrefs}
                        onChange={(e) =>
                          void handleTogglePref(
                            "in_app_enabled",
                            e.target.checked,
                          )
                        }
                      />
                      In-app notifications
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={prefs.email_enabled}
                        disabled={savingPrefs}
                        onChange={(e) =>
                          void handleTogglePref(
                            "email_enabled",
                            e.target.checked,
                          )
                        }
                      />
                      Email notifications
                    </label>
                  </div>
                </section>
              ) : null}

              <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
                <h2 className="text-sm font-semibold text-slate-900">
                  In-App Feed ({notifications.length})
                </h2>
                {notifications.length === 0 ? (
                  <p className="mt-3 text-sm text-slate-500">
                    No notifications yet.
                  </p>
                ) : (
                  <div className="mt-3 divide-y divide-slate-100">
                    {notifications.map((n) => (
                      <div
                        key={n.id}
                        className="flex flex-wrap items-start justify-between gap-4 py-3 text-xs"
                      >
                        <div>
                          <p className="font-semibold text-slate-900">
                            {n.title}
                          </p>
                          <p className="mt-1 text-slate-600">{n.body}</p>
                          <p className="mt-1 text-slate-400">
                            {new Date(n.created_at).toLocaleString()}
                          </p>
                        </div>
                        {n.is_read ? (
                          <span className="text-slate-400">Read</span>
                        ) : (
                          <button
                            type="button"
                            onClick={() => void handleMarkRead(n.id)}
                            className="rounded border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-50"
                          >
                            Mark as read
                          </button>
                        )}
                      </div>
                    ))}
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
