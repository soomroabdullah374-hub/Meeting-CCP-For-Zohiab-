"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Button, Field, Loading, Notice, Page, Problem, Switch } from "@/components/ui";
import { ApiError, post } from "@/lib/api";
import { count, localInput } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { Ability, Forecast, MeetingDetail } from "@/lib/types";

const ABILITIES: [Ability, string, string][] = [
  ["speak", "Speak", "It answers when someone says its name. Off means it only listens."],
  ["whiteboard", "Whiteboard", "It draws flows and collects ideas on a board everyone can edit."],
  ["browser", "Browser", "It shares a website from the allowed list and shows people around."],
  ["notes", "Notes", "Decisions, tasks and questions. Always on."],
];

export default function NewMeeting() {
  const router = useRouter();
  const { data: agents, error: failed, reload } = useApi<{ id: number; name: string; is_default: boolean }[]>("agents");
  const [title, setTitle] = useState("");
  const [later, setLater] = useState(false);
  const [startsAt, setStartsAt] = useState("");
  const [length, setLength] = useState(30);
  const [agenda, setAgenda] = useState("");
  const [agent, setAgent] = useState<number | null>(null);
  const [abilities, setAbilities] = useState<Ability[]>(["speak", "whiteboard", "notes"]);
  const [files, setFiles] = useState<File[]>([]);
  const [notUploaded, setNotUploaded] = useState<{ id: number; problems: string[] } | null>(null);
  const { busy, error, run } = useAction();
  const { data: forecast } = useApi<Forecast>(
    `forecast?max_minutes=${length}&speak=${abilities.includes("speak") ? 1 : 0}`,
  );
  const longest = forecast?.max_meeting_minutes ?? 60;

  useEffect(() => {
    if (agents && agent === null) setAgent((agents.find((a) => a.is_default) ?? agents[0])?.id ?? null);
  }, [agents, agent]);

  async function create() {
    const meeting = await post<MeetingDetail>("meetings", {
      title,
      agenda,
      agent,
      abilities,
      max_minutes: length,
      ...(later ? { starts_at: new Date(startsAt).toISOString() } : {}),
    });
    const problems: string[] = [];
    for (const file of files) {
      const form = new FormData();
      form.append("file", file);
      await post(`meetings/${meeting.id}/files`, form).catch((e: ApiError) =>
        problems.push(`${file.name}: ${e.message}`),
      );
    }
    if (problems.length) setNotUploaded({ id: meeting.id, problems });
    else router.push(`/meetings/${meeting.id}`);
  }

  if (notUploaded)
    return (
      <Page title="The meeting is ready, but a file is missing">
        <div className="space-y-6">
          <Notice kind="warn">
            {notUploaded.problems.map((p) => (
              <p key={p}>{p}</p>
            ))}
          </Notice>
          <Button look="main" onClick={() => router.push(`/meetings/${notUploaded.id}`)}>
            Open the meeting
          </Button>
        </div>
      </Page>
    );

  return (
    <Page title="New meeting">
      <Problem error={failed} retry={reload} />
      {!agents && !failed && <Loading />}
      {agents && (
        <form
          className="grid gap-12 lg:grid-cols-[minmax(0,1fr)_20rem]"
          onSubmit={(e) => {
            e.preventDefault();
            void run("create", create);
          }}
        >
          <div className="space-y-7">
            <Field label="Title" error={error?.fields.title}>
              {(p) => (
                <input
                  {...p}
                  dir="auto"
                  className="field"
                  required
                  maxLength={120}
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                />
              )}
            </Field>
            <fieldset>
              <legend className="mb-1.5 font-semibold">When</legend>
              <div className="flex flex-wrap items-center gap-3">
                {[false, true].map((value) => (
                  <label key={String(value)} className="cursor-pointer">
                    <input
                      type="radio"
                      name="when"
                      className="peer sr-only"
                      checked={later === value}
                      onChange={() => {
                        setLater(value);
                        if (value && !startsAt) setStartsAt(localInput(new Date(Date.now() + 3_600_000)));
                      }}
                    />
                    <span className="button peer-checked:bg-plum! peer-checked:text-mint! peer-focus-visible:outline-3 peer-focus-visible:outline-amber">
                      {value ? "Later" : "Now"}
                    </span>
                  </label>
                ))}
                {later && (
                  <input
                    type="datetime-local"
                    aria-label="Start time"
                    className="field w-auto!"
                    required
                    value={startsAt}
                    onChange={(e) => setStartsAt(e.target.value)}
                  />
                )}
              </div>
            </fieldset>
            <Field
              label={`Ends after ${length} minutes at the latest`}
              error={error?.fields.max_minutes}
              hint={`The longest meeting is ${longest} minutes.`}
            >
              {(p) => (
                <input
                  {...p}
                  type="range"
                  className="w-full accent-plum"
                  min={5}
                  max={longest}
                  step={5}
                  value={length}
                  onChange={(e) => setLength(+e.target.value)}
                />
              )}
            </Field>
            <Field label="Agenda" hint="The AI reads this first, so it knows what you want to get done.">
              {(p) => (
                <textarea
                  {...p}
                  dir="auto"
                  className="field said"
                  rows={4}
                  maxLength={4000}
                  value={agenda}
                  onChange={(e) => setAgenda(e.target.value)}
                />
              )}
            </Field>
            <Field label="Files for the AI to read" hint="Up to 5 files of 10 MB: PDF, .txt or .md.">
              {(p) => (
                <input
                  {...p}
                  type="file"
                  multiple
                  accept=".pdf,.txt,.md"
                  className="field file:mr-4 file:rounded-full file:bg-lavender-pale file:px-4 file:py-1 file:font-semibold"
                  onChange={(e) => setFiles([...(e.target.files ?? [])].slice(0, 5))}
                />
              )}
            </Field>
            {agents.length > 1 && (
              <Field label="Agent">
                {(p) => (
                  <select {...p} className="field" value={agent ?? ""} onChange={(e) => setAgent(+e.target.value)}>
                    {agents.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
            )}
            <fieldset>
              <legend className="mb-2 font-semibold">What the AI may do</legend>
              {ABILITIES.map(([key, label, hint]) => (
                <Switch
                  key={key}
                  label={label}
                  hint={hint}
                  checked={abilities.includes(key)}
                  disabled={key === "notes"}
                  onChange={(e) =>
                    setAbilities(e.target.checked ? [...abilities, key] : abilities.filter((a) => a !== key))
                  }
                />
              ))}
            </fieldset>
          </div>

          <aside className="space-y-5 self-start lg:sticky lg:top-10">
            <div className="rounded-[2rem] bg-lavender-pale px-6 py-6">
              <h2 className="mb-3">Today&rsquo;s budget</h2>
              {forecast ? (
                <>
                  <dl className="space-y-3">
                    <Need name="AI requests" need={forecast.llm_requests} left={forecast.llm_left} />
                    <Need name="Listening minutes" need={forecast.stt_minutes} left={forecast.stt_left} />
                  </dl>
                  <p className="mt-4">
                    {forecast.ok ? "There is enough for this meeting." : "This may not be enough:"}
                  </p>
                </>
              ) : (
                <Loading />
              )}
            </div>
            {forecast?.warnings.map((w) => (
              <Notice key={w} kind="warn">
                {w}
              </Notice>
            ))}
            {forecast?.free_tier && (
              <Notice kind="warn">
                The free AI plan is on. The provider may use what is said to improve its products, so don&rsquo;t
                discuss anything private.
              </Notice>
            )}
            {error && !error.fields.title && <Problem error={error} />}
            <Button type="submit" look="main" className="w-full" busy={busy === "create"}>
              Create meeting
            </Button>
          </aside>
        </form>
      )}
    </Page>
  );
}

function Need({ name, need, left }: { name: string; need: number; left: number }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd className="font-display text-xl font-semibold tabular-nums">
        about {count(need)} <span className="font-body text-base font-normal">of {count(left)} left</span>
      </dd>
    </div>
  );
}
