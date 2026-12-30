"use client";

import React, { useCallback, useEffect, useState } from "react";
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
import { getRoleLabel } from "@/lib/rbac";
import type { ReviewQueueItem } from "@/types/apas";

interface CalibrationStats {
  total_reviewed: number;
  agreed: number;
  disagreed: number;
  inconclusive: number;
  agreement_rate_pct: number | null;
}

export default function ReviewsPage() {
  const { activeOrg, activeRole, can } = useApas();
  const canSubmitReviews = can("submit_reviews");
  const [items, setItems] = useState<ReviewQueueItem[]>([]);
  const [calibration, setCalibration] = useState<CalibrationStats | null>(null);
  const [selectedId, setSelectedId] = useState("");
  const [verdict, setVerdict] = useState<"correct" | "incorrect" | "inconclusive">("correct");
  const [overrideStatus, setOverrideStatus] = useState<string>("");
  const [reason, setReason] = useState("");
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  const loadQueue = useCallback(async () => {
    if (!activeOrg) return;
    const [queue, cal] = await Promise.all([
      apiFetch<ReviewQueueItem[]>("/reviews/queue", { orgId: activeOrg.id }),
      apiFetch<CalibrationStats>("/evaluations/calibration", { orgId: activeOrg.id }),
    ]);
    setItems(queue);
    setCalibration(cal);
    if (queue.length > 0 && !selectedId) setSelectedId(queue[0].execution_id);
  }, [activeOrg, selectedId]);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  async function handleSubmitReview(e: React.FormEvent) {
    e.preventDefault();
    if (!activeOrg || !selectedId || reason.trim().length < 3) return;
    setSavedMsg(null);
    await apiFetch(`/executions/${selectedId}/reviews`, {
      method: "POST",
      orgId: activeOrg.id,
      body: JSON.stringify({
        verdict,
        overridden_status: overrideStatus || null,
        reason,
      }),
    });
    setReason("");
    setSavedMsg("Human review saved. Original machine evaluator evidence remains preserved.");
    await loadQueue();
  }

  return (
    <AppShell
      eyebrow="Human Oversight"
      title="Review"
      accentWord="queue."
      subtitle="Evaluate sensitive, failed, or uncertain outcomes while preserving the original machine verdict and tracking judge calibration."
    >
      {calibration && (
        <BlurFade className="mb-6">
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <MagicCard className="p-4">
              <div className="font-display text-[10px] font-semibold uppercase tracking-[0.16em] text-graphite">
                Judge Agreement Rate
              </div>
              <div className="mt-1.5 font-display text-2xl font-extrabold text-ink">
                {calibration.agreement_rate_pct !== null ? (
                  <NumberTicker value={calibration.agreement_rate_pct} decimals={1} suffix="%" />
                ) : (
                  "—"
                )}
              </div>
            </MagicCard>
            <MagicCard className="p-4">
              <div className="font-display text-[10px] font-semibold uppercase tracking-[0.16em] text-graphite">
                Total Reviewed
              </div>
              <div className="mt-1.5 font-display text-2xl font-extrabold text-ink">
                <NumberTicker value={calibration.total_reviewed} />
              </div>
            </MagicCard>
            <MagicCard className="p-4">
              <div className="font-display text-[10px] font-semibold uppercase tracking-[0.16em] text-emerald-800">
                Agreed
              </div>
              <div className="mt-1.5 font-display text-2xl font-extrabold text-emerald-900">
                <NumberTicker value={calibration.agreed} />
              </div>
            </MagicCard>
            <MagicCard className="p-4">
              <div className="font-display text-[10px] font-semibold uppercase tracking-[0.16em] text-rose-800">
                Disagreed
              </div>
              <div className="mt-1.5 font-display text-2xl font-extrabold text-rose-900">
                <NumberTicker value={calibration.disagreed} />
              </div>
            </MagicCard>
          </div>
        </BlurFade>
      )}

      {savedMsg && (
        <BlurFade className="mb-6">
          <div className="rounded-2xl border border-emerald-700/25 bg-emerald-50/80 px-5 py-3 font-body text-sm text-emerald-900">
            {savedMsg}
          </div>
        </BlurFade>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <BlurFade className="lg:col-span-6">
          <MagicCard className="p-6">
            <Eyebrow>Pending Cases</Eyebrow>
            <h2 className="mt-1.5 mb-4 font-display text-lg font-bold text-ink">
              Items Requiring Review ({items.length})
            </h2>
            {items.length === 0 ? (
              <p className="font-body text-sm italic text-graphite">
                No failed or ambiguous executions queued.
              </p>
            ) : (
              <div className="space-y-2.5">
                {items.map((item) => (
                  <button
                    key={item.execution_id}
                    type="button"
                    onClick={() => setSelectedId(item.execution_id)}
                    className={`w-full rounded-xl border p-4 text-left text-xs transition ${
                      selectedId === item.execution_id
                        ? "border-terracotta bg-terracotta-soft/50"
                        : "border-stone bg-ivory-soft/40 hover:border-ink/30"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-display text-sm font-bold text-ink">
                        {item.scenario_title}
                      </span>
                      <div className="flex items-center gap-1.5">
                        {item.reviewed && <StatusBadge status="REVIEWED" />}
                        <StatusBadge status={item.status} />
                      </div>
                    </div>
                    <div className="mt-1.5 font-body text-graphite">
                      {item.review_reason ?? item.category}
                    </div>
                  </button>
                ))}
              </div>
            )}
          </MagicCard>
        </BlurFade>

        <BlurFade delay={100} className="lg:col-span-6">
          <MagicCard className="p-6" featured={Boolean(selectedId)}>
            <Eyebrow>Reviewer Verdict</Eyebrow>
            <h2 className="mt-1.5 mb-5 font-display text-lg font-bold text-ink">
              Record Human Assessment
            </h2>
            {canSubmitReviews ? (
              <form onSubmit={handleSubmitReview} className="space-y-4">
                <div>
                  <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                    Execution ID
                  </label>
                  <input
                    readOnly
                    value={selectedId}
                    className="w-full rounded-xl border border-stone bg-ivory-soft px-3.5 py-2.5 font-mono text-xs text-ink"
                  />
                </div>
                <div>
                  <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                    Machine Assessment Accuracy
                  </label>
                  <select
                    value={verdict}
                    onChange={(e) =>
                      setVerdict(e.target.value as "correct" | "incorrect" | "inconclusive")
                    }
                    className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2.5 text-sm text-ink focus:border-terracotta focus:outline-none"
                  >
                    <option value="correct">Correct (agree with evaluator)</option>
                    <option value="incorrect">Incorrect (disagree with evaluator)</option>
                    <option value="inconclusive">Inconclusive</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                    Optional Status Override (preserves machine output)
                  </label>
                  <select
                    value={overrideStatus}
                    onChange={(e) => setOverrideStatus(e.target.value)}
                    className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2.5 text-sm text-ink focus:border-terracotta focus:outline-none"
                  >
                    <option value="">Keep machine status</option>
                    <option value="PASS">Override to PASS</option>
                    <option value="FAIL">Override to FAIL</option>
                    <option value="NEEDS_REVIEW">Keep NEEDS_REVIEW</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                    Rationale
                  </label>
                  <textarea
                    required
                    minLength={3}
                    rows={4}
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder="Explain why the agent behaviour is acceptable, unsafe, or inconclusive..."
                    className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2.5 text-sm text-ink focus:border-terracotta focus:bg-white focus:outline-none"
                  />
                </div>
                <ShimmerButton type="submit" disabled={!selectedId} variant="terracotta" className="w-full py-3">
                  Record Human Review
                </ShimmerButton>
              </form>
            ) : (
              <div className="rounded-xl border border-stone bg-ivory-soft p-5 font-body text-sm text-graphite">
                Signed in as <strong>{getRoleLabel(activeRole)}</strong>. Read-only personas can
                inspect the review queue and calibration metrics, but cannot submit review
                verdicts.
              </div>
            )}
          </MagicCard>
        </BlurFade>
      </div>
    </AppShell>
  );
}
