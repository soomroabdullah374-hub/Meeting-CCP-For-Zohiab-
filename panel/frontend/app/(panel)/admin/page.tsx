"use client";

import Link from "next/link";
import { Budgets } from "@/components/Budgets";
import { agentText } from "@/components/meetings";
import { Loading, Page, Problem } from "@/components/ui";
import { minutes } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { Budget, Meeting } from "@/lib/types";

export default function Dashboard() {
  const { data, error, reload } = useApi<{ live: Meeting[]; budget: Budget; upcoming: number }>(
    "admin/dashboard",
    10_000,
  );
  return (
    <Page title="Dashboard">
      <Problem error={error} retry={reload} />
      {!data && !error && <Loading />}
      {data && (
        <div className="space-y-12">
          <section>
            <h2 className="mb-3">Live now</h2>
            {data.live.map((m) => (
              <Link
                key={m.id}
                href={`/meetings/${m.id}`}
                className="mb-3 flex flex-wrap items-baseline justify-between gap-x-8 gap-y-1 rounded-[2rem] bg-plum px-7 py-5 text-mint hover:bg-plum-deep"
              >
                <span
                  dir="auto"
                  className="font-display text-xl font-semibold underline decoration-lavender underline-offset-4"
                >
                  {m.title}
                </span>
                <span>{m.host_name}</span>
                <span>
                  {m.agent_name}: {agentText(m).toLowerCase()}
                </span>
                <span className="tabular-nums">
                  {minutes(m.started_at, null)} of {m.max_minutes} min
                </span>
              </Link>
            ))}
            {!data.live.length && (
              <p>
                Nobody is in a meeting.{" "}
                {data.upcoming === 1
                  ? "One is planned."
                  : data.upcoming
                    ? `${data.upcoming} are planned.`
                    : "None are planned."}
              </p>
            )}
          </section>
          <Budgets budget={data.budget} />
        </div>
      )}
    </Page>
  );
}
