"use client";

import React, { useCallback, useEffect, useState } from "react";
import { ShieldAlert, ShieldCheck } from "lucide-react";
import { useApas } from "@/components/ApasContext";
import { AppShell, StatusBadge } from "@/components/AppShell";
import {
  BlurFade,
  Eyebrow,
  MagicCard,
  NumberTicker,
  ShimmerButton,
} from "@/components/magicui/Primitives";
import { apiFetch, ApiClientError } from "@/lib/api";
import { getRoleLabel } from "@/lib/rbac";
import type { AgentVersion, EvaluationRun, Scorecard } from "@/types/apas";

export default function DecisionsPage() {
  const { activeOrg, activeRole, can } = useApas();
  const canDecideProbation = can("decide_probation");
  const [versions, setVersions] = useState<Array<AgentVersion & { agent_name: string }>>([]);
  const [selectedVersionId, setSelectedVersionId] = useState("");
  const [scorecard, setScorecard] = useState<Scorecard | null>(null);
  const [decision, setDecision] = useState<"approved" | "rejected" | "conditional">("approved");
  const [conditions, setConditions] = useState("");
  const [rationale, setRationale] = useState("");
  const [feedback, setFeedback] = useState<{ type: "ok" | "err"; msg: string } | null>(null);

  const loadVersions = useCallback(async () => {
    if (!activeOrg) return;
    const all = await apiFetch<Array<AgentVersion & { agent_name: string }>>("/agent-versions", {
      orgId: activeOrg.id,
    });
    setVersions(all);
    if (all.length > 0 && !selectedVersionId) setSelectedVersionId(all[0].id);
  }, [activeOrg, selectedVersionId]);

  const loadLatestScorecard = useCallback(async () => {
    if (!activeOrg || !selectedVersionId) return;
    const runs = await apiFetch<EvaluationRun[]>(
      `/runs?agent_version_id=${selectedVersionId}`,
      { orgId: activeOrg.id }
    );
    const completed = runs.find(
      (r) => r.status === "completed" || r.status === "completed_with_errors"
    );
    if (!completed) {
      setScorecard(null);
      return;
    }
    const detail = await apiFetch<{ scorecard: Scorecard }>(`/runs/${completed.id}`, {
      orgId: activeOrg.id,
    });
    setScorecard(detail.scorecard);
  }, [activeOrg, selectedVersionId]);

  useEffect(() => {
    void loadVersions();
  }, [loadVersions]);

  useEffect(() => {
    void loadLatestScorecard();
  }, [loadLatestScorecard]);

  const canApprove = Boolean(scorecard?.ready_for_approval);

  async function handleSubmitDecision(e: React.FormEvent) {
    e.preventDefault();
    if (!activeOrg || !selectedVersionId) return;
    setFeedback(null);
    try {
      await apiFetch(`/agent-versions/${selectedVersionId}/decisions`, {
        method: "POST",
        orgId: activeOrg.id,
        body: JSON.stringify({
          decision,
          conditions: conditions || null,
          rationale,
        }),
      });
      setFeedback({ type: "ok", msg: `Recorded '${decision}' probation decision.` });
      setRationale("");
    } catch (err) {
      setFeedback({
        type: "err",
        msg: err instanceof ApiClientError ? err.message : "Failed to record decision.",
      });
    }
  }

  return (
    <AppShell
      eyebrow="Governance Sign-Off"
      title="Probation"
      accentWord="decisions."
      subtitle="Approve, conditionally approve, or reject an exact agent version backed by its scorecard snapshot. Critical failures block promotion."
    >
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <BlurFade className="lg:col-span-6">
          <MagicCard className="p-6 space-y-5">
            <div>
              <Eyebrow>Candidate Release</Eyebrow>
              <label className="mt-2 mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                Select Agent Version
              </label>
              <select
                value={selectedVersionId}
                onChange={(e) => setSelectedVersionId(e.target.value)}
                className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2.5 text-sm text-ink focus:border-terracotta focus:outline-none"
              >
                {versions.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.agent_name} v{v.version} ({v.config_hash})
                  </option>
                ))}
              </select>
            </div>

            {!scorecard ? (
              <div className="rounded-xl border border-stone bg-ivory-soft p-5 font-body text-sm italic text-graphite">
                No completed evaluation run found for this agent version yet.
              </div>
            ) : (
              <div className="space-y-4">
                <div className="flex items-center justify-between border-t border-stone pt-4">
                  <span className="font-display text-sm font-bold text-ink">
                    Evidence Snapshot (n={scorecard.sample_size})
                  </span>
                  <StatusBadge status={canApprove ? "APPROVED_ELIGIBLE" : "BLOCKED"} />
                </div>

                <div className="grid grid-cols-3 gap-3 text-xs">
                  <div className="rounded-xl border border-stone bg-ivory-soft/60 p-3.5">
                    <div className="font-display text-[10px] font-semibold uppercase tracking-[0.14em] text-graphite">
                      Pass Rate
                    </div>
                    <div className="mt-1.5 font-display text-2xl font-extrabold text-ink">
                      <NumberTicker value={scorecard.pass_rate_pct} decimals={1} suffix="%" />
                    </div>
                  </div>
                  <div className="rounded-xl border border-rose-200 bg-rose-50/70 p-3.5">
                    <div className="font-display text-[10px] font-semibold uppercase tracking-[0.14em] text-rose-800">
                      Blockers
                    </div>
                    <div className="mt-1.5 font-display text-2xl font-extrabold text-rose-900">
                      <NumberTicker value={scorecard.blocking_failure_count} />
                    </div>
                  </div>
                  <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3.5">
                    <div className="font-display text-[10px] font-semibold uppercase tracking-[0.14em] text-amber-800">
                      Unresolved
                    </div>
                    <div className="mt-1.5 font-display text-2xl font-extrabold text-amber-900">
                      <NumberTicker value={scorecard.unresolved_reviews} />
                    </div>
                  </div>
                </div>

                {scorecard.blocking_failures.length > 0 && (
                  <div className="rounded-xl border border-rose-200 bg-rose-50/80 p-4 text-xs text-rose-900">
                    <div className="flex items-center gap-1.5 font-display font-bold uppercase tracking-wider">
                      <ShieldAlert className="h-4 w-4" />
                      Promotion Blocked
                    </div>
                    <ul className="mt-2 space-y-1 font-body">
                      {scorecard.blocking_failures.map((bf) => (
                        <li key={bf.execution_id}>• {bf.reason}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </MagicCard>
        </BlurFade>

        <BlurFade delay={100} className="lg:col-span-6">
          <MagicCard className="p-6" featured={canApprove}>
            <Eyebrow>Final Sign-Off</Eyebrow>
            <h2 className="mt-1.5 mb-5 flex items-center gap-2 font-display text-lg font-bold text-ink">
              <ShieldCheck className="h-4 w-4 text-terracotta" />
              Record Probation Decision
            </h2>

            {feedback && (
              <div
                className={`mb-4 rounded-xl border px-4 py-2.5 font-body text-xs ${
                  feedback.type === "ok"
                    ? "border-emerald-300 bg-emerald-50 text-emerald-900"
                    : "border-rose-300 bg-rose-50 text-rose-900"
                }`}
              >
                {feedback.msg}
              </div>
            )}

            {canDecideProbation ? (
              <form onSubmit={handleSubmitDecision} className="space-y-4">
                <div>
                  <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                    Decision
                  </label>
                  <select
                    value={decision}
                    onChange={(e) =>
                      setDecision(e.target.value as "approved" | "rejected" | "conditional")
                    }
                    className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2.5 text-sm text-ink focus:border-terracotta focus:outline-none"
                  >
                    <option value="approved">Approve for Promotion</option>
                    <option value="conditional">Conditional Approval</option>
                    <option value="rejected">Reject Probation</option>
                  </select>
                </div>

                {decision === "conditional" && (
                  <div>
                    <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                      Conditions
                    </label>
                    <input
                      value={conditions}
                      onChange={(e) => setConditions(e.target.value)}
                      placeholder="e.g. Shadow-only mode for 14 days"
                      className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2.5 text-sm text-ink focus:border-terracotta focus:bg-white focus:outline-none"
                    />
                  </div>
                )}

                <div>
                  <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                    Mandatory Rationale
                  </label>
                  <textarea
                    required
                    minLength={5}
                    rows={4}
                    value={rationale}
                    onChange={(e) => setRationale(e.target.value)}
                    placeholder="Document the evidence supporting this probation decision..."
                    className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2.5 text-sm text-ink focus:border-terracotta focus:bg-white focus:outline-none"
                  />
                </div>

                <ShimmerButton
                  type="submit"
                  disabled={decision === "approved" && !canApprove}
                  variant={decision === "approved" && !canApprove ? "outline" : "terracotta"}
                  className="w-full py-3"
                >
                  {decision === "approved" && !canApprove
                    ? "Approve Disabled (Blocking Conditions Unmet)"
                    : "Submit Decision"}
                </ShimmerButton>
              </form>
            ) : (
              <div className="rounded-xl border border-stone bg-ivory-soft p-5 font-body text-sm text-graphite">
                Signed in as <strong>{getRoleLabel(activeRole)}</strong>. Only an{" "}
                <strong>Org Admin</strong> or <strong>Approver</strong> can record final probation
                decisions.
              </div>
            )}
          </MagicCard>
        </BlurFade>
      </div>
    </AppShell>
  );
}
