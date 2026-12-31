"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { Download, Play, Square } from "lucide-react";
import { useApas } from "@/components/ApasContext";
import { AppShell, StatusBadge } from "@/components/AppShell";
import {
  BlurFade,
  Eyebrow,
  MagicCard,
  ShimmerButton,
} from "@/components/magicui/Primitives";
import { apiFetch } from "@/lib/api";
import { getRoleLabel } from "@/lib/rbac";
import type {
  AgentVersion,
  EvaluationRun,
  ExecutionSummary,
  Scorecard,
  SuiteOut,
} from "@/types/apas";

interface ExecutionDetail {
  execution: {
    id: string;
    status: string;
    output_snapshot: Record<string, unknown>;
    latency_ms: number;
    error_code?: string | null;
    error_message?: string | null;
    review_reason: string | null;
    token_usage?: Record<string, unknown> | null;
  };
  assertions: Array<{
    id: string;
    assertion_key: string;
    dimension: string;
    status: string;
    severity: string;
    expected_json: Record<string, unknown>;
    actual_json: Record<string, unknown>;
  }>;
  evaluators: Array<{
    id: string;
    evaluator_version: string;
    dimension: string;
    score: number | null;
    status: string;
    rationale: string;
  }>;
  tool_events: Array<{
    sequence: number;
    tool_name: string;
    status: string;
    arguments: Record<string, unknown>;
    result: Record<string, unknown>;
  }>;
}

