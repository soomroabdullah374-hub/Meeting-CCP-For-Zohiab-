"use client";

import { useEffect, useState } from "react";
import { Button, Confirm, Field, Loading, Notice, Page, Problem, Switch } from "@/components/ui";
import { blob, del, patch, post } from "@/lib/api";
import { useAction, useApi } from "@/lib/hooks";
import type { Agent, Variant } from "@/lib/types";

export default function Agents() {
  const { data, error, reload } = useApi<Agent[]>("admin/agents");
  const [id, setId] = useState<number | null>(null);
  const action = useAction();
  const agent = data?.find((a) => a.id === id) ?? data?.[0];
  return (
    <Page
      title="Agents"
      action={
        <Button
          busy={action.busy === "new"}
          onClick={() =>
            action.run("new", async () => {
              const made = await post<Agent>("admin/agents", { name: "New agent" });
              await reload();
              setId(made.id);
            })
          }
        >
          Add agent
        </Button>
      }
    >
      <Problem error={error ?? action.error} />
      {!data && !error && <Loading />}
      {data && data.length > 1 && (
        <div role="group" aria-label="Agents" className="mb-8 flex flex-wrap gap-2">
          {data.map((a) => (
            <button
              key={a.id}
              type="button"
              aria-pressed={a.id === agent?.id}
              onClick={() => setId(a.id)}
              className={`button ${a.id === agent?.id ? "bg-plum! text-mint!" : ""}`}
            >
              {a.name}
              {a.is_default && " (default)"}
            </button>
          ))}
        </div>
      )}
      {agent && <Editor key={agent.id} agent={agent} reload={reload} />}
    </Page>
  );
}

function Editor({ agent, reload }: { agent: Agent; reload: () => Promise<void> }) {
  const [draft, setDraft] = useState(agent);
  const [saved, setSaved] = useState(false);
  const [sound, setSound] = useState("");
  const { busy, error, run } = useAction();
  const set = (fields: Partial<Agent>) => {
    setDraft((d) => ({ ...d, ...fields }));
    setSaved(false);
  };
  useEffect(() => () => URL.revokeObjectURL(sound), [sound]);

  return (
    <div className="grid gap-12 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <form
        className="space-y-7"
        onSubmit={(e) => {
          e.preventDefault();
          void run("save", async () => {
            const { id: _, variants: __, ...fields } = draft;
            await patch(`admin/agents/${agent.id}`, fields);
            await reload();
            setSaved(true);
          });
        }}
      >
        <Field label="Name" hint="People say this name to talk to it." error={error?.fields.name}>
          {(p) => (
            <input
              {...p}
              dir="auto"
              className="field"
              required
              maxLength={40}
              value={draft.name}
              onChange={(e) => set({ name: e.target.value })}
            />
          )}
        </Field>
        <Field
          label="Character"
          hint="{agent_name} and {enabled_abilities} are filled in for each meeting."
          error={error?.fields.character_prompt}
        >
          {(p) => (
            <textarea
              {...p}
              dir="auto"
              className="field said"
              rows={14}
              maxLength={6000}
              required
              value={draft.character_prompt}
              onChange={(e) => set({ character_prompt: e.target.value })}
            />
          )}
        </Field>
        <div className="grid gap-7 sm:grid-cols-2">
          <Slider
            label="Talkativeness"
            low="One sentence"
            high="Up to three"
            value={draft.talkativeness}
            set={(talkativeness) => set({ talkativeness })}
          />
          <Slider label="Humour" low="Serious" high="Playful" value={draft.humour} set={(humour) => set({ humour })} />
          <Field label="Voice service">
            {(p) => (
              <select
                {...p}
                className="field"
                value={draft.voice_provider}
                onChange={(e) => set({ voice_provider: e.target.value as Agent["voice_provider"], voice_id: "" })}
              >
                <option value="azure">Azure</option>
                <option value="elevenlabs">ElevenLabs</option>
              </select>
            )}
          </Field>
          <Field label="Voice" hint="Empty uses the voice from Settings.">
            {(p) => (
              <input
                {...p}
                className="field"
                maxLength={80}
                placeholder={draft.voice_provider === "azure" ? "ur-PK-UzmaNeural" : "Voice ID"}
                value={draft.voice_id}
                onChange={(e) => set({ voice_id: e.target.value })}
              />
            )}
          </Field>
          <Field label="Rank in the meeting" hint="Owner is needed to open the whiteboard.">
            {(p) => (
              <select
                {...p}
                className="field"
                value={draft.affiliation}
                onChange={(e) => set({ affiliation: e.target.value as Agent["affiliation"] })}
              >
                <option value="">From the server settings</option>
                <option value="owner">Owner</option>
                <option value="member">Member</option>
              </select>
            )}
          </Field>
        </div>
        {!agent.is_default && (
          <Switch
            label="Default agent"
            hint="New meetings start with this one."
            checked={draft.is_default}
            onChange={(e) => set({ is_default: e.target.checked })}
          />
        )}
        {error && !Object.keys(error.fields).length && <Problem error={error} />}
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" look="main" busy={busy === "save"}>
            Save agent
          </Button>
          <Button
            busy={busy === "voice"}
            onClick={() =>
              run("voice", async () => setSound(URL.createObjectURL(await blob(`admin/agents/${agent.id}/test-voice`))))
            }
          >
            Test saved voice
          </Button>
          {!agent.is_default && (
            <Confirm
              look="plain"
              ask="Delete this agent?"
              yes="Delete agent"
              onYes={() =>
                void run("delete", async () => {
                  await del(`admin/agents/${agent.id}`);
                  await reload();
                })
              }
            >
              Delete agent
            </Confirm>
          )}
          <span role="status">{saved && "Saved. The next meeting uses it."}</span>
        </div>
        {sound && <audio src={sound} controls autoPlay aria-label="Voice sample" />}
      </form>
      <Names agent={agent} reload={reload} />
    </div>
  );
}

