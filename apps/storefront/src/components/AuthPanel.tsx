"use client";

import { useState, type FormEvent } from "react";
import { apiFetch, ApiError } from "@/lib/api";
import { setStoredToken } from "@/lib/storage";
import type { TokenResponse, UserResponse } from "@/lib/types";

interface AuthPanelProps {
  token: string | null;
  user: UserResponse | null;
  onAuthChange: (token: string | null, user: UserResponse | null) => void;
}

export function AuthPanel({ token, user, onAuthChange }: AuthPanelProps) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      let nextToken: string;
      if (mode === "register") {
        await apiFetch<UserResponse>("/api/v1/auth/register", {
          method: "POST",
          body: JSON.stringify({ email, password, full_name: fullName }),
        });
        const loginRes = await apiFetch<TokenResponse>("/api/v1/auth/login", {
          method: "POST",
          body: JSON.stringify({ email, password }),
        });
        nextToken = loginRes.access_token;
      } else {
        const loginRes = await apiFetch<TokenResponse>("/api/v1/auth/login", {
          method: "POST",
          body: JSON.stringify({ email, password }),
        });
        nextToken = loginRes.access_token;
      }
      setStoredToken(nextToken);
      const profile = await apiFetch<UserResponse>("/api/v1/auth/me", {
        token: nextToken,
      });
      setPassword("");
      onAuthChange(nextToken, profile);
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
      // Clear local session even if token already expired
    } finally {
      setStoredToken(null);
      onAuthChange(null, null);
      setLoading(false);
    }
  };

  if (user && token) {
    return (
      <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
              Customer Session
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
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">
            {mode === "login" ? "Customer Sign In" : "Create Customer Account"}
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Sign in to add items to cart, checkout, and view your orders.
          </p>
        </div>
        <div className="flex rounded-md border border-slate-200 bg-slate-50 p-0.5 text-xs">
          <button
            type="button"
            onClick={() => {
              setMode("login");
              setError(null);
            }}
            className={`rounded px-2.5 py-1 font-medium ${
              mode === "login"
                ? "bg-white text-slate-900 shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Sign in
          </button>
          <button
            type="button"
            onClick={() => {
              setMode("register");
              setError(null);
            }}
            className={`rounded px-2.5 py-1 font-medium ${
              mode === "register"
                ? "bg-white text-slate-900 shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Register
          </button>
        </div>
      </div>

      <form onSubmit={(e) => void handleSubmit(e)} className="mt-4 grid gap-3 sm:grid-cols-3">
        {mode === "register" ? (
          <input
            type="text"
            required
            placeholder="Full name"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            className="rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-500 focus:outline-none"
          />
        ) : null}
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
          minLength={mode === "register" ? 8 : 1}
          placeholder={mode === "register" ? "Password (min 8 chars)" : "Password"}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          className="rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-500 focus:outline-none"
        />
        <div className="flex items-center gap-3">
          <button
            type="submit"
            disabled={loading}
            className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {loading
              ? "Submitting..."
              : mode === "login"
                ? "Sign in"
                : "Create account"}
          </button>
        </div>
      </form>
      {error ? (
        <p className="mt-3 text-xs font-medium text-red-600">{error}</p>
      ) : null}
    </section>
  );
}
