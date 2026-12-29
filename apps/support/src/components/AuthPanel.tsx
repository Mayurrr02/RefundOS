"use client";

import { useState, type FormEvent } from "react";
import { apiFetch, ApiError } from "@/lib/api";
import type { TokenResponse, UserResponse } from "@/lib/types";

interface AuthPanelProps {
  token: string | null;
  user: UserResponse | null;
  onAuthChange: (nextToken: string | null) => Promise<void>;
}

export function AuthPanel({ token, user, onAuthChange }: AuthPanelProps) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const loginRes = await apiFetch<TokenResponse>("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setPassword("");
      await onAuthChange(loginRes.access_token);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Authentication failed");
    } finally {
      setLoading(false);
    }
  };

  const handleLogout = async () => {
    setLoading(true);
    try {
      if (token) {
        await apiFetch<void>("/api/v1/auth/logout", {
          method: "POST",
          token,
        });
      }
    } catch {
      // Ignore expired token on logout
    } finally {
      await onAuthChange(null);
      setLoading(false);
    }
  };

  if (user && token) {
    return (
      <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
              Reviewer Session
            </p>
            <p className="mt-1 text-sm font-medium text-slate-900">
              {user.full_name}{" "}
              <span className="font-normal text-slate-500">({user.email})</span>
            </p>
          </div>
          <button
            type="button"
            disabled={loading}
            onClick={() => void handleLogout()}
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            {loading ? "Signing out..." : "Sign out"}
          </button>
        </div>
      </section>
    );
  }

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-xs">
      <h2 className="text-sm font-semibold text-slate-900">
        Support Reviewer Sign In
      </h2>
      <p className="mt-0.5 text-xs text-slate-500">
        Sign in with a <code className="font-mono">refund_reviewer</code>,{" "}
        <code className="font-mono">admin</code>, or{" "}
        <code className="font-mono">owner</code> account to inspect tenant
        orders and payment statuses.
      </p>

      <form
        onSubmit={(e) => void handleSubmit(e)}
        className="mt-4 grid gap-3 sm:grid-cols-3"
      >
        <input
          type="email"
          required
          placeholder="Email address"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          className="rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-500 focus:outline-none"
        />
        <input
          type="password"
          required
          placeholder="Password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          className="rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-500 focus:outline-none"
        />
        <div className="flex items-center">
          <button
            type="submit"
            disabled={loading}
            className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {loading ? "Signing in..." : "Sign in"}
          </button>
        </div>
      </form>
      {error ? (
        <p className="mt-3 text-xs font-medium text-red-600">{error}</p>
      ) : null}
    </section>
  );
}