function Slider({
  label,
  low,
  high,
  value,
  set,
}: {
  label: string;
  low: string;
  high: string;
  value: number;
  set: (v: number) => void;
}) {
  return (
    <Field label={label}>
      {(p) => (
        <>
          <input
            {...p}
            type="range"
            min={0}
            max={100}
            className="w-full accent-plum"
            value={value}
            onChange={(e) => set(+e.target.value)}
          />
          <span className="flex justify-between text-[0.9375rem] text-lavender-ink">
            <span>{low}</span>
            <span>{high}</span>
          </span>
        </>
      )}
    </Field>
  );
}

function Names({ agent, reload }: { agent: Agent; reload: () => Promise<void> }) {
  const [text, setText] = useState("");
  const { busy, error, run } = useAction();
  const heard = agent.variants.filter((v) => !v.approved);
  const used = agent.variants.filter((v) => v.approved);
  const change = (work: () => Promise<unknown>) =>
    run("change", async () => {
      await work();
      await reload();
    });
  return (
    <aside className="space-y-8">
      <section>
        <h2 className="mb-2">Ways to say its name</h2>
        <p className="mb-3">Speech recognition spells a name in many ways. Any of these wakes it.</p>
        <ul className="mb-4 flex flex-wrap gap-2">
          {used.map((v) => (
            <li key={v.id} className="flex items-center gap-2 rounded-full bg-lavender-pale py-1 pr-2 pl-4">
              <span dir="auto" className="said">
                {v.text}
              </span>
              <button
                type="button"
                aria-label={`Remove ${v.text}`}
                disabled={busy !== ""}
                onClick={() => change(() => del(`admin/wake-variants/${v.id}`))}
                className="grid size-7 place-items-center rounded-full hover:bg-lavender"
              >
                <svg aria-hidden viewBox="0 0 10 10" className="size-2.5 stroke-current stroke-2">
                  <path d="M1 1l8 8M9 1L1 9" />
                </svg>
              </button>
            </li>
          ))}
        </ul>
        <form
          className="flex gap-2"
          onSubmit={async (e) => {
            e.preventDefault();
            if (await change(() => post("admin/wake-variants", { agent: agent.id, text, approved: true }))) setText("");
          }}
        >
          <input
            aria-label="New spelling"
            dir="auto"
            className="field said min-w-0 py-1!"
            required
            maxLength={60}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <Button type="submit" disabled={!text.trim() || busy !== ""}>
            Add
          </Button>
        </form>
        <div className="mt-3">
          <Problem error={error} />
        </div>
      </section>
      <section>
        <h2 className="mb-2">Heard as</h2>
        {!heard.length && (
          <p className="text-lavender-ink">
            When someone says something close to the name, it shows up here for you to approve.
          </p>
        )}
        <ul>
          {heard.map((v: Variant) => (
            <li key={v.id} className="border-t border-lavender-pale py-3">
              <p dir="auto" className="said">
                {v.text}
              </p>
              <p className="mb-2 text-lavender-ink">
                {v.times_heard === 1 ? "Heard once" : `Heard ${v.times_heard} times`}
              </p>
              <div className="flex gap-2">
                <Button small onClick={() => change(() => patch(`admin/wake-variants/${v.id}`, { approved: true }))}>
                  Use it
                </Button>
                <Button small look="plain" onClick={() => change(() => del(`admin/wake-variants/${v.id}`))}>
                  Dismiss
                </Button>
              </div>
            </li>
          ))}
        </ul>
        {heard.length > 0 && (
          <Notice>Approve only what sounds like the name. A common word would wake it all the time.</Notice>
        )}
      </section>
    </aside>
  );
}
