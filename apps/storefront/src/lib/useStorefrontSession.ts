"use client";

import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "./api";
import {
  getStoredTenantSlug,
  getStoredToken,
  setStoredTenantSlug,
  setStoredToken,
} from "./storage";
import type { UserResponse } from "./types";

export function useStorefrontSession() {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<UserResponse | null>(null);
  const [tenantSlug, setTenantSlugState] = useState<string>("");
  const [ready, setReady] = useState(false);

  const updateTenantSlug = useCallback((slug: string) => {
    const cleaned = slug.trim().toLowerCase();
    setTenantSlugState(cleaned);
    setStoredTenantSlug(cleaned);
  }, []);

  const handleAuthChange = useCallback(
    (nextToken: string | null, nextUser: UserResponse | null) => {
      setToken(nextToken);
      setUser(nextUser);
    },
    [],
  );

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const paramSlug = params.get("tenant")?.trim().toLowerCase() ?? "";
    const initialSlug = paramSlug || getStoredTenantSlug();
    if (initialSlug) {
      setStoredTenantSlug(initialSlug);
    }

    const stored = getStoredToken();
    if (!stored) {
      Promise.resolve().then(() => {
        setTenantSlugState(initialSlug);
        setReady(true);
      });
      return;
    }

    apiFetch<UserResponse>("/api/v1/auth/me", { token: stored })
      .then((profile) => {
        setTenantSlugState(initialSlug);
        setToken(stored);
        setUser(profile);
        setReady(true);
      })
      .catch(() => {
        setStoredToken(null);
        setTenantSlugState(initialSlug);
        setReady(true);
      });
  }, []);

  return {
    token,
    user,
    tenantSlug,
    ready,
    updateTenantSlug,
    handleAuthChange,
  };
}
