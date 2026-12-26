"use client";

import Link from "next/link";
import { post } from "@/lib/api";
import { clock, dayName, minutes } from "@/lib/format";
import type { Meeting, MeetingDetail } from "@/lib/types";

export const running = (m: Pick<Meeting, "status">) => m.status === "live" || m.status === "starting";

/** Opens Jitsi in a new tab. The tab must open during the click, or the browser blocks it. */
export async function join(id: number): Promise<string[]> {
  const tab = window.open("", "_blank");
  try {
    const { url, warnings } = await post<{ url: string; warnings: string[] }>(`meetings/${id}/join`);
    if (tab) {
      tab.opener = null;
      tab.location.href = url;
    } else location.href = url;
    return warnings;
  } catch (e) {
    tab?.close();
    throw e;
  }
}

export function agentText(m: Meeting | MeetingDetail): string {
  switch (m.agent_status) {
    case "starting":
      return "On its way in";
    case "joined":
      return m.agent_muted
        ? "Muted, still taking notes"
        : m.listening_paused
          ? "Not listening"
          : "In the meeting and listening";
    case "lost":
      return "Connection lost, starting again";
    case "failed":
      return m.agent_error || "Could not join";
    case "removed":
      return "Removed from this meeting";
    case "left":
      return "Left the meeting";
    default:
      return "Joins when the host does";
  }
}

const STATUS = { scheduled: "Planned", starting: "Starting", live: "Live", ended: "Ended", failed: "Did not start" };

export function StatusTag({ status }: { status: Meeting["status"] }) {
  const look =
    status === "live" || status === "starting"
      ? "bg-amber"
      : status === "failed"
        ? "bg-alarm-pale text-alarm"
        : "bg-lavender-pale";
  return (
    <span className={`inline-block rounded-full px-3 py-0.5 text-[0.9375rem] font-semibold ${look}`}>
      {STATUS[status]}
    </span>
  );
}

/** Meetings by day, the way a diary shows them. */
export function Diary({ meetings, host = false }: { meetings: Meeting[]; host?: boolean }) {
  const days = new Map<string, Meeting[]>();
  for (const m of meetings) {
    const day = dayName(m.started_at ?? m.starts_at);
    days.set(day, [...(days.get(day) ?? []), m]);
  }
  return (
    <div className="space-y-6">
      {[...days].map(([day, items]) => (
        <section key={day} className="grid gap-x-6 sm:grid-cols-[7.5rem_1fr]">
          <h3 className="py-3">{day}</h3>
          <ul>
            {items.map((m) => (
              <li key={m.id} className="border-t border-lavender-pale first:border-t-0 sm:first:border-t">
                <Link
                  href={`/meetings/${m.id}`}
                  className="group -mx-3 flex flex-wrap items-baseline gap-x-5 gap-y-1 rounded-xl px-3 py-3 hover:bg-mint-shade"
                >
                  <span className="w-20 flex-none tabular-nums">{clock(m.started_at ?? m.starts_at)}</span>
                  <span className="min-w-0 flex-1 basis-48">
                    <span
                      dir="auto"
                      className="block font-semibold group-hover:underline group-hover:underline-offset-4"
                    >
                      {m.title}
                    </span>
                    {m.summary && (
                      <span dir="auto" className="said line-clamp-2 block">
                        {m.summary}
                      </span>
                    )}
                  </span>
                  {host && <span>{m.host_name}</span>}
                  <span className="text-lavender-ink">
                    {m.status === "scheduled"
                      ? `up to ${m.max_minutes} min`
                      : `${minutes(m.started_at, m.ended_at)} min`}
                  </span>
                  {(host || m.status === "failed") && <StatusTag status={m.status} />}
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
