"use client";

import { useDeferredValue, useState } from "react";
import { Field, Loading, Page, Problem } from "@/components/ui";
import { when } from "@/lib/format";
import { useApi } from "@/lib/hooks";

type Event = {
  id: number;
  actor_name: string;
  action: string;
  target: string;
  details: Record<string, unknown>;
  created_at: string;
};
type Try = {
  id: number;
  meeting: number | null;
  meeting__title: string;
  host: string;
  port: number;
  allowed: boolean;
  reason: string;
  created_at: string;
};

const words = (action: string) => action.replace(/[._-]/g, " ");
const details = (d: Record<string, unknown>) =>
  Object.entries(d)
    .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(", ") : typeof v === "object" ? JSON.stringify(v) : v}`)
    .join("; ");

export default function Audit() {
  const [q, setQ] = useState("");
  const [tab, setTab] = useState<"events" | "browser">("events");
  const query = useDeferredValue(q);
  const events = useApi<Event[]>(tab === "events" ? `admin/audit?q=${encodeURIComponent(query)}` : null);
  const tries = useApi<Try[]>(tab === "browser" ? "admin/egress" : null);
  const current = tab === "events" ? events : tries;
  return (
    <Page title="Audit log" intro="The latest 300 entries. Nobody can change or delete them here.">
      <div className="mb-6 flex flex-wrap items-end gap-4">
        <div role="group" aria-label="Log" className="flex gap-2">
          {(["events", "browser"] as const).map((t) => (
            <button
              key={t}
              type="button"
              aria-pressed={tab === t}
              onClick={() => setTab(t)}
              className={`button ${tab === t ? "bg-plum! text-mint!" : ""}`}
            >
              {t === "events" ? "Changes" : "Browser connections"}
            </button>
          ))}
        </div>
        {tab === "events" && (
          <Field label="Search person or action" className="w-full max-w-xs">
            {(p) => <input {...p} type="search" className="field" value={q} onChange={(e) => setQ(e.target.value)} />}
          </Field>
        )}
      </div>
      <Problem error={current.error} retry={current.reload} />
      {!current.data && !current.error && <Loading />}
      {current.data && !current.data.length && <p>Nothing here yet.</p>}
      <div className="overflow-x-auto">
        {tab === "events" && events.data && events.data.length > 0 && (
          <table className="table min-w-[44rem]">
            <thead>
              <tr>
                <th>When</th>
                <th>Who</th>
                <th>What</th>
                <th>Details</th>
              </tr>
            </thead>
            <tbody>
              {events.data.map((e) => (
                <tr key={e.id}>
                  <td className="whitespace-nowrap">{when(e.created_at)}</td>
                  <td className="break-all">{e.actor_name}</td>
                  <td>
                    {words(e.action)}
                    <span className="block text-lavender-ink">{e.target.replace(":", " ")}</span>
                  </td>
                  <td dir="auto" className="break-words">
                    {details(e.details)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {tab === "browser" && tries.data && tries.data.length > 0 && (
          <table className="table min-w-[44rem]">
            <thead>
              <tr>
                <th>When</th>
                <th>Meeting</th>
                <th>Address</th>
                <th>Result</th>
              </tr>
            </thead>
            <tbody>
              {tries.data.map((t) => (
                <tr key={t.id}>
                  <td className="whitespace-nowrap">{when(t.created_at)}</td>
                  <td dir="auto">{t.meeting__title}</td>
                  <td className="break-all">
                    {t.host}:{t.port}
                  </td>
                  <td className={t.allowed ? "" : "text-alarm"}>{t.allowed ? "Allowed" : `Blocked: ${t.reason}`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </Page>
  );
}
