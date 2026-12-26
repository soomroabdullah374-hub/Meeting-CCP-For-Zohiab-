"use client";

import { useDeferredValue, useState } from "react";
import { Diary } from "@/components/meetings";
import { Field, Loading, Page, Problem } from "@/components/ui";
import { useApi } from "@/lib/hooks";
import type { Meeting } from "@/lib/types";

export default function AllMeetings() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const query = new URLSearchParams({ scope: "all", q: useDeferredValue(q), status });
  const { data, error, reload } = useApi<Meeting[]>(`meetings?${query}`, 30_000);
  return (
    <Page title="All meetings" intro="Opening someone else's transcript is written to the audit log.">
      <div className="mb-8 grid max-w-2xl gap-4 sm:grid-cols-[1fr_12rem]">
        <Field label="Search title or host">
          {(p) => (
            <input {...p} type="search" dir="auto" className="field" value={q} onChange={(e) => setQ(e.target.value)} />
          )}
        </Field>
        <Field label="Show">
          {(p) => (
            <select {...p} className="field" value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">All</option>
              <option value="starting,live">Live</option>
              <option value="scheduled">Planned</option>
              <option value="ended">Ended</option>
              <option value="failed">Did not start</option>
            </select>
          )}
        </Field>
      </div>
      <Problem error={error} retry={reload} />
      {!data && !error && <Loading />}
      {data && !data.length && <p>No meeting matches.</p>}
      {data && <Diary meetings={data} host />}
    </Page>
  );
}
