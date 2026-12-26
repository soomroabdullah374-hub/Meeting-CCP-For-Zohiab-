"use client";

import Link from "next/link";
import { useState } from "react";
import { agentText, Diary, join, running } from "@/components/meetings";
import { Button, Loading, Notice, Page, Problem } from "@/components/ui";
import { minutes } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { Meeting } from "@/lib/types";

export default function MyMeetings() {
  const { data, error, reload } = useApi<Meeting[]>("meetings", 20_000);
  const action = useAction();
  const [warnings, setWarnings] = useState<string[]>([]);
  const live = data?.filter(running) ?? [];
  const next = (data?.filter((m) => m.status === "scheduled") ?? []).sort((a, b) =>
    a.starts_at.localeCompare(b.starts_at),
  );
  const past = data?.filter((m) => m.status === "ended" || m.status === "failed") ?? [];

  return (
    <Page
      title="My meetings"
      action={
        <Link href="/new" className={`button ${live.length ? "" : "button-main"}`}>
          New meeting
        </Link>
      }
    >
      <div className="space-y-10">
        <Problem error={error} retry={reload} />
        <Problem error={action.error} />
        {warnings.map((w) => (
          <Notice key={w} kind="warn">
            {w}
          </Notice>
        ))}
        {!data && !error && <Loading />}
        {live.map((m) => (
          <section
            key={m.id}
            className="flex flex-wrap items-center justify-between gap-6 rounded-[2.5rem] bg-plum px-8 py-7 text-mint"
          >
            <div className="min-w-0">
              <h2 dir="auto" className="text-2xl">
                {m.title}
              </h2>
              <p className="mt-1">
                Live for {minutes(m.started_at, null)} of {m.max_minutes} minutes. {m.agent_name}:{" "}
                {agentText(m).toLowerCase()}.
              </p>
            </div>
            <div className="flex flex-wrap gap-3">
              <Button
                look="main"
                busy={action.busy === "join"}
                onClick={() => action.run("join", async () => setWarnings(await join(m.id)))}
              >
                Join
              </Button>
              <Link href={`/meetings/${m.id}`} className="button">
                Open live control
              </Link>
            </div>
          </section>
        ))}
        {data && !data.length && (
          <div className="max-w-xl rounded-[2.5rem] bg-lavender-pale px-8 py-8">
            <h2>No meetings yet</h2>
            <p className="my-3">
              Create one and send the link to your team. Your AI teammate joins with you, and the notes appear here when
              you are done.
            </p>
            <Link href="/new" className="button button-main">
              Create your first meeting
            </Link>
          </div>
        )}
        {next.length > 0 && (
          <section>
            <h2 className="mb-2">Coming up</h2>
            <Diary meetings={next} />
          </section>
        )}
        {past.length > 0 && (
          <section>
            <h2 className="mb-2">Past</h2>
            <Diary meetings={past} />
          </section>
        )}
      </div>
    </Page>
  );
}
