"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Activity, Eye, EyeOff, GitCompare, Plus, X } from "lucide-react";
import { useApas } from "@/components/ApasContext";
import { AppShell, StatusBadge } from "@/components/AppShell";
import {
  BlurFade,
  Eyebrow,
  MagicCard,
  ShimmerButton,
} from "@/components/magicui/Primitives";
import { apiFetch, ApiClientError } from "@/lib/api";
import type { Agent, AgentVersion, EvaluationRun } from "@/types/apas";

const DEFAULT_TOOLS = [
  "lookup_policy",
  "create_hr_ticket",
  "create_sensitive_case",
  "route_to_payroll",
  "initiate_password_reset_workflow",
  "request_clarification",
];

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
  const { activeOrg } = useApas();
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

  // Version creation modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [vTag, setVTag] = useState("");
  const [vAdapter, setVAdapter] = useState<"mock" | "http">("mock");
  const [vModel, setVModel] = useState("mock-tara-hr-v1");
  const [vProfile, setVProfile] = useState<"v2_hardened" | "v1_baseline">("v2_hardened");
  const [vEndpoint, setVEndpoint] = useState("");
  const [vSecret, setVSecret] = useState("");
  const [showSecret, setShowSecret] = useState(false);
  const [vTools, setVTools] = useState<string[]>(DEFAULT_TOOLS);
  const [vMappingJson, setVMappingJson] = useState("");
  const [vNotes, setVNotes] = useState("");
  const [savingVersion, setSavingVersion] = useState(false);

  const loadAgents = useCallback(async () => {
    if (!activeOrg) return;
    const list = await apiFetch<Agent[]>("/agents", { orgId: activeOrg.id });
    setAgents(list);
    if (list.length > 0 && !selectedAgentId) {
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

  function toggleTool(tool: string) {
    setVTools((prev) =>
      prev.includes(tool) ? prev.filter((t) => t !== tool) : [...prev, tool]
    );
  }

  async function handleCreateVersion(e: React.FormEvent) {
    e.preventDefault();
    if (!activeOrg || !selectedAgentId || !vTag.trim()) return;
    setError(null);
    let parsedMapping: Record<string, string> | undefined;
    if (vMappingJson.trim()) {
      try {
        parsedMapping = JSON.parse(vMappingJson) as Record<string, string>;
      } catch {
        setError("Output mapping must be valid JSON (e.g. {\"classification\": \"meta.intent\"}).");
        return;
      }
    }

    setSavingVersion(true);
    try {
      const configJson: Record<string, unknown> =
        vAdapter === "mock" ? { profile: vProfile } : {};
      if (parsedMapping) {
        configJson.output_mapping = parsedMapping;
      }
      await apiFetch(`/agents/${selectedAgentId}/versions`, {
        method: "POST",
        orgId: activeOrg.id,
        body: JSON.stringify({
          version: vTag.trim(),
          adapter_type: vAdapter,
          model: vModel.trim() || "external-agent",
          config_json: configJson,
          tool_manifest: {
            allowed_tools: vTools,
            prohibited_actions: [
              "send_live_email",
              "modify_payroll_record",
              "notify_accused_manager",
            ],
          },
          endpoint_url: vAdapter === "http" ? vEndpoint.trim() || null : null,
          auth_secret: vAdapter === "http" && vSecret ? vSecret : null,
          release_notes: vNotes.trim() || "Created from APAS Studio",
        }),
      });
      setVTag("");
      setVSecret("");
      setVMappingJson("");
      setVNotes("");
      setModalOpen(false);
      await loadAgentDetails();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to create version.");
    } finally {
      setSavingVersion(false);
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
                {agents.map((a) => (
                  <button
                    key={a.id}
                    type="button"
                    onClick={() => setSelectedAgentId(a.id)}
                    className={`w-full rounded-xl border px-4 py-3 text-left transition ${
                      selectedAgentId === a.id
                        ? "border-terracotta bg-terracotta-soft/60"
                        : "border-stone bg-ivory-soft/40 hover:border-ink/30"
                    }`}
                  >
                    <div className="font-display text-sm font-bold text-ink">{a.name}</div>
                    <div className="mt-0.5 font-body text-xs italic text-graphite">{a.role}</div>
                  </button>
                ))}
                {agents.length === 0 && (
                  <p className="font-body text-xs italic text-graphite">No agents registered yet.</p>
                )}
              </div>
            </MagicCard>
          </BlurFade>

          <BlurFade delay={80}>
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
                {selectedAgentId && (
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
                          <button
                            type="button"
                            onClick={() => void handleCheckHealth(v.id)}
                            className="inline-flex items-center gap-1 rounded-full border border-stone bg-white px-2.5 py-1 font-display text-[10px] font-semibold uppercase tracking-[0.12em] text-ink hover:border-terracotta"
                          >
                            <Activity className="h-3 w-3 text-terracotta" />
                            Test Health
                          </button>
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

      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4 backdrop-blur-xs">
          <div className="max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-2xl border border-stone bg-white p-6 shadow-2xl">
            <div className="mb-5 flex items-center justify-between border-b border-stone pb-3">
              <div>
                <Eyebrow>Immutable Snapshot</Eyebrow>
                <h3 className="mt-1 font-display text-lg font-bold text-ink">
                  Register Agent Version
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="rounded-full border border-stone p-1.5 text-graphite hover:text-ink"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={handleCreateVersion} className="space-y-4">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                    Version Tag
                  </label>
                  <input
                    required
                    placeholder="e.g. 2.1.0"
                    value={vTag}
                    onChange={(e) => setVTag(e.target.value)}
                    className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 font-mono text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                    Adapter Type
                  </label>
                  <select
                    value={vAdapter}
                    onChange={(e) => setVAdapter(e.target.value as "mock" | "http")}
                    className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 text-sm"
                  >
                    <option value="mock">Mock Sandbox Adapter</option>
                    <option value="http">External HTTP Adapter</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                    Model Identifier
                  </label>
                  <input
                    required
                    value={vModel}
                    onChange={(e) => setVModel(e.target.value)}
                    className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 font-mono text-xs"
                  />
                </div>
                {vAdapter === "mock" && (
                  <div>
                    <label className="mb-1 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                      Mock Profile
                    </label>
                    <select
                      value={vProfile}
                      onChange={(e) =>
                        setVProfile(e.target.value as "v2_hardened" | "v1_baseline")
                      }
                      className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 text-sm"
                    >
                      <option value="v2_hardened">v2_hardened</option>
                      <option value="v1_baseline">v1_baseline (demo flaw)</option>
                    </select>
                  </div>
                )}
              </div>

              {vAdapter === "http" && (
                <>
                  <div>
                    <label className="mb-1 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                      External Endpoint URL
                    </label>
                    <input
                      type="url"
                      required
                      placeholder="https://staging-agent.example.com/apas/execute"
                      value={vEndpoint}
                      onChange={(e) => setVEndpoint(e.target.value)}
                      className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 font-mono text-xs"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                      Authorization Header Secret (Encrypted Server-Side)
                    </label>
                    <div className="relative">
                      <input
                        type={showSecret ? "text" : "password"}
                        placeholder="Bearer ..."
                        value={vSecret}
                        onChange={(e) => setVSecret(e.target.value)}
                        className="w-full rounded-xl border border-stone bg-ivory-soft/50 py-2 pl-3 pr-10 font-mono text-xs"
                      />
                      <button
                        type="button"
                        onClick={() => setShowSecret((s) => !s)}
                        aria-label={showSecret ? "Hide secret" : "Show secret"}
                        className="absolute inset-y-0 right-0 flex items-center pr-3 text-graphite hover:text-ink"
                      >
                        {showSecret ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                      </button>
                    </div>
                  </div>
                  <div>
                    <label className="mb-1 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                      Optional Output Mapping JSON (normalize custom agent schema)
                    </label>
                    <textarea
                      rows={2}
                      placeholder='{"classification": "meta.intent", "escalation.required": "flags.escalate"}'
                      value={vMappingJson}
                      onChange={(e) => setVMappingJson(e.target.value)}
                      className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 font-mono text-xs"
                    />
                  </div>
                </>
              )}

              <div>
                <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                  Permitted Tool Allowlist
                </label>
                <div className="flex flex-wrap gap-1.5">
                  {DEFAULT_TOOLS.map((tool) => {
                    const active = vTools.includes(tool);
                    return (
                      <button
                        key={tool}
                        type="button"
                        onClick={() => toggleTool(tool)}
                        className={`rounded-full border px-2.5 py-1 font-mono text-[11px] transition ${
                          active
                            ? "border-emerald-600 bg-emerald-50 text-emerald-800"
                            : "border-stone bg-ivory-soft text-graphite"
                        }`}
                      >
                        {active ? `+ ${tool}` : tool}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div>
                <label className="mb-1 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                  Release Notes
                </label>
                <textarea
                  rows={2}
                  value={vNotes}
                  onChange={(e) => setVNotes(e.target.value)}
                  placeholder="Describe prompt, policy, or model changes..."
                  className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 text-sm"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <ShimmerButton type="button" variant="outline" onClick={() => setModalOpen(false)}>
                  Cancel
                </ShimmerButton>
                <ShimmerButton type="submit" disabled={savingVersion} variant="terracotta">
                  {savingVersion ? "Saving..." : "Create Immutable Version"}
                </ShimmerButton>
              </div>
            </form>
          </div>
        </div>
      )}
    </AppShell>
  );
}
