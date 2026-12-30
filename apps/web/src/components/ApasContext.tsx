"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { apiFetch, ApiClientError } from "@/lib/api";
import { hasCapability, type ApasCapability } from "@/lib/rbac";
import type { Organization, User } from "@/types/apas";

interface ApasContextValue {
  user: User | null;
  organizations: Organization[];
  activeOrg: Organization | null;
  activeRole: string | null;
  can: (capability: ApasCapability) => boolean;
  loading: boolean;
  setActiveOrgId: (id: string) => void;
  refreshSession: () => Promise<void>;
  logout: () => Promise<void>;
}

const ApasContext = createContext<ApasContextValue | undefined>(undefined);

export function ApasProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [activeOrgId, setActiveOrgId] = useState<string>("");
  const [loading, setLoading] = useState(true);

  const refreshSession = useCallback(async () => {
    try {
      const res = await apiFetch<{ user: User; organizations: Organization[] }>("/auth/me");
      setUser(res.user);
      setOrganizations(res.organizations);
      setActiveOrgId((prev) => {
        if (prev && res.organizations.some((o) => o.id === prev)) return prev;
        return res.organizations[0]?.id ?? "";
      });
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 401) {
        setUser(null);
        setOrganizations([]);
        setActiveOrgId("");
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshSession();
  }, [refreshSession]);

  // Load Google Fonts client-side so Next.js build never depends on external font fetches
  useEffect(() => {
    const id = "apas-google-fonts";
    if (document.getElementById(id)) return;
    const link = document.createElement("link");
    link.id = id;
    link.rel = "stylesheet";
    link.href =
      "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&family=Lora:ital,wght@0,400;0,500;1,400;1,500&display=swap";
    document.head.appendChild(link);
  }, []);

  const logout = useCallback(async () => {
    await apiFetch("/auth/logout", { method: "POST" });
    setUser(null);
    setOrganizations([]);
    setActiveOrgId("");
  }, []);

  const activeOrg = organizations.find((o) => o.id === activeOrgId) ?? organizations[0] ?? null;
  const activeRole = activeOrg?.role ?? null;
  const can = useCallback(
    (capability: ApasCapability) => hasCapability(activeRole, capability),
    [activeRole]
  );

  return (
    <ApasContext.Provider
      value={{
        user,
        organizations,
        activeOrg,
        activeRole,
        can,
        loading,
        setActiveOrgId,
        refreshSession,
        logout,
      }}
    >
      {children}
    </ApasContext.Provider>
  );
}

export function useApas() {
  const ctx = useContext(ApasContext);
  if (!ctx) throw new Error("useApas must be used within ApasProvider");
  return ctx;
}
