"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { del, get, patch, post } from "@/lib/api";
import { clock, date, minutes, plural, when } from "@/lib/format";
import { useAction, useMeeting } from "@/lib/hooks";
import { groupLines } from "@/lib/live";
import type { Line, MeetingDetail, Mode, Note, NoteType } from "@/lib/types";
import { AgentPresence, type Presence } from "./Capsules";
import { agentText, join, running, StatusTag } from "./meetings";
import { useMe } from "./Shell";
import { Button, Confirm, CopyButton, Field, Loading, Notice, Problem } from "./ui";

export function MeetingView({ id }: { id: number }) {
  const live = useMeeting(id);
  const { meeting, lines, notes, failure, connected, load } = live;
  const action = useAction();
  const [warnings, setWarnings] = useState<string[]>([]);
  const [marked, setMarked] = useState<string[]>([]);
  const me = useMe();

  useEffect(() => {
    if (meeting) document.title = `${meeting.title} | CCP meetings`;
  }, [meeting]);

  if (!meeting)
    return failure ? (
      failure.status === 404 ? (
        <>
          <h1>There is no such meeting</h1>
          <p className="my-4">It may belong to someone else, or the link is not complete.</p>
          <Link href="/" className="button">
            My meetings
          </Link>
        </>
      ) : (
        <Problem error={failure} retry={load} />
      )
    ) : (
      <Loading />
    );

  const on = running(meeting);
  const planned = meeting.status === "scheduled";
  const over = !on && !planned;

  function showLines(ids: string[]) {
    setMarked(ids);
    document.getElementById(`line-${ids[0]}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  }

  return (
    <>
      <header className="mb-8 flex flex-wrap items-start justify-between gap-5">
        <div className="min-w-0">
          <h1 dir="auto">{meeting.title}</h1>
          <p className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
            <StatusTag status={meeting.status} />
            <Clock meeting={meeting} />
            <span>Host: {meeting.host_name}</span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {!over && (
            <Button
              look="main"
              busy={action.busy === "join"}
              onClick={() =>
                action.run("join", async () => {
                  setWarnings(await join(id));
                  await load();
                })
              }
            >
              {on ? "Join" : "Start and join"}
            </Button>
          )}
          {on && (
            <Confirm
              ask="End it for everyone?"
              yes="End meeting"
              busy={action.busy === "end"}
              onYes={() =>
                void action.run("end", async () => {
                  await post(`meetings/${id}/end`);
                  await load();
                })
              }
            >
              End meeting
            </Confirm>
          )}
        </div>
      </header>

      <div className="mb-8 space-y-3 empty:hidden">
        <Problem error={action.error} />
        {!connected && on && <Notice kind="warn">The live connection dropped. Trying again.</Notice>}
        {live.error && (
          <Notice kind="error" onClose={live.clearError}>
            {live.error}
          </Notice>
        )}
        {on &&
          warnings.map((w) => (
            <Notice key={w} kind="warn">
              {w}
            </Notice>
          ))}
        {on && meeting.budget_level > 0 && <Notice kind="warn">{LEVELS[meeting.budget_level] ?? LEVELS[3]}</Notice>}
        {meeting.notes_waiting && (
          <Notice kind="warn">
            Some notes are still missing, because today&rsquo;s AI budget is used up. They are written as soon as there
            is budget again.
          </Notice>
        )}
      </div>

      {planned && <Planned meeting={meeting} />}
      {!planned && (
        <div className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_22rem]">
          <div className="min-w-0 space-y-10">
            {over && (
              <Outcome
                on={false}
                meeting={meeting}
                notes={notes}
                show={showLines}
                reload={load}
                hasLines={lines.length > 0}
              />
            )}
            <Transcript lines={lines} on={on} marked={marked} id={id} agent={meeting.agent_name} clear={load} />
          </div>
          <aside className="space-y-8 lg:sticky lg:top-10 lg:max-h-[calc(100dvh-5rem)] lg:self-start lg:overflow-y-auto">
            {on && <Control meeting={meeting} said={lines.filter((l) => l.is_agent).length} />}
            {on && <Notes on notes={notes} show={showLines} hasLines={lines.length > 0} reload={load} />}
            {meeting.has_board && <Board id={id} />}
            <People meeting={meeting} />
            {on && <InviteLink link={meeting.invite_link} />}
            {over && me.role === "admin" && meeting.echo_dropped > 0 && (
              <p className="text-lavender-ink">
                Sounds ignored while the agent spoke, such as its own echo: {meeting.echo_dropped}
              </p>
            )}
          </aside>
        </div>
      )}
    </>
  );
}

const LEVELS: Record<number, string> = {
  1: "AI budget is getting low, so notes are written less often.",
  2: "AI budget is low. Answers are shorter, and a backup AI may answer.",
  3: "Today's AI budget is used up. The transcript goes on, and the AI only says prepared lines.",
};

function Clock({ meeting }: { meeting: MeetingDetail }) {
  const [now, setNow] = useState(() => new Date());
  const on = running(meeting);
  useEffect(() => {
    if (!on) return;
    const timer = setInterval(() => setNow(new Date()), 10_000);
    return () => clearInterval(timer);
  }, [on]);
  if (meeting.status === "scheduled")
    return <span>{`${when(meeting.starts_at)}, up to ${meeting.max_minutes} minutes`}</span>;
  if (on)
    return (
      <span className="tabular-nums">{`${minutes(meeting.started_at, null, now)} of ${meeting.max_minutes} minutes`}</span>
    );
  return (
    <span>{`${when(meeting.started_at ?? meeting.starts_at)}, ${plural(minutes(meeting.started_at, meeting.ended_at), "minute")}`}</span>
  );
}

function Planned({ meeting }: { meeting: MeetingDetail }) {
  const names = {
    speak: "speak",
    whiteboard: "use the whiteboard",
    browser: "share allowed websites",
    notes: "take notes",
  };
  return (
    <div className="grid max-w-4xl gap-10 md:grid-cols-2">
      <InviteLink link={meeting.invite_link} />
      <section>
        <h2 className="mb-2">{meeting.agent_name} may</h2>
        <ul className="list-inside list-disc marker:text-lavender">
          {meeting.abilities.map((a) => (
            <li key={a}>{names[a]}</li>
          ))}
        </ul>
      </section>
      {meeting.agenda && (
        <section>
          <h2 className="mb-2">Agenda</h2>
          <p dir="auto" className="said whitespace-pre-wrap">
            {meeting.agenda}
          </p>
        </section>
      )}
      {meeting.files.length > 0 && (
        <section>
          <h2 className="mb-2">Files the AI reads</h2>
          <ul>
            {meeting.files.map((f) => (
              <li key={f.id} className="break-words">
                {f.name}
                {!f.readable && <span className="text-alarm"> has no text the AI can read</span>}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function InviteLink({ link }: { link: string }) {
  return (
    <section>
      <h2 className="mb-2">Invite people</h2>
      <p className="mb-3">Guests need no account. They see that an AI is listening before they join.</p>
      <div className="flex gap-2">
        <input
          readOnly
          aria-label="Invite link"
          className="field min-w-0"
          value={link}
          onFocus={(e) => e.target.select()}
        />
        <CopyButton text={link} />
      </div>
    </section>
  );
}

const MODES: [Mode, string, string | null][] = [
  ["notes", "Notes", null],
  ["whiteboard", "Board", "whiteboard"],
  ["brainstorm", "Brainstorm", "whiteboard"],
  ["showcase", "Browser", "browser"],
];

function Control({ meeting, said }: { meeting: MeetingDetail; said: number }) {
  const { busy, error, run } = useAction();
  const [text, setText] = useState("");
  const send = (action: string, value?: unknown) =>
    run(action, () => post(`meetings/${meeting.id}/control`, { action, value }));
  const here = meeting.agent_status === "joined";
  const gone = ["left", "removed", "failed", "off"].includes(meeting.agent_status);
  const state: Presence = here
    ? meeting.agent_muted || meeting.listening_paused
      ? "muted"
      : "here"
    : meeting.agent_status === "starting"
      ? "coming"
      : meeting.agent_status === "lost"
        ? "lost"
        : "away";
  const allowed = MODES.filter(([, , needs]) => !needs || meeting.abilities.includes(needs as "browser"));

  return (
    <section aria-label="Live control" className="rounded-[2.5rem] bg-plum px-6 py-6 text-mint">
      <div className="flex items-center gap-4">
        <AgentPresence state={state} said={said} />
        <div className="min-w-0">
          <h2 className="text-2xl">{meeting.agent_name}</h2>
          <p role="status">{agentText(meeting)}</p>
        </div>
      </div>
      {gone ? (
        <p className="mt-4">
          People can keep talking. {meeting.agent_status === "failed" ? "The host can press Join to try again." : ""}
        </p>
      ) : (
        <div className="mt-5 space-y-5">
          {allowed.length > 1 && (
            <fieldset disabled={!here}>
              <legend className="mb-2">Doing now</legend>
              <div className="flex flex-wrap gap-2">
                {allowed.map(([mode, name]) => (
                  <button
                    key={mode}
                    type="button"
                    aria-pressed={meeting.mode === mode}
                    onClick={() => send("set_mode", mode)}
                    className={`rounded-full px-4 py-1.5 font-semibold ${meeting.mode === mode ? "bg-mint text-plum-deep" : "bg-plum-soft"}`}
                  >
                    {name}
                  </button>
                ))}
              </div>
            </fieldset>
          )}
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (await send("say", text)) setText("");
            }}
          >
            <label htmlFor="say" className="mb-1.5 block">
              Have it say a line
            </label>
            <div className="flex gap-2">
              <input
                id="say"
                dir="auto"
                className="field said min-w-0 py-1!"
                maxLength={400}
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
              <Button type="submit" busy={busy === "say"} disabled={!here || !text.trim()}>
                Say
              </Button>
            </div>
          </form>
          <div className="flex flex-wrap gap-2">
            <Button
              small
              disabled={!here}
              busy={busy.endsWith("mute")}
              onClick={() => send(meeting.agent_muted ? "unmute" : "mute")}
            >
              {meeting.agent_muted ? "Unmute" : "Mute"}
            </Button>
            <Button
              small
              disabled={!here}
              busy={busy.endsWith("listening")}
              onClick={() => send(meeting.listening_paused ? "resume_listening" : "pause_listening")}
            >
              {meeting.listening_paused ? "Listen again" : "Stop listening"}
            </Button>
            {meeting.abilities.includes("browser") && (
              <Button small disabled={!here} onClick={() => send("stop_browser")}>
                Stop browser
              </Button>
            )}
            <Confirm small ask="Send it out of this meeting?" yes="Remove" onYes={() => void send("remove")}>
              Remove
            </Confirm>
          </div>
          <label className="flex items-center justify-between gap-4">
            <span>Voice</span>
            <select
              className="field w-auto! py-1.5"
              value={meeting.voice_mode}
              onChange={(e) => send("set_voice", e.target.value)}
            >
              <option value="dev">Azure (standard)</option>
              <option value="live">ElevenLabs (expressive)</option>
            </select>
          </label>
        </div>
      )}
      {error && (
        <div className="mt-4 text-plum-deep">
          <Problem error={error} />
        </div>
      )}
    </section>
  );
}

function Transcript({
  lines,
  on,
  marked,
  id,
  agent,
  clear,
}: {
  lines: Line[];
  on: boolean;
  marked: string[];
  id: number;
  agent: string;
  clear: () => void;
}) {
  const groups = useMemo(() => groupLines(lines), [lines]);
  const end = useRef<HTMLDivElement>(null);
  const [follow, setFollow] = useState(true);
  const action = useAction();

  // Follow the talk only while the reader is at the bottom.
  useEffect(() => {
    if (!end.current || !on) return;
    const watch = new IntersectionObserver(([e]) => setFollow(e.isIntersecting), { rootMargin: "0px 0px 120px" });
    watch.observe(end.current);
    return () => watch.disconnect();
  }, [on]);
  useEffect(() => {
    if (on && follow && lines.length) end.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    // Only a new line moves the page.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lines.length]);

  return (
    <section>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2>Transcript</h2>
        {!on && lines.length > 0 && (
          <Confirm
            small
            look="plain"
            ask="Delete every line for good?"
            yes="Delete transcript"
            onYes={() =>
              void action.run("delete", async () => {
                await del(`meetings/${id}/transcript`);
                clear();
              })
            }
          >
            Delete transcript
          </Confirm>
        )}
      </div>
      <Problem error={action.error} />
      {!lines.length && (
        <p className="text-lavender-ink">
          {on
            ? "What people say appears here a moment after they say it."
            : "There is no transcript. It was deleted, or nobody spoke."}
        </p>
      )}
      <ol className="space-y-5" aria-live={on ? "polite" : undefined}>
        {groups.map((g) => (
          <li key={g.key} className={g.is_agent ? "rounded-[1.75rem] bg-lavender-pale px-5 py-4" : "px-5"}>
            <p className="flex items-baseline justify-between gap-4">
              <strong className="font-display">{g.speaker || agent}</strong>
              <time dateTime={g.at} className="text-[0.9375rem] tabular-nums text-lavender-ink">
                {clock(g.at)}
              </time>
            </p>
            <div className="said mt-1">
              {g.lines.map((l) => (
                <p
                  key={l.id}
                  id={`line-${l.uid}`}
                  dir="auto"
                  className={`-mx-2 rounded-lg px-2 ${marked.includes(l.uid) ? "bg-amber-pale" : ""} ${l.is_late ? "text-lavender-ink" : ""}`}
                >
                  {l.text}
                </p>
              ))}
            </div>
          </li>
        ))}
      </ol>
      <div ref={end} />
    </section>
  );
}

const TYPES: [NoteType, string][] = [
  ["decision", "Decisions"],
  ["task", "Tasks"],
  ["question", "Open questions"],
  ["point", "Other points"],
];

type NotesProps = {
  on: boolean;
  notes: Note[];
  show: (lines: string[]) => void;
  hasLines: boolean;
  reload: () => void;
};

function Notes({ on, notes, show, hasLines, reload }: NotesProps) {
  return (
    <section>
      <h2 className="mb-3">Notes</h2>
      {!notes.length && (
        <p className="text-lavender-ink">
          {on ? "No notes yet. They are written every few minutes and when the meeting ends." : "Nothing was noted."}
        </p>
      )}
      <div className="space-y-6">
        {TYPES.map(([type, title]) => {
          const items = notes.filter((n) => n.type === type);
          return (
            items.length > 0 && (
              <div key={type}>
                <h3 className="mb-1">{title}</h3>
                <ul>
                  {items.map((n) => (
                    <NoteItem key={n.id} note={n} show={hasLines ? show : undefined} reload={reload} />
                  ))}
                </ul>
              </div>
            )
          );
        })}
      </div>
    </section>
  );
}

function NoteItem({ note, show, reload }: { note: Note; show?: (lines: string[]) => void; reload: () => void }) {
  const [draft, setDraft] = useState<Note | null>(null);
  const { busy, error, run } = useAction();
  if (draft)
    return (
      <li className="border-t border-lavender-pale py-4">
        <form
          className="space-y-3"
          onSubmit={async (e) => {
            e.preventDefault();
            const { type, text, owner_name, due_date } = draft;
            if (
              await run("save", () => patch(`notes/${note.id}`, { type, text, owner_name, due_date: due_date || null }))
            ) {
              setDraft(null);
              reload();
            }
          }}
        >
          <Field label="Note" error={error?.fields.text}>
            {(p) => (
              <textarea
                {...p}
                dir="auto"
                autoFocus
                required
                className="field said"
                rows={3}
                value={draft.text}
                onChange={(e) => setDraft({ ...draft, text: e.target.value })}
              />
            )}
          </Field>
          <Field label="Kind">
            {(p) => (
              <select
                {...p}
                className="field"
                value={draft.type}
                onChange={(e) => setDraft({ ...draft, type: e.target.value as NoteType })}
              >
                <option value="decision">Decision</option>
                <option value="task">Task</option>
                <option value="question">Open question</option>
                <option value="point">Other point</option>
              </select>
            )}
          </Field>
          <Field label="Who does it">
            {(p) => (
              <input
                {...p}
                dir="auto"
                className="field"
                maxLength={60}
                value={draft.owner_name}
                onChange={(e) => setDraft({ ...draft, owner_name: e.target.value })}
              />
            )}
          </Field>
          <Field label="Due">
            {(p) => (
              <input
                {...p}
                type="date"
                className="field"
                value={draft.due_date ?? ""}
                onChange={(e) => setDraft({ ...draft, due_date: e.target.value })}
              />
            )}
          </Field>
          {error && !error.fields.text && <Problem error={error} />}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" small look="main" busy={busy === "save"}>
              Save note
            </Button>
            <Button small onClick={() => setDraft(null)}>
              Cancel
            </Button>
            <Confirm
              small
              look="plain"
              ask="Delete it?"
              yes="Delete note"
              onYes={() =>
                void run("delete", async () => {
                  await del(`notes/${note.id}`);
                  reload();
                })
              }
            >
              Delete note
            </Confirm>
          </div>
        </form>
      </li>
    );
  return (
    <li className="border-t border-lavender-pale py-3">
      <p dir="auto" className="said">
        {note.text}
      </p>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        {note.owner_name && <strong dir="auto">{note.owner_name}</strong>}
        {note.due_date && <span>due {date(`${note.due_date}T12:00`)}</span>}
        <span className="flex gap-4 text-[0.9375rem]">
          {show && note.source_lines.length > 0 && (
            <button
              type="button"
              className="underline decoration-lavender underline-offset-4"
              onClick={() => show(note.source_lines)}
            >
              Show in transcript
            </button>
          )}
          <button
            type="button"
            className="underline decoration-lavender underline-offset-4"
            onClick={() => setDraft(note)}
          >
            Edit
          </button>
        </span>
      </div>
    </li>
  );
}

function Outcome({ meeting, ...rest }: { meeting: MeetingDetail } & NotesProps) {
  return (
    <>
      <section>
        <h2 className="mb-2">Summary</h2>
        {meeting.summary ? (
          <p dir="auto" className="said max-w-[65ch] text-lg whitespace-pre-wrap">
            {meeting.summary}
          </p>
        ) : (
          <p className="text-lavender-ink">
            {meeting.status === "failed" ? "The meeting did not start." : "No summary was written."}
          </p>
        )}
      </section>
      <Notes {...rest} />
    </>
  );
}

function Board({ id }: { id: number }) {
  const [image, setImage] = useState<string | null>(null);
  useEffect(() => {
    get<{ image: string }>(`meetings/${id}/board`).then(
      (b) => setImage(b.image),
      () => setImage(""),
    );
  }, [id]);
  return (
    <section>
      <h2 className="mb-3">Whiteboard</h2>
      {image === "" && <p className="text-lavender-ink">The board was saved without a picture.</p>}
      {image && (
        <>
          {/* A data URL from our own database: there is nothing for next/image to optimise. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={image}
            alt="The board as it was when it was last saved"
            className="w-full rounded-2xl border border-lavender bg-white p-3"
          />
          <a href={image} download={`board-${id}.png`} className="button button-small mt-3">
            Save picture
          </a>
        </>
      )}
    </section>
  );
}

function People({ meeting }: { meeting: MeetingDetail }) {
  const people = meeting.participants.filter((p) => p.joined_at);
  if (!people.length) return null;
  const on = running(meeting);
  return (
    <section>
      <h2 className="mb-2">People</h2>
      <ul>
        {people.map((p) => (
          <li key={p.id} className={on && p.left_at ? "text-lavender-ink" : ""}>
            <span dir="auto">{p.name}</span>
            {p.is_guest && " (guest)"}
            {on && p.left_at && ", left"}
          </li>
        ))}
      </ul>
    </section>
  );
}