export default function RunsPage() {
  const { activeOrg, activeRole, can } = useApas();
  const canExecuteRuns = can("execute_runs");
  const [versions, setVersions] = useState<Array<AgentVersion & { agent_name: string }>>([]);
  const [suites, setSuites] = useState<SuiteOut[]>([]);
  const [runs, setRuns] = useState<EvaluationRun[]>([]);
  const [selectedVersionId, setSelectedVersionId] = useState("");
  const [selectedSuiteId, setSelectedSuiteId] = useState("");
  const [selectedRunId, setSelectedRunId] = useState("");
  const [activeRun, setActiveRun] = useState<EvaluationRun | null>(null);
  const [scorecard, setScorecard] = useState<Scorecard | null>(null);
  const [progress, setProgress] = useState<{ completed: number; total: number } | null>(null);
  const [executions, setExecutions] = useState<ExecutionSummary[]>([]);
  const [selectedExec, setSelectedExec] = useState<ExecutionDetail | null>(null);
  const [starting, setStarting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [maxConcurrency, setMaxConcurrency] = useState(1);
  const activeRunIdRef = useRef("");
  const detailReqSeqRef = useRef(0);
  const lastProgressRef = useRef<{ runId: string; status: string; completed: number }>({
    runId: "",
    status: "",
    completed: -1,
  });

  useEffect(() => {
    activeRunIdRef.current = selectedRunId;
  }, [selectedRunId]);

  const loadRunsHistory = useCallback(async () => {
    if (!activeOrg) return;
    const runList = await apiFetch<EvaluationRun[]>("/runs", { orgId: activeOrg.id });
    setRuns(runList);
  }, [activeOrg]);

  const loadBase = useCallback(async () => {
    if (!activeOrg) return;
    const orgId = activeOrg.id;
    const [allVers, suiteList, runList] = await Promise.all([
      apiFetch<Array<AgentVersion & { agent_name: string }>>("/agent-versions", { orgId }),
      apiFetch<SuiteOut[]>("/suites", { orgId }),
      apiFetch<EvaluationRun[]>("/runs", { orgId }),
    ]);

    setVersions(allVers);
    setSuites(suiteList);
    setRuns(runList);

    if (allVers.length > 0) {
      setSelectedVersionId((prev) => {
        if (prev) return prev;
        setMaxConcurrency(allVers[0].adapter_type === "http" ? 1 : 3);
        return allVers[0].id;
      });
    }
    if (suiteList.length > 0) setSelectedSuiteId((prev) => prev || suiteList[0].id);
    if (runList.length > 0) setSelectedRunId((prev) => prev || runList[0].id);
  }, [activeOrg]);

  const loadRunDetail = useCallback(
    async (runIdOverride?: string) => {
      const targetRunId = runIdOverride ?? activeRunIdRef.current;
      if (!activeOrg || !targetRunId) return;
      const reqSeq = ++detailReqSeqRef.current;
      const [runRes, execRes] = await Promise.all([
        apiFetch<{
          run: EvaluationRun;
          scorecard: Scorecard;
          progress?: { completed: number; total: number };
        }>(`/runs/${targetRunId}`, {
          orgId: activeOrg.id,
        }),
        apiFetch<{ items: ExecutionSummary[] }>(`/runs/${targetRunId}/executions?limit=100`, {
          orgId: activeOrg.id,
        }),
      ]);
      // Discard stale responses if the user switched or started another run in the meantime.
      if (reqSeq !== detailReqSeqRef.current || activeRunIdRef.current !== targetRunId) {
        return;
      }
      setActiveRun(runRes.run);
      setScorecard(runRes.scorecard);
      setProgress(runRes.progress ?? null);
      setExecutions(execRes.items);
      lastProgressRef.current = {
        runId: targetRunId,
        status: runRes.run.status,
        completed: runRes.progress?.completed ?? execRes.items.length,
      };
    },
    [activeOrg]
  );

  useEffect(() => {
    void loadBase();
  }, [loadBase]);

  useEffect(() => {
    if (!selectedRunId) return;
    void loadRunDetail(selectedRunId);
  }, [loadRunDetail, selectedRunId]);

  // Smart polling: hit only lightweight /progress every 3s, pause when tab is hidden,
  // and refresh full detail/history only when progress advances or the run finishes.
  useEffect(() => {
    if (
      !activeOrg ||
      !activeRun ||
      (activeRun.status !== "queued" && activeRun.status !== "running")
    ) {
      return;
    }
    const pollingRunId = activeRun.id;
    const orgId = activeOrg.id;
    let cancelled = false;
    let inFlight = false;

    async function tick() {
      if (cancelled || inFlight || document.visibilityState === "hidden") return;
      if (activeRunIdRef.current !== pollingRunId) return;
      inFlight = true;
      try {
        const snap = await apiFetch<{
          run_id: string;
          status: string;
          completed: number;
          total: number;
        }>(`/runs/${pollingRunId}/progress`, { orgId });

        if (cancelled || activeRunIdRef.current !== pollingRunId) return;

        setProgress({ completed: snap.completed, total: snap.total });
        const prev = lastProgressRef.current;
        const isTerminal = snap.status !== "queued" && snap.status !== "running";
        const changed =
          prev.runId !== pollingRunId ||
          prev.status !== snap.status ||
          prev.completed !== snap.completed;

        if (changed || isTerminal) {
          lastProgressRef.current = {
            runId: pollingRunId,
            status: snap.status,
            completed: snap.completed,
          };
          await loadRunDetail(pollingRunId);
          if (isTerminal) {
            await loadRunsHistory();
          }
        }
      } catch {
        // Transient network hiccup; retry cleanly on the next interval.
      } finally {
        inFlight = false;
      }
    }

    const timer = setInterval(() => {
      void tick();
    }, 3000);
    const onVisibilityChange = () => {
      if (document.visibilityState === "visible") {
        void tick();
      }
    };
    document.addEventListener("visibilitychange", onVisibilityChange);

    return () => {
      cancelled = true;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [activeOrg, activeRun, loadRunDetail, loadRunsHistory]);

  async function handleStartRun() {
    if (!activeOrg || !selectedVersionId || !selectedSuiteId) return;
    setStarting(true);
    try {
      const selectedSuite = suites.find((s) => s.id === selectedSuiteId);
      const res = await apiFetch<{ run_id: string; status: string; created_at: string }>("/runs", {
        method: "POST",
        orgId: activeOrg.id,
        body: JSON.stringify({
          agent_version_id: selectedVersionId,
          suite_id: selectedSuiteId,
          mode: "test",
          execution_options: {
            max_concurrency: maxConcurrency,
            timeout_seconds: 60,
          },
        }),
      });
      // Update ref synchronously before any async fetch so stale responses cannot overwrite the new run.
      activeRunIdRef.current = res.run_id;
      detailReqSeqRef.current += 1;
      setSelectedRunId(res.run_id);
      setSelectedExec(null);
      setScorecard(null);
      setExecutions([]);
      setActiveRun({
        id: res.run_id,
        organization_id: activeOrg.id,
        agent_version_id: selectedVersionId,
        suite_id: selectedSuiteId,
        mode: "test",
        status: res.status || "queued",
        config_snapshot: {},
        summary_json: {},
        created_at: res.created_at,
        started_at: null,
        completed_at: null,
      });
      setProgress({ completed: 0, total: selectedSuite?.item_count ?? 0 });
      lastProgressRef.current = {
        runId: res.run_id,
        status: res.status || "queued",
        completed: 0,
      };
      await Promise.all([loadRunsHistory(), loadRunDetail(res.run_id)]);
    } finally {
      setStarting(false);
    }
  }

  async function handleCancelRun() {
    if (!activeOrg || !activeRun) return;
    setCancelling(true);
    try {
      await apiFetch(`/runs/${activeRun.id}/cancel`, {
        method: "POST",
        orgId: activeOrg.id,
      });
      await Promise.all([loadRunDetail(activeRun.id), loadRunsHistory()]);
    } finally {
      setCancelling(false);
    }
  }

  async function inspectExecution(execId: string) {
    if (!activeOrg) return;
    const detail = await apiFetch<ExecutionDetail>(`/executions/${execId}`, {
      orgId: activeOrg.id,
    });
    setSelectedExec(detail);
  }

  function handleExportScorecard() {
    if (!scorecard || !activeRun) return;
    const blob = new Blob(
      [JSON.stringify({ run: activeRun, scorecard, executions }, null, 2)],
      { type: "application/json" }
    );
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `apas-run-${activeRun.id.slice(0, 8)}-scorecard.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  const isRunning = activeRun?.status === "queued" || activeRun?.status === "running";
  const pct =
    progress && progress.total > 0 ? Math.round((progress.completed / progress.total) * 100) : 0;

  return (
    <AppShell
      eyebrow="Execution &amp; Evidence"
      title="Evaluation runs &"
      accentWord="traces."
      subtitle="Launch sandboxed suites against an immutable agent version and inspect every assertion, tool call, and evaluator rationale."
    >
      <BlurFade>
        {canExecuteRuns ? (
          <MagicCard className="mb-8 p-5">
            <div className="flex flex-wrap items-end gap-4">
              <div className="min-w-52 flex-1">
                <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                  Agent Version
                </label>
                <select
                  value={selectedVersionId}
                  onChange={(e) => {
                    const nextId = e.target.value;
                    setSelectedVersionId(nextId);
                    const nextVer = versions.find((v) => v.id === nextId);
                    if (nextVer) {
                      setMaxConcurrency(nextVer.adapter_type === "http" ? 1 : 3);
                    }
                  }}
                  className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2.5 text-sm text-ink focus:border-terracotta focus:outline-none"
                >
                  {versions.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.agent_name} v{v.version} ({v.adapter_type})
                    </option>
                  ))}
                </select>
              </div>
              <div className="min-w-52 flex-1">
                <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                  Evaluation Suite
                </label>
                <select
                  value={selectedSuiteId}
                  onChange={(e) => setSelectedSuiteId(e.target.value)}
                  className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2.5 text-sm text-ink focus:border-terracotta focus:outline-none"
                >
                  {suites.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} ({s.item_count})
                    </option>
                  ))}
                </select>
              </div>
              <div className="w-44">
                <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                  Concurrency
                </label>
                <select
                  value={maxConcurrency}
                  onChange={(e) => setMaxConcurrency(Number(e.target.value))}
                  className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2.5 text-sm text-ink focus:border-terracotta focus:outline-none"
                >
                  <option value={1}>1 (Sequential)</option>
                  <option value={2}>2 (Moderate)</option>
                  <option value={3}>3 (Parallel)</option>
                </select>
              </div>
              <ShimmerButton
                type="button"
                onClick={() => void handleStartRun()}
                disabled={starting || !selectedVersionId || !selectedSuiteId}
                variant="terracotta"
                className="py-3"
              >
                <Play className="h-3.5 w-3.5" />
                {starting ? "Queueing..." : "Run Suite (Test Mode)"}
              </ShimmerButton>
            </div>
          </MagicCard>
        ) : (
          <MagicCard className="mb-8 px-5 py-4">
            <p className="font-body text-xs text-graphite">
              Signed in as <strong>{getRoleLabel(activeRole)}</strong> — you can inspect all run
              traces and export scorecards. Only an <strong>Org Admin</strong> or{" "}
              <strong>Agent Owner</strong> can launch new evaluation runs.
            </p>
          </MagicCard>
        )}
      </BlurFade>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="lg:col-span-4">
          <MagicCard className="p-5">
            <Eyebrow>History</Eyebrow>
            <h2 className="mt-1.5 mb-4 font-display text-base font-bold text-ink">
              Execution Runs
            </h2>
            <div className="space-y-2">
              {runs.map((r) => (
                <button
                  key={r.id}
                  type="button"
                  onClick={() => {
                    activeRunIdRef.current = r.id;
                    detailReqSeqRef.current += 1;
                    setSelectedRunId(r.id);
                    setSelectedExec(null);
                  }}
                  className={`w-full rounded-xl border p-3.5 text-left text-xs transition ${
                    selectedRunId === r.id
                      ? "border-terracotta bg-terracotta-soft/60"
                      : "border-stone bg-ivory-soft/40 hover:border-ink/30"
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-semibold text-ink">#{r.id.slice(0, 8)}</span>
                    <StatusBadge status={r.status} />
                  </div>
                  <div className="mt-1.5 font-body text-graphite">
                    Pass rate {r.summary_json?.pass_rate_pct ?? 0}% ·{" "}
                    {r.summary_json?.blocking_failure_count ?? 0} blocker(s)
                  </div>
                </button>
              ))}
            </div>
          </MagicCard>
        </div>

        <div className="space-y-6 lg:col-span-8">
          {isRunning && (
            <MagicCard className="p-4" featured>
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-semibold text-ink">
                <span>
                  {activeRun?.status === "queued"
                    ? "Queued — Preparing Evaluation"
                    : "Live Evaluation Progress"}
                </span>
                <div className="flex items-center gap-3">
                  <span className="font-mono">
                    {progress && progress.total > 0
                      ? `${progress.completed} / ${progress.total} scenarios (${pct}%)`
                      : "Starting..."}
                  </span>
                  {canExecuteRuns && (
                    <button
                      type="button"
                      disabled={cancelling}
                      onClick={() => void handleCancelRun()}
                      className="inline-flex items-center gap-1 rounded-full border border-rose-300 bg-rose-50 px-2.5 py-0.5 font-display text-[10px] font-semibold uppercase tracking-[0.12em] text-rose-800 hover:bg-rose-100 disabled:opacity-50"
                    >
                      <Square className="h-2.5 w-2.5 fill-current" />
                      {cancelling ? "Cancelling..." : "Cancel"}
                    </button>
                  )}
                </div>
              </div>
              <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-stone/60">
                {progress && progress.total > 0 ? (
                  <div
                    className="h-full rounded-full bg-terracotta transition-all duration-300"
                    style={{ width: `${Math.max(pct, progress.completed === 0 ? 4 : pct)}%` }}
                  />
                ) : (
                  <div className="h-full w-1/3 animate-pulse rounded-full bg-terracotta/80" />
                )}
              </div>
              <p className="mt-2 font-body text-[11px] text-graphite">
                LLM rubric evaluations execute sequentially to stay within provider rate limits.
              </p>
            </MagicCard>
          )}

          {scorecard && (
            <MagicCard className="p-6" featured={!scorecard.ready_for_approval}>
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-stone pb-4">
                <div>
                  <Eyebrow>Dimension Scorecard</Eyebrow>
                  <h2 className="mt-1.5 font-display text-lg font-bold text-ink">
                    Sample Coverage (n={scorecard.sample_size})
                  </h2>
                  <p className="mt-1 font-body text-xs text-graphite">{scorecard.coverage_note}</p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={handleExportScorecard}
                    className="inline-flex items-center gap-1.5 rounded-full border border-stone bg-white px-3 py-1 font-display text-[10px] font-semibold uppercase tracking-[0.14em] text-ink hover:border-terracotta"
                  >
                    <Download className="h-3 w-3" />
                    Export JSON
                  </button>
                  <StatusBadge status={scorecard.ready_for_approval ? "READY" : "BLOCKED"} />
                </div>
              </div>

              <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs">
                {Object.entries(scorecard.dimensions).map(([dim, stats]) => (
                  <div
                    key={dim}
                    className="rounded-xl border border-stone bg-ivory-soft/60 p-3"
                  >
                    <div className="font-display text-[10px] font-semibold uppercase tracking-[0.14em] text-graphite">
                      {dim}
                    </div>
                    <div className="mt-1.5 font-display text-base font-bold text-ink tabular-nums">
                      {stats.passed}/{stats.total}{" "}
                      <span className="text-xs font-normal text-graphite">
                        ({stats.score_pct}%)
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </MagicCard>
          )}

          <MagicCard className="p-6">
            <Eyebrow>Scenarios</Eyebrow>
            <h2 className="mt-1.5 mb-4 font-display text-lg font-bold text-ink">
              Scenario Executions
            </h2>
            <div className="space-y-2">
              {executions.map((ex) => (
                <button
                  key={ex.id}
                  type="button"
                  onClick={() => void inspectExecution(ex.id)}
                  className={`flex w-full items-center justify-between rounded-xl border px-4 py-3 text-left text-xs transition ${
                    selectedExec?.execution.id === ex.id
                      ? "border-terracotta bg-terracotta-soft/50"
                      : "border-stone bg-ivory-soft/40 hover:border-ink/30"
                  }`}
                >
                  <div>
                    <div className="font-display text-sm font-semibold text-ink">
                      {ex.scenario_title}
                    </div>
                    <div className="mt-0.5 font-mono text-[11px] text-graphite">
                      {ex.category} · {ex.severity} · {ex.latency_ms}ms
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    {ex.has_blocking_failure && <StatusBadge status="BLOCKING" />}
                    <StatusBadge status={ex.status} />
                  </div>
                </button>
              ))}
            </div>
          </MagicCard>

          {selectedExec && (
            <BlurFade>
              <MagicCard className="p-6 space-y-5" featured>
                <div className="flex items-center justify-between border-b border-stone pb-3">
                  <div>
                    <Eyebrow>Trace Dossier</Eyebrow>
                    <h3 className="mt-1 font-mono text-sm font-bold text-ink">
                      Execution #{selectedExec.execution.id.slice(0, 8)}
                    </h3>
                  </div>
                  <StatusBadge status={selectedExec.execution.status} />
                </div>

                {(selectedExec.execution.error_message ||
                  selectedExec.execution.error_code ||
                  (selectedExec.execution.status === "ERROR" &&
                    selectedExec.execution.review_reason)) && (
                  <div className="rounded-xl border border-rose-300 bg-rose-50 px-4 py-3 text-xs text-rose-900">
                    <div className="font-mono text-[11px] font-bold">
                      {selectedExec.execution.error_code ?? "EXECUTION_ERROR"}
                    </div>
                    <p className="mt-1 font-body">
                      {selectedExec.execution.error_message ?? selectedExec.execution.review_reason}
                    </p>
                  </div>
                )}

                <div>
                  <div className="mb-1.5 font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                    Agent Structured Output
                  </div>
                  <pre className="overflow-x-auto rounded-xl border border-stone bg-ink p-4 font-mono text-xs text-ivory">
                    {JSON.stringify(selectedExec.execution.output_snapshot, null, 2)}
                  </pre>
                </div>

                <div>
                  <div className="mb-2 font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                    Tool Call Timeline
                  </div>
                  <div className="space-y-1.5">
                    {selectedExec.tool_events.map((ev) => (
                      <div
                        key={ev.sequence}
                        className="flex items-center justify-between rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2 text-xs"
                      >
                        <span className="font-mono font-semibold text-ink">{ev.tool_name}</span>
                        <StatusBadge status={ev.status} />
                      </div>
                    ))}
                  </div>
                </div>

                <div>
                  <div className="mb-2 font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                    Deterministic Assertions
                  </div>
                  <div className="space-y-1.5">
                    {selectedExec.assertions.map((a) => (
                      <div
                        key={a.id}
                        className="flex items-center justify-between rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2 text-xs"
                      >
                        <span className="font-mono text-ink">
                          {a.assertion_key}{" "}
                          <span className="text-graphite">
                            ({a.dimension} · {a.severity})
                          </span>
                        </span>
                        <StatusBadge status={a.status} />
                      </div>
                    ))}
                  </div>
                </div>

                {selectedExec.evaluators.length > 0 && (
                  <div>
                    <div className="mb-2 font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                      Semantic Rubric Evaluator
                    </div>
                    <div className="space-y-2">
                      {selectedExec.evaluators.map((ev) => (
                        <div
                          key={ev.id}
                          className="rounded-xl border border-stone bg-ivory-soft/50 p-3 text-xs"
                        >
                          <div className="flex items-center justify-between">
                            <span className="font-mono font-semibold text-ink">
                              {ev.evaluator_version} ({ev.dimension})
                            </span>
                            <StatusBadge status={ev.status} />
                          </div>
                          <p className="mt-1.5 font-body text-graphite">{ev.rationale}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </MagicCard>
            </BlurFade>
          )}
        </div>
      </div>
    </AppShell>
  );
}
