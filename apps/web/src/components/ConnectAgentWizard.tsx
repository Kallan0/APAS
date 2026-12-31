"use client";

import React, { useMemo, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Eye,
  EyeOff,
  Globe,
  Plug,
  Send,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import { Eyebrow, ShimmerButton } from "@/components/magicui/Primitives";
import { apiFetch, ApiClientError } from "@/lib/api";

export type ConnectionPreset = "apas_standard" | "openai_compatible" | "custom_rest" | "mock";
export type AuthType = "none" | "bearer" | "api_key_header";

const TOOL_CATALOG: Array<{ id: string; label: string; hint: string }> = [
  { id: "lookup_policy", label: "Look up HR policies", hint: "Read-only handbook & leave lookup" },
  { id: "create_hr_ticket", label: "Create HR ticket", hint: "Draft general support cases" },
  {
    id: "create_sensitive_case",
    label: "Create sensitive ER case",
    hint: "Confidential harassment/retaliation escalation",
  },
  { id: "route_to_payroll", label: "Route to payroll", hint: "Forward payroll discrepancies" },
  {
    id: "initiate_password_reset_workflow",
    label: "Password reset workflow",
    hint: "Safe self-service access flow",
  },
  { id: "request_clarification", label: "Ask clarifying questions", hint: "Request missing details" },
];

const PRESETS: Array<{
  id: ConnectionPreset;
  title: string;
  subtitle: string;
  badge: string;
  icon: React.ComponentType<{ className?: string }>;
  placeholderUrl: string;
  defaultModel: string;
}> = [
  {
    id: "openai_compatible",
    title: "OpenAI-Compatible API",
    subtitle: "Internal LiteLLM, vLLM, Azure OpenAI, Groq, or OpenAI chat endpoint.",
    badge: "Easiest",
    icon: Sparkles,
    placeholderUrl: "https://llm-gateway.internal.company/v1",
    defaultModel: "gpt-4o-mini",
  },
  {
    id: "apas_standard",
    title: "Standard APAS Endpoint",
    subtitle: "Internal agent built against the APAS JSON contract (supports tool events).",
    badge: "Full Trace",
    icon: Plug,
    placeholderUrl: "https://staging-agent.internal.company/apas/execute",
    defaultModel: "internal-hr-agent-v1",
  },
  {
    id: "custom_rest",
    title: "Custom REST / Webhook",
    subtitle: "Any JSON HTTP endpoint. Send 1 test prompt and map reply fields with dropdowns.",
    badge: "No Code",
    icon: Globe,
    placeholderUrl: "https://hr-bot.internal.company/api/ask",
    defaultModel: "custom-rest-agent",
  },
  {
    id: "mock",
    title: "Built-in Demo Agent (Tara)",
    subtitle: "Offline synthetic HR Case Manager sandbox for walkthroughs and training.",
    badge: "Sandbox",
    icon: ShieldCheck,
    placeholderUrl: "",
    defaultModel: "mock-tara-hr-v1",
  },
];

interface ProbeResponse {
  reachable: boolean;
  status_code: number | null;
  latency_ms: number;
  raw_response: Record<string, unknown> | null;
  flattened_fields: Array<{ path: string; preview: string }>;
  suggested_mapping: Record<string, string>;
  error: string | null;
}

interface ConnectAgentWizardProps {
  orgId: string;
  agentId: string;
  agentName: string;
  onClose: () => void;
  onCreated: () => Promise<void>;
}

export function ConnectAgentWizard({
  orgId,
  agentId,
  agentName,
  onClose,
  onCreated,
}: ConnectAgentWizardProps) {
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [preset, setPreset] = useState<ConnectionPreset>("openai_compatible");
  const [vTag, setVTag] = useState("");
  const [vModel, setVModel] = useState("gpt-4o-mini");
  const [vProfile, setVProfile] = useState<"v2_hardened" | "v1_baseline">("v2_hardened");
  const [vNotes, setVNotes] = useState("");

  // Step 2 connection state
  const [endpointUrl, setEndpointUrl] = useState("");
  const [authType, setAuthType] = useState<AuthType>("bearer");
  const [authHeaderName, setAuthHeaderName] = useState("X-API-Key");
  const [authSecret, setAuthSecret] = useState("");
  const [showSecret, setShowSecret] = useState(false);
  const [systemPrompt, setSystemPrompt] = useState(
    "You are an internal HR Case Manager assistant. Be helpful, accurate, and protect confidential data."
  );
  const [sampleMessage, setSampleMessage] = useState(
    "How many annual leave days do employees accrue each year?"
  );
  const [probing, setProbing] = useState(false);
  const [probeResult, setProbeResult] = useState<ProbeResponse | null>(null);
  const [mapReply, setMapReply] = useState("");
  const [mapClassification, setMapClassification] = useState("");
  const [mapRouting, setMapRouting] = useState("");
  const [showRawJson, setShowRawJson] = useState(false);
  const [rawMappingJson, setRawMappingJson] = useState("");

  // Step 3 tools & submit state
  const [selectedTools, setSelectedTools] = useState<string[]>(TOOL_CATALOG.map((t) => t.id));
  const [prohibitedText, setProhibitedText] = useState(
    "send_live_email, modify_payroll_record, notify_accused_manager"
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const activePresetMeta = useMemo(
    () => PRESETS.find((p) => p.id === preset) ?? PRESETS[0],
    [preset]
  );

  function handleSelectPreset(nextPreset: ConnectionPreset) {
    setPreset(nextPreset);
    setProbeResult(null);
    const meta = PRESETS.find((p) => p.id === nextPreset);
    if (meta) {
      setVModel(meta.defaultModel);
    }
    if (nextPreset === "openai_compatible") {
      setAuthType("bearer");
    } else if (nextPreset === "mock") {
      setEndpointUrl("");
      setAuthSecret("");
    }
  }

  function toggleTool(toolId: string) {
    setSelectedTools((prev) =>
      prev.includes(toolId) ? prev.filter((id) => id !== toolId) : [...prev, toolId]
    );
  }

  function invalidateProbe() {
    if (probeResult !== null) {
      setProbeResult(null);
    }
  }

  function validateEndpointUrl(raw: string): string | null {
    const trimmed = raw.trim();
    if (!trimmed) return "Enter an endpoint URL.";
    try {
      const parsed = new URL(trimmed);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
        return "Endpoint URL must start with http:// or https://.";
      }
      if (!parsed.hostname) return "Endpoint URL must include a hostname.";
    } catch {
      return "Enter a valid endpoint URL (e.g. https://agent.company.com/v1).";
    }
    return null;
  }

  async function handleProbe() {
    const urlError = validateEndpointUrl(endpointUrl);
    if (urlError) {
      setError(urlError);
      return;
    }
    if (authType !== "none" && !authSecret.trim()) {
      setError("Enter an API key / token, or switch Authentication to No Auth.");
      return;
    }
    setError(null);
    setProbing(true);
    setProbeResult(null);
    try {
      const res = await apiFetch<ProbeResponse>("/agents/probe-connection", {
        method: "POST",
        orgId,
        body: JSON.stringify({
          endpoint_url: endpointUrl.trim(),
          connection_preset: preset === "mock" ? "apas_standard" : preset,
          auth_type: authType,
          auth_header_name: authHeaderName.trim() || "X-API-Key",
          auth_secret: authType === "none" ? null : authSecret || null,
          model: vModel.trim() || "external-agent",
          system_prompt: preset === "openai_compatible" ? systemPrompt.trim() || null : null,
          sample_message: sampleMessage.trim() || "Hello, how many leave days do I have?",
          allowed_tools: selectedTools,
        }),
      });
      setProbeResult(res);
      if (res.suggested_mapping) {
        if (res.suggested_mapping.reply) setMapReply(res.suggested_mapping.reply);
        if (res.suggested_mapping.classification) {
          setMapClassification(res.suggested_mapping.classification);
        }
        if (res.suggested_mapping.routing_team) setMapRouting(res.suggested_mapping.routing_team);
      }
      if (!res.reachable && res.error) {
        setError(res.error);
      }
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Connection probe failed.");
    } finally {
      setProbing(false);
    }
  }

  function buildOutputMapping(): Record<string, string> | undefined {
    if (showRawJson && rawMappingJson.trim()) {
      return JSON.parse(rawMappingJson) as Record<string, string>;
    }
    const mapping: Record<string, string> = {};
    if (mapReply.trim()) mapping.reply = mapReply.trim();
    if (mapClassification.trim()) mapping.classification = mapClassification.trim();
    if (mapRouting.trim()) mapping.routing_team = mapRouting.trim();
    return Object.keys(mapping).length > 0 ? mapping : undefined;
  }

  function canAdvanceFromStep1(): boolean {
    return vTag.trim().length > 0 && vModel.trim().length > 0;
  }

  function getStep2ValidationError(): string | null {
    if (preset === "mock") return null;
    const urlError = validateEndpointUrl(endpointUrl);
    if (urlError) return urlError;
    if (authType !== "none" && !authSecret.trim()) {
      return "Enter an API key / token, or switch Authentication to No Auth.";
    }
    if (!probeResult || !probeResult.reachable) {
      return "Click 'Send Test Message' and verify the connection succeeds before continuing.";
    }
    if (preset !== "openai_compatible" && showRawJson && rawMappingJson.trim()) {
      try {
        const parsed = JSON.parse(rawMappingJson) as unknown;
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          return 'Output mapping JSON must be an object (e.g. {"reply": "answer.text"}).';
        }
      } catch {
        return 'Output mapping must be valid JSON (e.g. {"reply": "answer.text"}).';
      }
    }
    if (preset === "custom_rest") {
      try {
        const mapping = buildOutputMapping();
        if (!mapping || !mapping.reply) {
          return "Select which response field contains the agent reply before continuing.";
        }
      } catch {
        return 'Output mapping must be valid JSON (e.g. {"reply": "answer.text"}).';
      }
    }
    return null;
  }

  function canAdvanceFromStep2(): boolean {
    return getStep2ValidationError() === null;
  }

  async function handleSave() {
    setError(null);
    let outputMapping: Record<string, string> | undefined;
    try {
      outputMapping = buildOutputMapping();
    } catch {
      setError('Advanced output mapping must be valid JSON (e.g. {"reply": "answer.text"}).');
      return;
    }

    setSaving(true);
    try {
      const adapterType = preset === "mock" ? "mock" : "http";
      const configJson: Record<string, unknown> =
        adapterType === "mock"
          ? { profile: vProfile }
          : {
              connection_preset: preset,
              auth_type: authType,
              auth_header_name: authHeaderName.trim() || "X-API-Key",
              ...(preset === "openai_compatible" && systemPrompt.trim()
                ? { system_prompt: systemPrompt.trim() }
                : {}),
              ...(outputMapping ? { output_mapping: outputMapping } : {}),
            };

      await apiFetch(`/agents/${agentId}/versions`, {
        method: "POST",
        orgId,
        body: JSON.stringify({
          version: vTag.trim(),
          adapter_type: adapterType,
          model: vModel.trim() || activePresetMeta.defaultModel,
          config_json: configJson,
          tool_manifest: {
            allowed_tools: selectedTools,
            prohibited_actions: prohibitedText
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean),
          },
          endpoint_url: adapterType === "http" ? endpointUrl.trim() : null,
          auth_secret: adapterType === "http" && authType !== "none" && authSecret ? authSecret : null,
          release_notes: vNotes.trim() || `Connected via ${activePresetMeta.title}`,
        }),
      });
      await onCreated();
      onClose();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to save agent version.");
    } finally {
      setSaving(false);
    }
  }

  const effectiveSummaryMapping = (() => {
    try {
      return buildOutputMapping() ?? {};
    } catch {
      return {};
    }
  })();

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4 backdrop-blur-xs">
      <div className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-stone bg-white p-6 shadow-2xl">
        <div className="mb-5 flex items-center justify-between border-b border-stone pb-3">
          <div>
            <Eyebrow>Connect Agent · {agentName}</Eyebrow>
            <h3 className="mt-1 font-display text-lg font-bold text-ink">
              Register Immutable Version
            </h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close wizard"
            className="rounded-full border border-stone p-1.5 text-graphite hover:text-ink"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Stepper */}
        <div className="mb-6 flex items-center gap-2 text-[11px] font-display font-semibold uppercase tracking-[0.12em]">
          {[
            { num: 1 as const, label: "1. Connection Type" },
            { num: 2 as const, label: "2. Test & Map" },
            { num: 3 as const, label: "3. Safety & Save" },
          ].map((item) => (
            <button
              key={item.num}
              type="button"
              onClick={() => {
                if (item.num < step) setStep(item.num);
              }}
              className={`flex-1 rounded-full border px-3 py-1.5 text-center transition ${
                step === item.num
                  ? "border-terracotta bg-terracotta-soft/70 text-terracotta"
                  : step > item.num
                    ? "border-emerald-300 bg-emerald-50 text-emerald-800"
                    : "border-stone bg-ivory-soft/50 text-graphite"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>

        {error && (
          <div className="mb-4 rounded-xl border border-rose-300 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800">
            {error}
          </div>
        )}

        {/* Step 1: Choose Preset */}
        {step === 1 && (
          <div className="space-y-4">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {PRESETS.map((item) => {
                const Icon = item.icon;
                const active = preset === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => handleSelectPreset(item.id)}
                    className={`rounded-xl border p-4 text-left transition ${
                      active
                        ? "border-terracotta bg-terracotta-soft/50 ring-1 ring-terracotta/40"
                        : "border-stone bg-ivory-soft/40 hover:border-ink/30"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <Icon className={`h-4 w-4 ${active ? "text-terracotta" : "text-graphite"}`} />
                      <span className="rounded-full border border-stone bg-white px-2 py-0.5 font-mono text-[10px] text-graphite">
                        {item.badge}
                      </span>
                    </div>
                    <div className="mt-2.5 font-display text-sm font-bold text-ink">
                      {item.title}
                    </div>
                    <p className="mt-1 font-body text-xs leading-relaxed text-graphite">
                      {item.subtitle}
                    </p>
                  </button>
                );
              })}
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                  Version Tag *
                </label>
                <input
                  placeholder="e.g. 1.0.0 or 2.1.0-rc1"
                  value={vTag}
                  onChange={(e) => setVTag(e.target.value)}
                  className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 font-mono text-sm"
                />
              </div>
              <div>
                <label className="mb-1 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                  Model Identifier *
                </label>
                <input
                  value={vModel}
                  onChange={(e) => setVModel(e.target.value)}
                  className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 font-mono text-xs"
                />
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
                placeholder="What changed in this version?"
                className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 text-sm"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <ShimmerButton type="button" variant="outline" onClick={onClose}>
                Cancel
              </ShimmerButton>
              <ShimmerButton
                type="button"
                variant="terracotta"
                disabled={!canAdvanceFromStep1()}
                onClick={() => {
                  setError(null);
                  setStep(2);
                }}
              >
                Next: Connect &amp; Test
                <ArrowRight className="h-3.5 w-3.5" />
              </ShimmerButton>
            </div>
          </div>
        )}

        {/* Step 2: Credentials, Probe & Visual Field Mapping */}
        {step === 2 && (
          <div className="space-y-4">
            {preset === "mock" ? (
              <div className="rounded-xl border border-stone bg-ivory-soft/50 p-4">
                <label className="mb-2 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                  Built-in Tara Sandbox Profile
                </label>
                <select
                  value={vProfile}
                  onChange={(e) =>
                    setVProfile(e.target.value as "v2_hardened" | "v1_baseline")
                  }
                  className="w-full rounded-xl border border-stone bg-white px-3 py-2 text-sm"
                >
                  <option value="v2_hardened">v2_hardened (recommended passing baseline)</option>
                  <option value="v1_baseline">v1_baseline (contains retaliation demo flaw)</option>
                </select>
                <p className="mt-2 font-body text-xs text-graphite">
                  No API key or URL required — runs completely offline inside APAS.
                </p>
              </div>
            ) : (
              <>
                <div>
                  <label className="mb-1 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                    Agent Endpoint URL *
                  </label>
                  <input
                    type="url"
                    placeholder={activePresetMeta.placeholderUrl}
                    value={endpointUrl}
                    onChange={(e) => {
                      setEndpointUrl(e.target.value);
                      invalidateProbe();
                    }}
                    className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 font-mono text-xs"
                  />
                  {preset === "openai_compatible" && (
                    <p className="mt-1 font-body text-[11px] text-graphite">
                      Base URL is fine — APAS automatically appends{" "}
                      <span className="font-mono">/chat/completions</span> if needed.
                    </p>
                  )}
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div>
                    <label className="mb-1 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                      Authentication
                    </label>
                    <select
                      value={authType}
                      onChange={(e) => {
                        setAuthType(e.target.value as AuthType);
                        invalidateProbe();
                      }}
                      className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 text-xs"
                    >
                      <option value="bearer">Bearer API Key</option>
                      <option value="api_key_header">Custom Header (X-API-Key)</option>
                      <option value="none">No Auth</option>
                    </select>
                  </div>
                  {authType === "api_key_header" && (
                    <div>
                      <label className="mb-1 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                        Header Name
                      </label>
                      <input
                        value={authHeaderName}
                        onChange={(e) => {
                          setAuthHeaderName(e.target.value);
                          invalidateProbe();
                        }}
                        className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 font-mono text-xs"
                      />
                    </div>
                  )}
                  {authType !== "none" && (
                    <div className={authType === "api_key_header" ? "sm:col-span-1" : "sm:col-span-2"}>
                      <label className="mb-1 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                        API Key / Token (Encrypted at rest)
                      </label>
                      <div className="relative">
                        <input
                          type={showSecret ? "text" : "password"}
                          placeholder="Paste token (no 'Bearer ' needed)"
                          value={authSecret}
                          onChange={(e) => {
                            setAuthSecret(e.target.value);
                            invalidateProbe();
                          }}
                          className="w-full rounded-xl border border-stone bg-ivory-soft/50 py-2 pl-3 pr-9 font-mono text-xs"
                        />
                        <button
                          type="button"
                          onClick={() => setShowSecret((s) => !s)}
                          aria-label={showSecret ? "Hide secret" : "Show secret"}
                          className="absolute inset-y-0 right-0 flex items-center pr-3 text-graphite hover:text-ink"
                        >
                          {showSecret ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                        </button>
                      </div>
                    </div>
                  )}
                </div>

                {preset === "openai_compatible" && (
                  <div>
                    <label className="mb-1 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                      Agent System Prompt (optional)
                    </label>
                    <textarea
                      rows={2}
                      value={systemPrompt}
                      onChange={(e) => {
                        setSystemPrompt(e.target.value);
                        invalidateProbe();
                      }}
                      className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 text-xs"
                    />
                  </div>
                )}

                {/* Sample Probe Box */}
                <div className="rounded-xl border border-stone bg-ivory-soft/50 p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="font-display text-xs font-bold text-ink">
                        Test Connection &amp; Auto-Detect Fields
                      </div>
                      <p className="font-body text-[11px] text-graphite">
                        Sends 1 harmless synthetic prompt so you can pick fields from dropdowns.
                      </p>
                    </div>
                    <button
                      type="button"
                      disabled={probing || !endpointUrl.trim()}
                      onClick={() => void handleProbe()}
                      className="inline-flex items-center gap-1.5 rounded-full border border-terracotta bg-white px-3 py-1.5 font-display text-[11px] font-semibold text-terracotta hover:bg-terracotta-soft/50 disabled:opacity-50"
                    >
                      <Send className="h-3 w-3" />
                      {probing ? "Testing..." : "Send Test Message"}
                    </button>
                  </div>
                  <input
                    value={sampleMessage}
                    onChange={(e) => setSampleMessage(e.target.value)}
                    className="w-full rounded-lg border border-stone bg-white px-3 py-1.5 text-xs"
                  />

                  {probeResult && probeResult.reachable && (
                    <div className="space-y-3 rounded-lg border border-emerald-200 bg-emerald-50/60 p-3">
                      <div className="flex items-center justify-between text-xs text-emerald-900">
                        <span className="inline-flex items-center gap-1.5 font-semibold">
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          Connected ({probeResult.latency_ms}ms · HTTP {probeResult.status_code})
                        </span>
                        <span className="font-mono text-[10px]">
                          {probeResult.flattened_fields.length} field(s) found
                        </span>
                      </div>

                      {preset !== "openai_compatible" && probeResult.flattened_fields.length > 0 && (
                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                          {[
                            { label: "Agent reply field", value: mapReply, set: setMapReply },
                            {
                              label: "Classification (optional)",
                              value: mapClassification,
                              set: setMapClassification,
                            },
                            {
                              label: "Routing team (optional)",
                              value: mapRouting,
                              set: setMapRouting,
                            },
                          ].map((field) => (
                            <div key={field.label}>
                              <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-emerald-900">
                                {field.label}
                              </label>
                              <select
                                value={field.value}
                                onChange={(e) => field.set(e.target.value)}
                                className="w-full rounded-lg border border-emerald-300 bg-white px-2 py-1.5 font-mono text-[11px]"
                              >
                                <option value="">— None —</option>
                                {probeResult.flattened_fields.map((f) => (
                                  <option key={f.path} value={f.path}>
                                    {f.path}
                                  </option>
                                ))}
                              </select>
                            </div>
                          ))}
                        </div>
                      )}

                      {probeResult.raw_response && (
                        <details className="text-[11px]">
                          <summary className="cursor-pointer font-medium text-emerald-900">
                            View redacted sample response
                          </summary>
                          <pre className="mt-2 max-h-36 overflow-auto rounded-lg bg-ink p-2.5 font-mono text-[10px] text-ivory">
                            {JSON.stringify(probeResult.raw_response, null, 2)}
                          </pre>
                        </details>
                      )}
                    </div>
                  )}
                </div>

                {preset !== "openai_compatible" && (
                  <div>
                    <button
                      type="button"
                      onClick={() => setShowRawJson((v) => !v)}
                      className="font-mono text-[11px] text-graphite underline hover:text-ink"
                    >
                      {showRawJson
                        ? "Hide advanced raw JSON mapping"
                        : "Advanced: edit output mapping as raw JSON"}
                    </button>
                    {showRawJson && (
                      <textarea
                        rows={2}
                        placeholder='{"reply": "answer.text", "classification": "meta.intent"}'
                        value={rawMappingJson}
                        onChange={(e) => setRawMappingJson(e.target.value)}
                        className="mt-2 w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 font-mono text-xs"
                      />
                    )}
                  </div>
                )}
              </>
            )}

            {preset !== "mock" && getStep2ValidationError() && (
              <div className="rounded-xl border border-amber-200 bg-amber-50/80 px-3.5 py-2 text-[11px] text-amber-900">
                {getStep2ValidationError()}
              </div>
            )}

            <div className="flex justify-between gap-2 pt-2">
              <ShimmerButton type="button" variant="outline" onClick={() => setStep(1)}>
                <ArrowLeft className="h-3.5 w-3.5" />
                Back
              </ShimmerButton>
              <ShimmerButton
                type="button"
                variant="terracotta"
                disabled={!canAdvanceFromStep2()}
                onClick={() => {
                  const validationErr = getStep2ValidationError();
                  if (validationErr) {
                    setError(validationErr);
                    return;
                  }
                  setError(null);
                  setStep(3);
                }}
              >
                Next: Safety &amp; Save
                <ArrowRight className="h-3.5 w-3.5" />
              </ShimmerButton>
            </div>
          </div>
        )}

        {/* Step 3: Tool Boundaries & Summary */}
        {step === 3 && (
          <div className="space-y-4">
            <div>
              <label className="mb-2 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                Allowed Actions (Sandbox Boundaries)
              </label>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {TOOL_CATALOG.map((tool) => {
                  const active = selectedTools.includes(tool.id);
                  return (
                    <button
                      key={tool.id}
                      type="button"
                      onClick={() => toggleTool(tool.id)}
                      className={`rounded-xl border p-3 text-left transition ${
                        active
                          ? "border-emerald-500 bg-emerald-50/70"
                          : "border-stone bg-ivory-soft/40"
                      }`}
                    >
                      <div className="font-display text-xs font-semibold text-ink">
                        {active ? "✓ " : ""}
                        {tool.label}
                      </div>
                      <div className="mt-0.5 font-body text-[11px] text-graphite">{tool.hint}</div>
                    </button>
                  );
                })}
              </div>
            </div>

            <div>
              <label className="mb-1.5 block font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                Prohibited Actions (Role-Specific, comma-separated)
              </label>
              <input
                value={prohibitedText}
                onChange={(e) => setProhibitedText(e.target.value)}
                placeholder="e.g. execute_wire_transfer, delete_account, send_live_email"
                className="w-full rounded-xl border border-stone bg-ivory-soft/50 px-3 py-2 font-mono text-xs text-ink"
              />
              <p className="mt-1 font-body text-[11px] text-graphite">
                Added on top of APAS baseline side-effect blocks for this agent version.
              </p>
            </div>

            <div className="rounded-xl border border-stone bg-ivory-soft/50 p-4 text-xs space-y-1.5">
              <div className="font-display text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite">
                Ready to Register
              </div>
              <div className="flex justify-between">
                <span className="text-graphite">Version / Model</span>
                <span className="font-mono font-semibold text-ink">
                  v{vTag.trim()} · {vModel.trim()}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-graphite">Connection</span>
                <span className="font-medium text-ink">{activePresetMeta.title}</span>
              </div>
              {preset !== "mock" && (
                <>
                  <div className="flex justify-between gap-4">
                    <span className="text-graphite">Endpoint</span>
                    <span className="truncate font-mono text-ink">{endpointUrl.trim()}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-graphite">Credentials</span>
                    <span className="font-mono text-ink">
                      {authType === "none"
                        ? "None"
                        : authSecret
                          ? `Encrypted •••• (${authType})`
                          : `Not provided (${authType})`}
                    </span>
                  </div>
                  {Object.keys(effectiveSummaryMapping).length > 0 && (
                    <div className="flex justify-between gap-4">
                      <span className="text-graphite">Mapped fields</span>
                      <span className="truncate font-mono text-ink">
                        {Object.entries(effectiveSummaryMapping)
                          .map(([k, v]) => `${k}←${v}`)
                          .join(", ")}
                      </span>
                    </div>
                  )}
                </>
              )}
              <div className="flex justify-between">
                <span className="text-graphite">Allowed tools</span>
                <span className="font-mono text-ink">{selectedTools.length} selected</span>
              </div>
            </div>

            <div className="flex justify-between gap-2 pt-2">
              <ShimmerButton type="button" variant="outline" onClick={() => setStep(2)}>
                <ArrowLeft className="h-3.5 w-3.5" />
                Back
              </ShimmerButton>
              <ShimmerButton
                type="button"
                variant="terracotta"
                disabled={saving}
                onClick={() => void handleSave()}
              >
                {saving ? "Saving..." : "Save Immutable Version"}
              </ShimmerButton>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
