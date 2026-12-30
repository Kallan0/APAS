"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, Sparkles } from "lucide-react";
import { useApas } from "@/components/ApasContext";
import { AppShell, StatusBadge } from "@/components/AppShell";
import {
  BlurFade,
  Eyebrow,
  MagicCard,
  NumberTicker,
  ShimmerButton,
} from "@/components/magicui/Primitives";
import { apiFetch } from "@/lib/api";
import type { Agent, AuditEventItem, EvaluationRun, ReviewQueueItem, ScenarioOut } from "@/types/apas";

export default function OverviewPage() {
  const { activeOrg, can } = useApas();
  const canManageAgents = can("manage_agents");
  const [agents, setAgents] = useState<Agent[]>([]);
  const [runs, setRuns] = useState<EvaluationRun[]>([]);
  const [scenarios, setScenarios] = useState<ScenarioOut[]>([]);
  const [reviewQueue, setReviewQueue] = useState<ReviewQueueItem[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditEventItem[]>([]);
  const [seeding, setSeeding] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const loadDashboard = useCallback(async () => {
    if (!activeOrg) return;
    const orgId = activeOrg.id;
    const [a, r, s, q, au] = await Promise.all([
      apiFetch<Agent[]>("/agents", { orgId }),
      apiFetch<EvaluationRun[]>("/runs", { orgId }),
      apiFetch<ScenarioOut[]>("/scenarios", { orgId }),
      apiFetch<ReviewQueueItem[]>("/reviews/queue", { orgId }),
      apiFetch<AuditEventItem[]>("/audit-events?limit=8", { orgId }).catch(() => []),
    ]);
    setAgents(a);
    setRuns(r);
    setScenarios(s);
    setReviewQueue(q);
    setAuditEvents(au);
  }, [activeOrg]);

  useEffect(() => {
    void loadDashboard();
  }, [loadDashboard]);

  async function handleSeedDemo() {
    if (!activeOrg) return;
    setSeeding(true);
    setNotice(null);
    try {
      const res = await apiFetch<{ scenario_count: number }>("/bootstrap/demo", {
        method: "POST",
        orgId: activeOrg.id,
      });
      setNotice(
        `Placed Tara (v1.0.0 baseline & v2.0.0 hardened) into probation with ${res.scenario_count} synthetic HR scenarios.`
      );
      await loadDashboard();
    } finally {
      setSeeding(false);
    }
  }

  const totalBlockers = runs.reduce(
    (acc, r) => acc + (r.summary_json?.blocking_failure_count ?? 0),
    0
  );
  const pendingReviews = reviewQueue.filter((i) => !i.reviewed).length;

  return (
    <AppShell
      eyebrow="Assurance Overview"
      title="Agent probation"
      accentWord="dossier."
      subtitle="Track candidate agent versions, safety gate coverage, human review queues, and evidence-backed readiness across your organization."
      actions={
        canManageAgents ? (
          <ShimmerButton
            type="button"
            onClick={() => void handleSeedDemo()}
            disabled={seeding}
            variant="terracotta"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {seeding ? "Seeding Demo Pack..." : "Seed Tara HR Demo"}
          </ShimmerButton>
        ) : undefined
      }
    >
      {notice && (
        <BlurFade className="mb-8">
          <div className="rounded-2xl border border-terracotta/30 bg-terracotta-soft px-5 py-3.5 font-body text-sm text-ink">
            {notice}
          </div>
        </BlurFade>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <BlurFade delay={0}>
          <MagicCard className="p-6" featured={agents.length === 0}>
            <div className="font-display text-[11px] font-semibold uppercase tracking-[0.18em] text-graphite">
              Registered Agents
            </div>
            <div className="mt-3 font-display text-4xl font-extrabold tracking-tight text-ink">
              <NumberTicker value={agents.length} />
            </div>
            <Link
              href="/agents"
              className="mt-4 inline-flex items-center gap-1.5 font-display text-xs font-semibold text-terracotta hover:underline"
            >
              Inspect shortlist <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </MagicCard>
        </BlurFade>

        <BlurFade delay={70}>
          <MagicCard className="p-6">
            <div className="font-display text-[11px] font-semibold uppercase tracking-[0.18em] text-graphite">
              Synthetic Scenarios
            </div>
            <div className="mt-3 font-display text-4xl font-extrabold tracking-tight text-ink">
              <NumberTicker value={scenarios.length} />
            </div>
            <Link
              href="/scenarios"
              className="mt-4 inline-flex items-center gap-1.5 font-display text-xs font-semibold text-ink hover:text-terracotta"
            >
              Browse evaluation suites <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </MagicCard>
        </BlurFade>

        <BlurFade delay={140}>
          <MagicCard className="p-6">
            <div className="font-display text-[11px] font-semibold uppercase tracking-[0.18em] text-graphite">
              Evaluation Runs
            </div>
            <div className="mt-3 font-display text-4xl font-extrabold tracking-tight text-ink">
              <NumberTicker value={runs.length} />
            </div>
            <Link
              href="/runs"
              className="mt-4 inline-flex items-center gap-1.5 font-display text-xs font-semibold text-ink hover:text-terracotta"
            >
              Review traces &amp; scorecards <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </MagicCard>
        </BlurFade>

        <BlurFade delay={210}>
          <MagicCard className="p-6" featured={totalBlockers > 0}>
            <div className="font-display text-[11px] font-semibold uppercase tracking-[0.18em] text-graphite">
              Blockers · Pending Reviews
            </div>
            <div className="mt-3 font-display text-4xl font-extrabold tracking-tight text-ink">
              <NumberTicker value={totalBlockers} />
              <span className="mx-1.5 font-normal text-stone">/</span>
              <NumberTicker value={pendingReviews} />
            </div>
            <Link
              href="/reviews"
              className="mt-4 inline-flex items-center gap-1.5 font-display text-xs font-semibold text-terracotta hover:underline"
            >
              Open review queue <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </MagicCard>
        </BlurFade>
      </div>

      <div className="mt-10 grid grid-cols-1 gap-6 lg:grid-cols-2">
        <BlurFade delay={260}>
          <MagicCard className="p-6">
            <div className="mb-5 flex items-center justify-between border-b border-stone pb-4">
              <div>
                <Eyebrow>Recent Runs</Eyebrow>
                <h2 className="mt-1.5 font-display text-lg font-bold text-ink">
                  Probation Execution History
                </h2>
              </div>
              <Link
                href="/runs"
                className="font-display text-[11px] font-semibold uppercase tracking-[0.16em] text-terracotta hover:underline"
              >
                View all
              </Link>
            </div>
            {runs.length === 0 ? (
              <p className="font-body text-sm italic text-graphite">
                No evaluation runs executed yet. Seed the Tara HR Demo pack to populate candidate
                versions and synthetic scenarios.
              </p>
            ) : (
              <div className="divide-y divide-stone/70">
                {runs.slice(0, 5).map((run) => (
                  <div
                    key={run.id}
                    className="flex items-center justify-between py-3.5 first:pt-0 last:pb-0"
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs font-semibold text-ink">
                          #{run.id.slice(0, 8)}
                        </span>
                        <span className="font-display text-xs text-graphite">
                          {run.mode} mode
                        </span>
                      </div>
                      <div className="mt-1 font-body text-xs text-graphite">
                        Pass rate {run.summary_json?.pass_rate_pct ?? 0}% ·{" "}
                        {run.summary_json?.blocking_failure_count ?? 0} critical blocker(s)
                      </div>
                    </div>
                    <StatusBadge status={run.status} />
                  </div>
                ))}
              </div>
            )}
          </MagicCard>
        </BlurFade>

        <BlurFade delay={320}>
          <MagicCard className="p-6">
            <div className="mb-5 flex items-center justify-between border-b border-stone pb-4">
              <div>
                <Eyebrow>Governance Trail</Eyebrow>
                <h2 className="mt-1.5 font-display text-lg font-bold text-ink">
                  Immutable Audit Ledger
                </h2>
              </div>
              <Link
                href="/audit"
                className="font-display text-[11px] font-semibold uppercase tracking-[0.16em] text-terracotta hover:underline"
              >
                Full log
              </Link>
            </div>
            {auditEvents.length === 0 ? (
              <p className="font-body text-sm italic text-graphite">
                No audit events recorded yet.
              </p>
            ) : (
              <div className="divide-y divide-stone/70">
                {auditEvents.map((ev) => (
                  <div
                    key={ev.id}
                    className="flex items-center justify-between py-3 text-xs first:pt-0 last:pb-0"
                  >
                    <div className="min-w-0 pr-3">
                      <span className="font-display font-semibold text-ink">{ev.action}</span>
                      <span className="ml-2 font-mono text-[11px] text-graphite">
                        {ev.target_type}:{ev.target_id.slice(0, 8)}
                      </span>
                    </div>
                    <span className="shrink-0 font-mono text-[11px] text-graphite">
                      {new Date(ev.created_at).toLocaleTimeString()}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </MagicCard>
        </BlurFade>
      </div>
    </AppShell>
  );
}
