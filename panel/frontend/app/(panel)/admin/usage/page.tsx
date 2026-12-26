"use client";

import { useState } from "react";
import { Budgets } from "@/components/Budgets";
import { Button, Loading, Page, Problem } from "@/components/ui";
import { get } from "@/lib/api";
import { count, date } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { Budget } from "@/lib/types";

type Day = { provider: string; date: string; requests: number; tokens: number; characters: number; seconds: number };
type Row = { meeting: number; meeting__title: string; provider: string; kind: string; units: number };
type Usage = { days: Day[]; meetings: Row[]; budget: Budget; elevenlabs_reported?: { used: number; limit: number } };

const PROVIDERS: Record<string, string> = {
  gemini: "Gemini",
  groq: "Groq",
  azure_stt: "Azure listening",
  azure_tts: "Azure voice",
  elevenlabs: "ElevenLabs",
};
const name = (p: string) => PROVIDERS[p] ?? p;
const say = (kind: string, units: number) =>
  kind === "stt_seconds"
    ? `${count(units / 60)} minutes`
    : `${count(units)} ${kind === "tts_chars" ? "characters" : kind}`;

export default function UsagePage() {
  const { data, error, reload } = useApi<Usage>("admin/usage");
  const [reported, setReported] = useState<Usage["elevenlabs_reported"]>();
  const { busy, error: failed, run } = useAction();
  const days = [...(data?.days ?? [])].sort(
    (a, b) => b.date.localeCompare(a.date) || a.provider.localeCompare(b.provider),
  );
  const meetings = new Map<number, Row[]>();
  for (const row of data?.meetings ?? []) meetings.set(row.meeting, [...(meetings.get(row.meeting) ?? []), row]);

  return (
    <Page
      title="Usage"
      intro="Counted by this panel for the last 30 days. The providers' own pages may differ a little."
    >
      <Problem error={error} retry={reload} />
      {!data && !error && <Loading />}
      {data && (
        <div className="space-y-12">
          <Budgets budget={data.budget} />
          <section>
            <h2 className="mb-2">Compare with ElevenLabs</h2>
            <p className="mb-3">
              {reported
                ? `ElevenLabs counts ${count(reported.used)} of ${count(reported.limit)} credits. This panel counts ${count(data.budget.elevenlabs.used)}.`
                : "Ask ElevenLabs what it has counted this month."}
            </p>
            <Button
              busy={busy === "check"}
              onClick={() =>
                run("check", async () =>
                  setReported((await get<Usage>("admin/usage?check=elevenlabs")).elevenlabs_reported),
                )
              }
            >
              Check now
            </Button>
            <div className="mt-3">
              <Problem error={failed} />
            </div>
          </section>
          <section>
            <h2 className="mb-2">By day</h2>
            {!days.length ? (
              <p>Nothing has been used yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="table min-w-[40rem]">
                  <thead>
                    <tr>
                      <th>Day</th>
                      <th>Service</th>
                      <th className="number">Requests</th>
                      <th className="number">Tokens</th>
                      <th className="number">Characters</th>
                      <th className="number">Minutes heard</th>
                    </tr>
                  </thead>
                  <tbody>
                    {days.map((d) => (
                      <tr key={d.date + d.provider}>
                        <td>{date(`${d.date}T12:00`)}</td>
                        <td>{name(d.provider)}</td>
                        {[d.requests, d.tokens, d.characters, d.seconds / 60].map((n, i) => (
                          <td key={i} className="number">
                            {n ? count(n) : ""}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
          {meetings.size > 0 && (
            <section>
              <h2 className="mb-2">By meeting</h2>
              <table className="table">
                <thead>
                  <tr>
                    <th>Meeting</th>
                    <th>Used</th>
                  </tr>
                </thead>
                <tbody>
                  {[...meetings].map(([id, rows]) => (
                    <tr key={id}>
                      <td>
                        <a
                          href={`/meetings/${id}`}
                          dir="auto"
                          className="underline decoration-lavender underline-offset-4"
                        >
                          {rows[0].meeting__title}
                        </a>
                      </td>
                      <td>
                        {rows.map((r) => (
                          <span key={r.provider + r.kind} className="block">
                            {name(r.provider)}: {say(r.kind, r.units)}
                          </span>
                        ))}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
        </div>
      )}
    </Page>
  );
}
