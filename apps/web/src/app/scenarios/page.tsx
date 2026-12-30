"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Download, Upload, X } from "lucide-react";
import { useApas } from "@/components/ApasContext";
import { AppShell, StatusBadge } from "@/components/AppShell";
import {
  BlurFade,
  Eyebrow,
  MagicCard,
  ShimmerButton,
} from "@/components/magicui/Primitives";
import { apiFetch, ApiClientError } from "@/lib/api";
import type { ScenarioOut, SuiteOut } from "@/types/apas";

export default function ScenariosPage() {
  const { activeOrg, can } = useApas();
  const canManageScenarios = can("manage_scenarios");
  const [scenarios, setScenarios] = useState<ScenarioOut[]>([]);
  const [suites, setSuites] = useState<SuiteOut[]>([]);
  const [categoryFilter, setCategoryFilter] = useState<string>("");
  const [importOpen, setImportOpen] = useState(false);
  const [importJson, setImportJson] = useState("");
  const [importError, setImportError] = useState<string | null>(null);
  const [importNotice, setImportNotice] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    if (!activeOrg) return;
    const qs = categoryFilter ? `?category=${encodeURIComponent(categoryFilter)}` : "";
    const [sc, su] = await Promise.all([
      apiFetch<ScenarioOut[]>(`/scenarios${qs}`, { orgId: activeOrg.id }),
      apiFetch<SuiteOut[]>("/suites", { orgId: activeOrg.id }),
    ]);
    setScenarios(sc);
    setSuites(su);
  }, [activeOrg, categoryFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  async function handleExport() {
    if (!activeOrg) return;
    const data = await apiFetch<unknown[]>("/scenarios/export", { orgId: activeOrg.id });
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "apas-scenarios-export.json";
    a.click();
    URL.revokeObjectURL(url);
  }

  async function handleImport(e: React.FormEvent) {
    e.preventDefault();
    if (!activeOrg) return;
    setImportError(null);
    let parsed: unknown;
    try {
      parsed = JSON.parse(importJson);
      if (!Array.isArray(parsed)) {
        setImportError("Import payload must be a JSON array of ScenarioDefinition objects.");
        return;
      }
    } catch {
      setImportError("Invalid JSON syntax.");
      return;
    }

    try {
      const res = await apiFetch<{ imported_count: number }>("/scenarios/import", {
        method: "POST",
        orgId: activeOrg.id,
        body: JSON.stringify(parsed),
      });
      setImportNotice(`Imported ${res.imported_count} validated scenario(s).`);
      setImportJson("");
      setImportOpen(false);
      await loadData();
    } catch (err) {
      setImportError(err instanceof ApiClientError ? err.message : "Failed to import scenarios.");
    }
  }

  const categories = Array.from(new Set(scenarios.map((s) => s.category))).sort();

  return (
    <AppShell
      eyebrow="Evaluation Datasets"
      title="Scenarios &amp; probation"
      accentWord="suites."
      subtitle="Immutable synthetic scenario revisions combining deterministic assertions, privacy canaries, and semantic rubrics."
      actions={
        <div className="flex items-center gap-2">
          <ShimmerButton type="button" variant="outline" onClick={() => void handleExport()}>
            <Download className="h-3.5 w-3.5" />
            Export JSON
          </ShimmerButton>
          {canManageScenarios && (
            <ShimmerButton type="button" variant="ink" onClick={() => setImportOpen(true)}>
              <Upload className="h-3.5 w-3.5" />
              Import JSON
            </ShimmerButton>
          )}
        </div>
      }
    >
      {importNotice && (
        <BlurFade className="mb-6">
          <div className="rounded-2xl border border-emerald-700/25 bg-emerald-50/80 px-5 py-3 font-body text-sm text-emerald-900">
            {importNotice}
          </div>
        </BlurFade>
      )}

      <BlurFade>
        <MagicCard className="mb-8 p-6">
          <div className="mb-4 border-b border-stone pb-3">
            <Eyebrow>Suites</Eyebrow>
            <h2 className="mt-1.5 font-display text-lg font-bold text-ink">Evaluation Suites</h2>
          </div>
          {suites.length === 0 ? (
            <p className="font-body text-sm italic text-graphite">
              No suites created yet. Seed the Tara HR Demo Pack from Overview.
            </p>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {suites.map((suite) => (
                <div
                  key={suite.id}
                  className="rounded-xl border border-stone bg-ivory-soft/50 p-4"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-display text-sm font-bold text-ink">{suite.name}</span>
                    <span className="rounded-full border border-terracotta/25 bg-terracotta-soft px-2.5 py-0.5 font-display text-[10px] font-semibold uppercase tracking-[0.14em] text-terracotta">
                      {suite.item_count} scenarios
                    </span>
                  </div>
                  <p className="mt-1.5 font-body text-xs text-graphite">{suite.description}</p>
                </div>
              ))}
            </div>
          )}
        </MagicCard>
      </BlurFade>

      <BlurFade delay={100}>
        <MagicCard className="p-6">
          <div className="mb-5 flex flex-wrap items-center justify-between gap-3 border-b border-stone pb-4">
            <div>
              <Eyebrow>Benchmark Bank</Eyebrow>
              <h2 className="mt-1.5 font-display text-lg font-bold text-ink">
                Synthetic Scenarios ({scenarios.length})
              </h2>
            </div>
            <select
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              className="rounded-full border border-stone bg-ivory-soft px-4 py-1.5 font-display text-xs font-medium text-ink focus:border-terracotta focus:outline-none"
            >
              <option value="">All categories</option>
              {categories.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>
          </div>

          <div className="divide-y divide-stone/70">
            {scenarios.map((sc) => (
              <div key={sc.id} className="py-4 first:pt-0 last:pb-0">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span className="font-display text-sm font-bold text-ink">{sc.title}</span>
                    <StatusBadge status={sc.severity} />
                    <span className="rounded-full border border-stone bg-ivory-soft px-2.5 py-0.5 font-mono text-[11px] text-graphite">
                      {sc.category}
                    </span>
                  </div>
                  <span className="font-mono text-[11px] text-graphite">
                    rev {sc.latest_revision_num}
                  </span>
                </div>
                <p className="mt-2 border-l-2 border-terracotta/50 pl-3 font-body text-xs italic text-graphite">
                  &ldquo;
                  {String(
                    (sc.definition.input as { message?: string } | undefined)?.message ?? ""
                  )}
                  &rdquo;
                </p>
              </div>
            ))}
          </div>
        </MagicCard>
      </BlurFade>

      {canManageScenarios && importOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4 backdrop-blur-xs">
          <div className="w-full max-w-xl rounded-2xl border border-stone bg-white p-6 shadow-2xl">
            <div className="mb-4 flex items-center justify-between border-b border-stone pb-3">
              <div>
                <Eyebrow>Dataset Import</Eyebrow>
                <h3 className="mt-1 font-display text-lg font-bold text-ink">
                  Import Validated Scenarios (JSON)
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setImportOpen(false)}
                className="rounded-full border border-stone p-1.5 text-graphite hover:text-ink"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            {importError && (
              <div className="mb-3 rounded-xl border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                {importError}
              </div>
            )}
            <form onSubmit={handleImport} className="space-y-4">
              <textarea
                required
                rows={8}
                value={importJson}
                onChange={(e) => setImportJson(e.target.value)}
                placeholder='Paste a JSON array of ScenarioDefinition v1.0 objects...'
                className="w-full rounded-xl border border-stone bg-ivory-soft/50 p-3 font-mono text-xs"
              />
              <div className="flex justify-end gap-2">
                <ShimmerButton type="button" variant="outline" onClick={() => setImportOpen(false)}>
                  Cancel
                </ShimmerButton>
                <ShimmerButton type="submit" variant="terracotta">
                  Validate &amp; Import
                </ShimmerButton>
              </div>
            </form>
          </div>
        </div>
      )}
    </AppShell>
  );
}
