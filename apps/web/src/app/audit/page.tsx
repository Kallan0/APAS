"use client";

import React, { useEffect, useState } from "react";
import { useApas } from "@/components/ApasContext";
import { AppShell } from "@/components/AppShell";
import { BlurFade, Eyebrow, MagicCard } from "@/components/magicui/Primitives";
import { apiFetch } from "@/lib/api";
import type { AuditEventItem } from "@/types/apas";

export default function AuditPage() {
  const { activeOrg, activeRole } = useApas();
  const isAdmin = activeRole === "org_admin";
  const [events, setEvents] = useState<AuditEventItem[]>([]);

  useEffect(() => {
    if (!activeOrg) return;
    void apiFetch<AuditEventItem[]>("/audit-events?limit=100", { orgId: activeOrg.id }).then(
      setEvents
    );
  }, [activeOrg]);

  return (
    <AppShell
      eyebrow="Compliance Ledger"
      title="Audit"
      accentWord="log."
      subtitle="Append-only, PII-redacted trail of configuration changes, evaluation executions, human reviews, and probation decisions."
    >
      <BlurFade>
        <MagicCard className="overflow-hidden p-6">
          <div className="mb-4 border-b border-stone pb-3">
            <Eyebrow>Events</Eyebrow>
            <h2 className="mt-1.5 font-display text-lg font-bold text-ink">
              Recorded Mutations ({events.length})
            </h2>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-stone font-display text-[10px] uppercase tracking-[0.16em] text-graphite">
                <tr>
                  <th className="py-3 pr-4 font-semibold">Timestamp (UTC)</th>
                  <th className="py-3 pr-4 font-semibold">Action</th>
                  {isAdmin && <th className="py-3 pr-4 font-semibold">Performed By</th>}
                  <th className="py-3 pr-4 font-semibold">Target</th>
                  <th className="py-3 pr-4 font-semibold">Correlation</th>
                  <th className="py-3 font-semibold">Redacted Metadata</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone/60">
                {events.map((ev) => (
                  <tr key={ev.id} className="hover:bg-ivory-soft/70">
                    <td className="py-3 pr-4 font-mono text-[11px] text-graphite">
                      {new Date(ev.created_at).toISOString()}
                    </td>
                    <td className="py-3 pr-4 font-display font-semibold text-ink">{ev.action}</td>
                    {isAdmin && (
                      <td className="py-3 pr-4 text-[11px]">
                        <div className="font-medium text-ink">
                          {ev.actor_name ?? (ev.actor_id ? ev.actor_id.slice(0, 8) : "System")}
                        </div>
                        {ev.actor_email && (
                          <div className="font-mono text-[10px] text-graphite">
                            {ev.actor_email}
                          </div>
                        )}
                      </td>
                    )}
                    <td className="py-3 pr-4 font-mono text-[11px] text-graphite">
                      {ev.target_type}:{ev.target_id.slice(0, 8)}
                    </td>
                    <td className="py-3 pr-4 font-mono text-[11px] text-graphite">
                      {ev.correlation_id.slice(0, 12)}
                    </td>
                    <td className="py-3 font-mono text-[11px] text-graphite">
                      {JSON.stringify(ev.metadata)}
                    </td>
                  </tr>
                ))}
                {events.length === 0 && (
                  <tr>
                    <td
                      colSpan={isAdmin ? 6 : 5}
                      className="py-8 text-center font-body text-sm italic text-graphite"
                    >
                      No audit events found.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </MagicCard>
      </BlurFade>
    </AppShell>
  );
}
