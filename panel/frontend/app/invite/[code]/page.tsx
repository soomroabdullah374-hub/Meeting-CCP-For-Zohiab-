"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Mark, Poster } from "@/components/Capsules";
import { Button, Field, Loading, Notice, Problem } from "@/components/ui";
import { post } from "@/lib/api";
import { whenInline } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { Ability, Status } from "@/lib/types";

type Invite = {
  title: string;
  host_name: string;
  agent_name: string;
  starts_at: string;
  status: Status;
  abilities: Ability[];
  keep_days: number;
  your_name: string;
};

export default function InvitePage() {
  const { code } = useParams<{ code: string }>();
  const path = `invite/${encodeURIComponent(code)}`;
  const { data, error: failed, reload } = useApi<Invite>(path, 15_000);
  const { busy, error, run } = useAction();
  const [name, setName] = useState("");
  const [accept, setAccept] = useState(false);

  useEffect(() => {
    if (data) document.title = `Join ${data.title}`;
  }, [data]);

  const started = data?.status === "live" || data?.status === "starting";
  return (
    <main className="grid min-h-dvh lg:grid-cols-[2fr_3fr]">
      <div className="h-[24dvh] lg:h-auto">
        <Poster />
      </div>
      <div className="flex items-center px-6 py-10 sm:px-12 lg:px-20">
        <div className="w-full max-w-lg">
          <p className="mb-8 flex items-center gap-3 font-display text-xl font-semibold">
            <Mark size={34} /> CCP
          </p>
          {!data && !failed && <Loading />}
          {!data && failed && (
            <>
              <h1>This link doesn&rsquo;t open a meeting</h1>
              <p className="my-4 text-lg">
                {failed.status === 404
                  ? "The link is not complete, or the meeting was removed. Ask the host for a new one."
                  : failed.message}
              </p>
              {failed.status !== 404 && <Button onClick={reload}>Try again</Button>}
            </>
          )}
          {data && (
            <form
              className="space-y-6"
              onSubmit={(e) => {
                e.preventDefault();
                void run("join", async () => {
                  const { url } = await post<{ url: string }>(`${path}/join`, { name, accept_ai: accept });
                  location.href = url;
                });
              }}
            >
              <div>
                <h1 dir="auto">{data.title}</h1>
                <p className="mt-2 text-lg">
                  {data.host_name} invites you.{" "}
                  {started ? "The meeting is on now." : `It starts ${whenInline(data.starts_at)}.`}
                </p>
              </div>
              <Notice>
                <h2 className="mb-1 text-lg">An AI is in this meeting</h2>
                <p>
                  {data.agent_name} listens to everyone. What you say goes to AI services outside this company, which
                  turn it into text and answers. The text is deleted after {data.keep_days} days and the notes stay. No
                  sound is saved here.
                </p>
              </Notice>
              {data.your_name ? (
                <p>
                  You join as <strong>{data.your_name}</strong>.
                </p>
              ) : (
                <Field label="Your name" error={error?.fields.name}>
                  {(p) => (
                    <input
                      {...p}
                      className="field"
                      required
                      maxLength={60}
                      autoComplete="name"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                    />
                  )}
                </Field>
              )}
              <label className="flex cursor-pointer items-start gap-3">
                <input
                  type="checkbox"
                  required
                  checked={accept}
                  onChange={(e) => setAccept(e.target.checked)}
                  className="mt-0.5 size-5 flex-none accent-plum"
                />
                <span>I understand that an AI listens and that my words are written down.</span>
              </label>
              {error && !error.fields.name && <Problem error={error} />}
              <Button type="submit" look="main" busy={busy === "join"}>
                Join the meeting
              </Button>
              {!started && <p className="text-lavender-ink">You can go in early. The AI arrives when the host does.</p>}
            </form>
          )}
        </div>
      </div>
    </main>
  );
}
