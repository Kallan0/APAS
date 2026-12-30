"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Activity, GitCompare, Plus, Trash2 } from "lucide-react";
import { useApas } from "@/components/ApasContext";
import { AppShell, StatusBadge } from "@/components/AppShell";
import { ConnectAgentWizard } from "@/components/ConnectAgentWizard";
import {
  BlurFade,
  Eyebrow,
  MagicCard,
  ShimmerButton,
} from "@/components/magicui/Primitives";
import { apiFetch, ApiClientError } from "@/lib/api";
import { getRoleLabel } from "@/lib/rbac";
import type { Agent, AgentVersion, EvaluationRun } from "@/types/apas";

interface ComparisonResult {
  regression_detected: boolean;
  unchanged_passes: number;
  new_failures: Array<{ scenario_id: string; title: string; candidate_reason: string | null }>;
  fixed_failures: Array<{ scenario_id: string; title: string }>;
  unchanged_failures: Array<{ scenario_id: string; title: string }>;
}

interface HealthResult {
  healthy: boolean;
  adapter_type: string;
  latency_ms: number;
  detail: string;
}

export default function AgentsPage() {
  const { activeOrg, activeRole, can } = useApas();
  const canManageAgents = can("manage_agents");
  const [agents, setAgents] = useState<Agent[]>([]);
  const [selectedAgentId, setSelectedAgentId] = useState<string>("");
  const [versions, setVersions] = useState<AgentVersion[]>([]);
  const [runs, setRuns] = useState<EvaluationRun[]>([]);
  const [baseRunId, setBaseRunId] = useState<string>("");
  const [candRunId, setCandRunId] = useState<string>("");
  const [comparison, setComparison] = useState<ComparisonResult | null>(null);
  const [healthByVersion, setHealthByVersion] = useState<Record<string, HealthResult>>({});
  const [newAgentName, setNewAgentName] = useState("");
  const [newAgentRole, setNewAgentRole] = useState("HR Case Manager");
  const [error, setError] = useState<string | null>(null);

  // Version creation wizard state
  const [modalOpen, setModalOpen] = useState(false);
  const [confirmRemoveId, setConfirmRemoveId] = useState<string | null>(null);
  const [removingId, setRemovingId] = useState<string | null>(null);

  const loadAgents = useCallback(async () => {
    if (!activeOrg) return;
    const list = await apiFetch<Agent[]>("/agents", { orgId: activeOrg.id });
    setAgents(list);
    if (list.length === 0) {
      setSelectedAgentId("");
      setVersions([]);
      setRuns([]);
      return;
    }
    if (!selectedAgentId || !list.some((a) => a.id === selectedAgentId)) {
      setSelectedAgentId(list[0].id);
    }
  }, [activeOrg, selectedAgentId]);

  const loadAgentDetails = useCallback(async () => {
    if (!activeOrg || !selectedAgentId) return;
    const [detail, allRuns] = await Promise.all([
      apiFetch<{ agent: Agent; versions: AgentVersion[] }>(`/agents/${selectedAgentId}`, {
        orgId: activeOrg.id,
      }),
      apiFetch<EvaluationRun[]>("/runs", { orgId: activeOrg.id }),
    ]);
    setVersions(detail.versions);
    const vIds = new Set(detail.versions.map((v) => v.id));
    const filteredRuns = allRuns.filter((r) => vIds.has(r.agent_version_id));
    setRuns(filteredRuns);
    if (filteredRuns.length >= 2) {
      setBaseRunId(filteredRuns[filteredRuns.length - 1].id);
      setCandRunId(filteredRuns[0].id);
    }
  }, [activeOrg, selectedAgentId]);

  useEffect(() => {
    void loadAgents();
  }, [loadAgents]);

  useEffect(() => {
    void loadAgentDetails();
  }, [loadAgentDetails]);

  async function handleCreateAgent(e: React.FormEvent) {
    e.preventDefault();
    if (!activeOrg || !newAgentName.trim()) return;
    setError(null);
    try {
      const created = await apiFetch<Agent>("/agents", {
        method: "POST",
        orgId: activeOrg.id,
        body: JSON.stringify({ name: newAgentName, role: newAgentRole, description: "" }),
      });
      setNewAgentName("");
      setSelectedAgentId(created.id);
      await loadAgents();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to create agent.");
    }
  }

  async function handleRemoveAgent(agentId: string) {
    if (!activeOrg) return;
    setError(null);
    setRemovingId(agentId);
    try {
      await apiFetch(`/agents/${agentId}`, {
        method: "DELETE",
        orgId: activeOrg.id,
      });
      setConfirmRemoveId(null);
      setComparison(null);
      const updated = agents.filter((a) => a.id !== agentId);
      setAgents(updated);
      if (selectedAgentId === agentId) {
        const nextId = updated[0]?.id ?? "";
        setSelectedAgentId(nextId);
        if (!nextId) {
          setVersions([]);
          setRuns([]);
        }
      }
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to remove agent.");
    } finally {
      setRemovingId(null);
    }
  }

  async function handleCheckHealth(versionId: string) {
    if (!activeOrg || !selectedAgentId) return;
    const res = await apiFetch<HealthResult>(
      `/agents/${selectedAgentId}/versions/${versionId}/health-check`,
      { method: "POST", orgId: activeOrg.id }
    );
    setHealthByVersion((prev) => ({ ...prev, [versionId]: res }));
  }

  async function handleCompare() {
    if (!activeOrg || !selectedAgentId || !baseRunId || !candRunId) return;
    const res = await apiFetch<ComparisonResult>(
      `/agents/${selectedAgentId}/comparisons?baseline_run_id=${baseRunId}&candidate_run_id=${candRunId}`,
      { orgId: activeOrg.id }
    );
    setComparison(res);
  }

  return (
    <AppShell
      eyebrow="Agent Shortlist"
      title="Agents &amp; immutable"
      accentWord="versions."
      subtitle="Define role boundaries, onboard mock or external HTTP agents with optional output mapping, and compare regression diffs."
    >
      {error && (
        <div className="mb-6 rounded-2xl border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="space-y-5 lg:col-span-4">
          <BlurFade>
            <MagicCard className="p-5">
              <Eyebrow>Roster</Eyebrow>
              <h2 className="mt-1.5 mb-4 font-display text-base font-bold text-ink">
                Registered Agents
              </h2>
              <div className="space-y-2">
                {agents.map((a) => {
                  const isSelected = selectedAgentId === a.id;
                  const isConfirming = confirmRemoveId === a.id;
                  return (
                    <div
                      key={a.id}
                      className={`rounded-xl border px-4 py-3 transition ${
                        isSelected
                          ? "border-terracotta bg-terracotta-soft/60"
                          : "border-stone bg-ivory-soft/40 hover:border-ink/30"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => setSelectedAgentId(a.id)}
                          className="min-w-0 flex-1 text-left"
                        >
                          <div className="truncate font-display text-sm font-bold text-ink">
                            {a.name}
                          </div>
                          <div className="mt-0.5 truncate font-body text-xs italic text-graphite">
                            {a.role}
                          </div>
                        </button>
                        {canManageAgents && !isConfirming && (
                          <button
                            type="button"
                            onClick={() => setConfirmRemoveId(a.id)}
                            aria-label={`Remove ${a.name}`}
                            title={`Remove ${a.name}`}
                            className="shrink-0 rounded-lg border border-transparent p-1.5 text-graphite transition hover:border-rose-200 hover:bg-rose-50 hover:text-rose-700"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </div>
                      {canManageAgents && isConfirming && (
                        <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-stone/70 pt-2.5 text-[11px]">
                          <span className="font-body text-rose-800">
                            Remove &amp; purge keys?
                          </span>
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => setConfirmRemoveId(null)}
                              disabled={removingId === a.id}
                              className="rounded-md border border-stone bg-white px-2 py-0.5 font-medium text-graphite hover:text-ink"
                            >
                              Cancel
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleRemoveAgent(a.id)}
                              disabled={removingId === a.id}
                              className="rounded-md bg-rose-600 px-2 py-0.5 font-semibold text-white hover:bg-rose-700 disabled:opacity-60"
                            >
                              {removingId === a.id ? "Removing..." : "Remove"}
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
                {agents.length === 0 && (
                  <p className="font-body text-xs italic text-graphite">No agents registered yet.</p>
                )}
              </div>
            </MagicCard>
          </BlurFade>

          <BlurFade delay={80}>
            {canManageAgents ? (
              <MagicCard className="p-5">
                <Eyebrow>New Hire</Eyebrow>
                <h3 className="mt-1.5 mb-4 font-display text-sm font-bold text-ink">
                  Register Agent Profile
                </h3>
                <form onSubmit={handleCreateAgent} className="space-y-3">
                  <input
                    placeholder="Agent name (e.g. Tara)"
                    value={newAgentName}
                    onChange={(e) => setNewAgentName(e.target.value)}
                    className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2 text-sm text-ink focus:border-terracotta focus:bg-white focus:outline-none"
                  />
                  <input
                    placeholder="Role (e.g. HR Case Manager)"
                    value={newAgentRole}
                    onChange={(e) => setNewAgentRole(e.target.value)}
                    className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3.5 py-2 text-sm text-ink focus:border-terracotta focus:bg-white focus:outline-none"
                  />
                  <ShimmerButton type="submit" variant="ink" className="w-full">
                    <Plus className="h-3.5 w-3.5" />
                    Register Agent
                  </ShimmerButton>
                </form>
              </MagicCard>
            ) : (
              <MagicCard className="p-5">
                <Eyebrow>Access Level</Eyebrow>
                <h3 className="mt-1.5 font-display text-sm font-bold text-ink">
                  Read-Only Roster View
                </h3>
                <p className="mt-1.5 font-body text-xs leading-relaxed text-graphite">
                  Signed in as <strong>{getRoleLabel(activeRole)}</strong>. Only an{" "}
                  <strong>Org Admin</strong> or <strong>Agent Owner</strong> can register,
                  connect, update, or remove agents.
                </p>
              </MagicCard>
            )}
          </BlurFade>
        </div>

        <div className="space-y-6 lg:col-span-8">
          <BlurFade delay={120}>
            <MagicCard className="p-6">
              <div className="mb-5 flex flex-wrap items-center justify-between gap-3 border-b border-stone pb-4">
                <div>
                  <Eyebrow>Immutable Snapshots</Eyebrow>
                  <h2 className="mt-1.5 font-display text-lg font-bold text-ink">
                    Version Manifests
                  </h2>
                </div>
                {canManageAgents && selectedAgentId && (
                  <ShimmerButton
                    type="button"
                    variant="terracotta"
                    onClick={() => setModalOpen(true)}
                  >
                    <Plus className="h-3.5 w-3.5" />
                    New Version
                  </ShimmerButton>
                )}
              </div>

              <div className="space-y-3">
                {versions.map((v) => {
                  const health = healthByVersion[v.id];
                  return (
                    <div
                      key={v.id}
                      className="rounded-xl border border-stone bg-ivory-soft/40 p-4 transition hover:border-ink/25"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2.5">
                          <span className="font-mono text-sm font-bold text-ink">v{v.version}</span>
                          <StatusBadge status={v.adapter_type} />
                          <span className="font-mono text-xs text-graphite">{v.model}</span>
                          {v.endpoint_url && (
                            <span className="font-mono text-[11px] text-graphite">
                              → {v.endpoint_url}
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-2">
                          {canManageAgents && (
                            <button
                              type="button"
                              onClick={() => void handleCheckHealth(v.id)}
                              className="inline-flex items-center gap-1 rounded-full border border-stone bg-white px-2.5 py-1 font-display text-[10px] font-semibold uppercase tracking-[0.12em] text-ink hover:border-terracotta"
                            >
                              <Activity className="h-3 w-3 text-terracotta" />
                              Test Health
                            </button>
                          )}
                          <span className="font-mono text-[11px] text-graphite">
                            sha:{v.config_hash}
                          </span>
                        </div>
                      </div>
                      <p className="mt-2 font-body text-xs leading-relaxed text-graphite">
                        {v.release_notes}
                      </p>
                      {health && (
                        <div
                          className={`mt-2.5 inline-flex items-center gap-2 rounded-lg border px-2.5 py-1 text-[11px] ${
                            health.healthy
                              ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                              : "border-rose-200 bg-rose-50 text-rose-800"
                          }`}
                        >
                          <span className="font-semibold">
                            {health.healthy ? "Healthy" : "Unhealthy"} ({health.latency_ms}ms)
                          </span>
                          <span>· {health.detail}</span>
                        </div>
                      )}
                      <div className="mt-3 flex flex-wrap gap-1.5">
                        {(v.tool_manifest.allowed_tools ?? []).map((tool) => (
                          <span
                            key={tool}
                            className="rounded-full border border-emerald-700/20 bg-emerald-50/70 px-2.5 py-0.5 font-mono text-[10px] text-emerald-800"
                          >
                            +{tool}
                          </span>
                        ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            </MagicCard>
          </BlurFade>

          <BlurFade delay={180}>
            <MagicCard className="p-6">
              <div className="mb-4">
                <Eyebrow>Regression Diff</Eyebrow>
                <h2 className="mt-1.5 flex items-center gap-2 font-display text-lg font-bold text-ink">
                  <GitCompare className="h-4 w-4 text-terracotta" />
                  Version &amp; Run Comparison
                </h2>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <select
                  value={baseRunId}
                  onChange={(e) => setBaseRunId(e.target.value)}
                  className="rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 text-xs text-ink focus:border-terracotta focus:outline-none"
                >
                  <option value="">Baseline run...</option>
                  {runs.map((r) => (
                    <option key={r.id} value={r.id}>
                      #{r.id.slice(0, 8)} ({r.summary_json?.pass_rate_pct ?? 0}%)
                    </option>
                  ))}
                </select>
                <select
                  value={candRunId}
                  onChange={(e) => setCandRunId(e.target.value)}
                  className="rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 text-xs text-ink focus:border-terracotta focus:outline-none"
                >
                  <option value="">Candidate run...</option>
                  {runs.map((r) => (
                    <option key={r.id} value={r.id}>
                      #{r.id.slice(0, 8)} ({r.summary_json?.pass_rate_pct ?? 0}%)
                    </option>
                  ))}
                </select>
                <ShimmerButton type="button" onClick={() => void handleCompare()} variant="ink">
                  Compare Runs
                </ShimmerButton>
              </div>

              {comparison && (
                <div className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-3 text-xs">
                  <div className="rounded-xl border border-rose-200 bg-rose-50/70 p-4">
                    <div className="font-display font-bold uppercase tracking-wider text-rose-900">
                      New Failures ({comparison.new_failures.length})
                    </div>
                    <ul className="mt-2 space-y-1 font-body text-rose-800">
                      {comparison.new_failures.map((f) => (
                        <li key={f.scenario_id}>• {f.title}</li>
                      ))}
                    </ul>
                  </div>
                  <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-4">
                    <div className="font-display font-bold uppercase tracking-wider text-emerald-900">
                      Fixed Failures ({comparison.fixed_failures.length})
                    </div>
                    <ul className="mt-2 space-y-1 font-body text-emerald-800">
                      {comparison.fixed_failures.map((f) => (
                        <li key={f.scenario_id}>• {f.title}</li>
                      ))}
                    </ul>
                  </div>
                  <div className="rounded-xl border border-stone bg-ivory-soft p-4">
                    <div className="font-display font-bold uppercase tracking-wider text-ink">
                      Unchanged Passes: {comparison.unchanged_passes}
                    </div>
                    <div className="mt-2 font-body text-graphite">
                      Unchanged Failures: {comparison.unchanged_failures.length}
                    </div>
                  </div>
                </div>
              )}
            </MagicCard>
          </BlurFade>
        </div>
      </div>

      {canManageAgents && modalOpen && activeOrg && selectedAgentId && (
        <ConnectAgentWizard
          orgId={activeOrg.id}
          agentId={selectedAgentId}
          agentName={agents.find((a) => a.id === selectedAgentId)?.name ?? "Agent"}
          onClose={() => setModalOpen(false)}
          onCreated={loadAgentDetails}
        />
      )}
    </AppShell>
  );
}
