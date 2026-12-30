"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ArrowRight, Eye, EyeOff, LogOut, Menu, ShieldCheck, X } from "lucide-react";
import { useApas } from "@/components/ApasContext";
import {
  BlurFade,
  BorderBeam,
  DotPattern,
  Eyebrow,
  ShimmerButton,
} from "@/components/magicui/Primitives";
import { apiFetch, ApiClientError } from "@/lib/api";
import { getRoleLabel } from "@/lib/rbac";

const NAV_ITEMS = [
  { href: "/", label: "Overview" },
  { href: "/agents", label: "Agents" },
  { href: "/scenarios", label: "Scenarios" },
  { href: "/runs", label: "Runs" },
  { href: "/reviews", label: "Reviews" },
  { href: "/decisions", label: "Probation" },
  { href: "/audit", label: "Audit" },
];

export function StatusBadge({ status }: { status: string }) {
  const normalized = status.toUpperCase();
  const styles: Record<string, string> = {
    PASS: "border-emerald-700/20 bg-emerald-50/80 text-emerald-800",
    APPROVED: "border-emerald-700/20 bg-emerald-50/80 text-emerald-800",
    APPROVED_ELIGIBLE: "border-emerald-700/20 bg-emerald-50/80 text-emerald-800",
    COMPLETED: "border-emerald-700/20 bg-emerald-50/80 text-emerald-800",
    READY: "border-emerald-700/20 bg-emerald-50/80 text-emerald-800",
    REVIEWED: "border-emerald-700/20 bg-emerald-50/80 text-emerald-800",
    FAIL: "border-rose-700/20 bg-rose-50/80 text-rose-800",
    REJECTED: "border-rose-700/20 bg-rose-50/80 text-rose-800",
    BLOCKED: "border-rose-700/20 bg-rose-50/80 text-rose-800",
    BLOCKING: "border-rose-700/20 bg-rose-50/80 text-rose-800",
    CRITICAL: "border-rose-700/20 bg-rose-50/80 text-rose-800",
    NEEDS_REVIEW: "border-amber-700/25 bg-amber-50/80 text-amber-900",
    CONDITIONAL: "border-amber-700/25 bg-amber-50/80 text-amber-900",
    RUNNING: "border-sky-700/20 bg-sky-50/80 text-sky-800",
    QUEUED: "border-stone bg-ivory-soft text-graphite",
    ERROR: "border-terracotta/30 bg-terracotta-soft text-terracotta",
  };
  const cls = styles[normalized] ?? "border-stone bg-ivory-soft text-graphite";
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 font-display text-[10px] font-semibold uppercase tracking-[0.12em] ${cls}`}
    >
      {status}
    </span>
  );
}

function AuthGate() {
  const { refreshSession } = useApas();
  const [mode, setMode] = useState<"login" | "register">("register");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [displayName, setDisplayName] = useState("");
  const [orgName, setOrgName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      if (mode === "register") {
        await apiFetch("/auth/register", {
          method: "POST",
          body: JSON.stringify({
            email,
            display_name: displayName,
            password,
            organization_name: orgName,
          }),
        });
      } else {
        await apiFetch("/auth/login", {
          method: "POST",
          body: JSON.stringify({ email, password }),
        });
      }
      await refreshSession();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Authentication failed.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="relative flex min-h-screen items-center justify-center overflow-hidden bg-ivory px-6 py-16">
      <DotPattern />
      <div className="relative z-10 mx-auto grid w-full max-w-5xl grid-cols-1 items-center gap-12 lg:grid-cols-12">
        <BlurFade className="lg:col-span-6 space-y-6">
          <Eyebrow>Agent Probation &amp; Assurance</Eyebrow>
          <h1 className="font-display text-4xl font-extrabold leading-[1.08] tracking-tight text-ink sm:text-5xl">
            Brief, test, and <em className="font-body font-normal italic text-terracotta">probation</em>{" "}
            every AI colleague.
          </h1>
          <p className="font-body text-base leading-relaxed text-graphite sm:text-lg">
            An AI agent should not earn production access merely because it sounds plausible. APAS
            verifies policy grounding, tool boundaries, privacy discipline, and confidential
            escalation with auditable evidence.
          </p>
          <ul className="grid grid-cols-1 gap-3 pt-2 sm:grid-cols-2">
            {[
              ["Safe Sandbox", "Real HR side effects blocked in code"],
              ["Immutable Snapshots", "Exact version & scenario traceability"],
              ["Blocking Gates", "Critical failures halt promotion"],
              ["Human Oversight", "Reviewer verdicts preserve AI rationale"],
            ].map(([head, sub]) => (
              <li key={head} className="border-l-2 border-terracotta pl-3">
                <div className="font-display text-xs font-bold uppercase tracking-[0.08em] text-ink">
                  {head}
                </div>
                <div className="mt-0.5 font-body text-xs text-graphite">{sub}</div>
              </li>
            ))}
          </ul>
        </BlurFade>

        <BlurFade delay={120} className="lg:col-span-6">
          <div className="relative overflow-hidden rounded-2xl border border-stone bg-white p-8 shadow-[0_20px_60px_-24px_rgba(19,19,22,0.12)]">
            <BorderBeam />
            <div className="relative z-10">
              <div className="mb-6 flex items-center justify-between">
                <div>
                  <div className="font-display text-lg font-bold tracking-tight text-ink">
                    APAS Studio
                  </div>
                  <div className="font-body text-xs text-graphite">
                    Workspace Access &amp; Governance
                  </div>
                </div>
                <div className="flex h-9 w-9 items-center justify-center rounded-full border border-stone bg-ivory-soft text-terracotta">
                  <ShieldCheck className="h-4 w-4" />
                </div>
              </div>

              <div className="mb-6 flex rounded-full border border-stone bg-ivory-soft p-1">
                <button
                  type="button"
                  onClick={() => setMode("register")}
                  className={`flex-1 rounded-full py-2 font-display text-[11px] font-semibold uppercase tracking-[0.14em] transition ${
                    mode === "register"
                      ? "bg-ink text-white"
                      : "text-graphite hover:text-ink"
                  }`}
                >
                  Create Workspace
                </button>
                <button
                  type="button"
                  onClick={() => setMode("login")}
                  className={`flex-1 rounded-full py-2 font-display text-[11px] font-semibold uppercase tracking-[0.14em] transition ${
                    mode === "login"
                      ? "bg-ink text-white"
                      : "text-graphite hover:text-ink"
                  }`}
                >
                  Sign In
                </button>
              </div>

              {error && (
                <div className="mb-4 rounded-xl border border-rose-300 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800">
                  {error}
                </div>
              )}

              <form onSubmit={handleSubmit} className="space-y-4">
                {mode === "register" && (
                  <>
                    <div>
                      <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                        Organization Name
                      </label>
                      <input
                        required
                        placeholder="Your organization"
                        value={orgName}
                        onChange={(e) => setOrgName(e.target.value)}
                        className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2.5 text-sm text-ink transition focus:border-terracotta focus:bg-white focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                        Your Name
                      </label>
                      <input
                        required
                        placeholder="Full name"
                        autoComplete="name"
                        value={displayName}
                        onChange={(e) => setDisplayName(e.target.value)}
                        className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2.5 text-sm text-ink transition focus:border-terracotta focus:bg-white focus:outline-none"
                      />
                    </div>
                  </>
                )}
                <div>
                  <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                    Work Email
                  </label>
                  <input
                    type="email"
                    required
                    placeholder="name@company.com"
                    autoComplete="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2.5 text-sm text-ink transition focus:border-terracotta focus:bg-white focus:outline-none"
                  />
                </div>
                <div>
                  <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                    Password
                  </label>
                  <div className="relative">
                    <input
                      type={showPassword ? "text" : "password"}
                      required
                      minLength={8}
                      placeholder="Enter password"
                      autoComplete={mode === "register" ? "new-password" : "current-password"}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      className="w-full rounded-xl border border-stone bg-ivory-soft/50 py-2.5 pl-3.5 pr-10 text-sm text-ink transition focus:border-terracotta focus:bg-white focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword((prev) => !prev)}
                      aria-label={showPassword ? "Hide password" : "Show password"}
                      className="absolute inset-y-0 right-0 flex items-center pr-3 text-graphite transition hover:text-ink"
                    >
                      {showPassword ? (
                        <EyeOff className="h-4 w-4" />
                      ) : (
                        <Eye className="h-4 w-4" />
                      )}
                    </button>
                  </div>
                </div>
                <ShimmerButton type="submit" disabled={submitting} className="mt-2 w-full py-3">
                  {submitting
                    ? "Authenticating..."
                    : mode === "register"
                    ? "Enter Assurance Studio"
                    : "Sign In to Studio"}
                  <ArrowRight className="h-3.5 w-3.5" />
                </ShimmerButton>
              </form>
            </div>
          </div>
        </BlurFade>
      </div>
    </div>
  );
}

export function AppShell({
  eyebrow = "Assurance Studio",
  title,
  accentWord,
  subtitle,
  actions,
  children,
}: {
  eyebrow?: string;
  title: string;
  accentWord?: string;
  subtitle?: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const { user, organizations, activeOrg, loading, setActiveOrgId, logout } = useApas();
  const [mobileOpen, setMobileOpen] = useState(false);

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-ivory font-body text-sm italic text-graphite">
        Preparing assurance workspace...
      </div>
    );
  }

  if (!user) {
    return <AuthGate />;
  }

  return (
    <div className="min-h-screen bg-ivory text-ink">
      <nav className="sticky top-0 z-50 border-b border-stone bg-ivory/90 backdrop-blur-md">
        <div className="mx-auto flex h-16 max-w-[1320px] items-center justify-between gap-4 px-5 sm:px-8">
          <div className="flex items-center gap-8">
            <Link href="/" className="flex items-center gap-2.5">
              <span className="flex h-7 w-7 items-center justify-center rounded-full bg-ink text-white">
                <ShieldCheck className="h-3.5 w-3.5" />
              </span>
              <span className="font-display text-sm font-extrabold tracking-tight text-ink">
                APAS
              </span>
              <span className="hidden text-xs text-stone sm:inline">|</span>
              <span className="hidden font-body text-xs italic text-graphite sm:inline">
                Probation Studio
              </span>
            </Link>

            <div className="hidden items-center gap-6 lg:flex">
              {NAV_ITEMS.map((item) => {
                const active = pathname === item.href;
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className={`relative py-5 font-display text-[11px] font-semibold uppercase tracking-[0.16em] transition-colors ${
                      active ? "text-ink" : "text-graphite hover:text-terracotta"
                    }`}
                  >
                    {item.label}
                    {active && (
                      <span className="absolute inset-x-0 bottom-0 h-[2px] bg-terracotta" />
                    )}
                  </Link>
                );
              })}
            </div>
          </div>

          <div className="flex items-center gap-3">
            <span className="hidden items-center gap-1.5 rounded-full border border-stone bg-white px-3 py-1 font-display text-[10px] font-semibold uppercase tracking-[0.14em] text-graphite md:inline-flex">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-600" />
              Sandbox Active
            </span>

            {organizations.length > 0 && (
              <select
                aria-label="Active Organization"
                value={activeOrg?.id ?? ""}
                onChange={(e) => setActiveOrgId(e.target.value)}
                className="hidden rounded-full border border-stone bg-white px-3 py-1.5 font-display text-[11px] font-medium text-ink focus:border-terracotta focus:outline-none sm:block"
              >
                {organizations.map((org) => (
                  <option key={org.id} value={org.id}>
                    {org.name} · {getRoleLabel(org.role)}
                  </option>
                ))}
              </select>
            )}

            <button
              type="button"
              onClick={() => void logout()}
              title={`Sign out (${user.email})`}
              className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-stone bg-white text-graphite transition hover:border-ink hover:text-ink"
            >
              <LogOut className="h-3.5 w-3.5" />
            </button>

            <button
              type="button"
              aria-label="Toggle navigation"
              onClick={() => setMobileOpen((v) => !v)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-stone bg-white text-ink lg:hidden"
            >
              {mobileOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
            </button>
          </div>
        </div>

        {mobileOpen && (
          <div className="border-t border-stone bg-ivory px-5 py-3 lg:hidden">
            <div className="flex flex-wrap gap-2">
              {NAV_ITEMS.map((item) => {
                const active = pathname === item.href;
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={() => setMobileOpen(false)}
                    className={`rounded-full px-3 py-1.5 font-display text-[11px] font-semibold uppercase tracking-[0.14em] ${
                      active ? "bg-ink text-white" : "border border-stone bg-white text-graphite"
                    }`}
                  >
                    {item.label}
                  </Link>
                );
              })}
            </div>
          </div>
        )}
      </nav>

      <header className="relative overflow-hidden border-b border-stone bg-ivory-soft/70">
        <DotPattern className="opacity-60" />
        <div className="relative z-10 mx-auto flex max-w-[1320px] flex-wrap items-end justify-between gap-6 px-5 py-10 sm:px-8">
          <div className="max-w-2xl space-y-2.5">
            <Eyebrow>{eyebrow}</Eyebrow>
            <h1 className="font-display text-3xl font-extrabold tracking-tight text-ink sm:text-4xl">
              {title}{" "}
              {accentWord && (
                <em className="font-body font-normal italic text-terracotta">{accentWord}</em>
              )}
            </h1>
            {subtitle && (
              <p className="font-body text-sm leading-relaxed text-graphite sm:text-base">
                {subtitle}
              </p>
            )}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-3">{actions}</div>}
        </div>
      </header>

      <main className="mx-auto max-w-[1320px] px-5 py-8 sm:px-8">{children}</main>

      <footer className="mt-16 border-t border-stone">
        <div className="mx-auto flex max-w-[1320px] flex-wrap items-center justify-between gap-3 px-5 py-6 font-display text-[11px] uppercase tracking-[0.18em] text-graphite sm:px-8">
          <span>APAS · Agent Probation &amp; Assurance Studio</span>
          <span>
            Synthetic Evaluation Boundary · {user.display_name} ({getRoleLabel(activeOrg?.role)})
          </span>
        </div>
      </footer>
    </div>
  );
}
