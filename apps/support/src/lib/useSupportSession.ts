"use client";

import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "./api";
import { getStoredToken, setStoredToken } from "./storage";
import type {
  MembershipSummary,
  ReviewerCheckResponse,
  TenantResponse,
  TokenResponse,
  UserResponse,
} from "./types";

export function useSupportSession() {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<UserResponse | null>(null);
  const [memberships, setMemberships] = useState<MembershipSummary[]>([]);
  const [currentTenant, setCurrentTenant] = useState<TenantResponse | null>(
    null,
  );
  const [reviewerCheck, setReviewerCheck] =
    useState<ReviewerCheckResponse | null>(null);
  const [ready, setReady] = useState(false);

  const loadSessionContext = useCallback(async (activeToken: string) => {
    const [profile, list] = await Promise.all([
      apiFetch<UserResponse>("/api/v1/auth/me", { token: activeToken }),
      apiFetch<MembershipSummary[]>("/api/v1/tenants/memberships", {
        token: activeToken,
      }),
    ]);
    let tenant: TenantResponse | null = null;
    let check: ReviewerCheckResponse | null = null;
    if (profile.active_tenant_id) {
      [tenant, check] = await Promise.all([
        apiFetch<TenantResponse>("/api/v1/tenants/current", {
          token: activeToken,
        }).catch(() => null),
        apiFetch<ReviewerCheckResponse>(
          "/api/v1/tenants/current/reviewer-check",
          { token: activeToken },
        ).catch(() => null),
      ]);
    }
    setToken(activeToken);
    setUser(profile);
    setMemberships(list);
    setCurrentTenant(tenant);
    setReviewerCheck(check);
  }, []);

  const handleAuthChange = useCallback(
    async (nextToken: string | null) => {
      if (!nextToken) {
        setStoredToken(null);
        setToken(null);
        setUser(null);
        setMemberships([]);
        setCurrentTenant(null);
        setReviewerCheck(null);
        return;
      }
      setStoredToken(nextToken);
      await loadSessionContext(nextToken);
    },
    [loadSessionContext],
  );

  const switchTenant = useCallback(
    async (tenantId: string) => {
      if (!token) return;
      const res = await apiFetch<TokenResponse>("/api/v1/tenants/switch", {
        method: "POST",
        token,
        body: JSON.stringify({ tenant_id: tenantId }),
      });
      await handleAuthChange(res.access_token);
    },
    [token, handleAuthChange],
  );

  useEffect(() => {
    const stored = getStoredToken();
    if (!stored) {
      Promise.resolve().then(() => setReady(true));
      return;
    }
    Promise.resolve()
      .then(() => loadSessionContext(stored))
      .then(() => setReady(true))
      .catch(() => {
        setStoredToken(null);
        setReady(true);
      });
  }, [loadSessionContext]);

  return {
    token,
    user,
    memberships,
    currentTenant,
    reviewerCheck,
    ready,
    handleAuthChange,
    switchTenant,
  };
}
