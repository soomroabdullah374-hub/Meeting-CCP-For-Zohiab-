"use client";

import { useState } from "react";
import { MeetingView } from "@/components/MeetingView";
import { running } from "@/components/meetings";
import { Button, Loading, Page, Problem } from "@/components/ui";
import { useApi } from "@/lib/hooks";
import type { Meeting } from "@/lib/types";

export default function LiveControl() {
  const { data, error, reload } = useApi<Meeting[]>("meetings?scope=all&status=starting,live", 10_000);
  const [chosen, setChosen] = useState<number | null>(null);
  const live = data?.filter(running) ?? [];
  const id = chosen ?? (live.length === 1 ? live[0].id : null);
  if (id) return <MeetingView key={id} id={id} />;
  return (
    <Page title="Live control">
      <Problem error={error} retry={reload} />
      {!data && !error && <Loading />}
      {data && !live.length && <p>No meeting is live. This page opens the next one as soon as it starts.</p>}
      <div className="flex flex-wrap gap-3">
        {live.map((m) => (
          <Button key={m.id} onClick={() => setChosen(m.id)}>
            <span dir="auto">{m.title}</span> with {m.host_name}
          </Button>
        ))}
      </div>
    </Page>
  );
}
