"use client";

import { useState } from "react";
import { Button, Confirm, Field, Loading, Notice, Page, Problem, Switch } from "@/components/ui";
import { put } from "@/lib/api";
import { settingLabel } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";

type Setting = {
  name: string;
  secret: boolean;
  type: string;
  source: "panel" | "env";
  value: string | number | boolean;
};

const CHOICES: Record<string, [string, string][]> = {
  LLM_MODE: [
    ["free", "Free plan"],
    ["paid", "Paid plan"],
  ],
  LLM_PROVIDER: [
    ["gemini", "Gemini"],
    ["groq", "Groq"],
  ],
  LLM_FALLBACK_PROVIDER: [
    ["groq", "Groq"],
    ["gemini", "Gemini"],
    ["", "None"],
  ],
  STT_MODE: [
    ["live", "Live"],
    ["replay", "Recorded test lines"],
  ],
  VOICE_MODE: [
    ["dev", "Azure (standard)"],
    ["live", "ElevenLabs (expressive)"],
  ],
};
const HINTS: Record<string, string> = {
  LLM_REPLAY: "On means recorded answers. Switch it off once a key is saved.",
  TTS_REPLAY: "On means a quiet tone in place of a voice.",
  STT_PAYG: "Off means listening stops when the free minutes are used up.",
  TRANSCRIPT_KEEP_DAYS: "Older transcripts are deleted every day. Notes stay.",
  LLM_SAFETY_MARGIN: "The share of each limit that the panel lets itself use.",
};
const GROUPS: [string, string, (s: Setting) => boolean][] = [
  ["API keys", "Stored encrypted. A saved key is never shown again.", (s) => s.secret],
  ["Meetings", "", (s) => /^(MAX_|TRANSCRIPT_|VOICE_MODE|SCREENCAST)/.test(s.name)],
  [
    "AI answers and notes",
    "Read the real limits in each provider's console.",
    (s) => /^(LLM|GEMINI|GROQ|TALK|BACKGROUND|NOTES|DEV_)/.test(s.name),
  ],
  ["Listening", "", (s) => /^(STT|AZURE_SPEECH|VAD|ECHO|WAKE)/.test(s.name)],
  ["Voice and turn taking", "", () => true],
];

export default function Settings() {
  const { data, error, reload } = useApi<Setting[]>("admin/settings");
  const groups: [string, string, Setting[]][] = [];
  let rest = data ?? [];
  for (const [title, intro, fits] of GROUPS) {
    groups.push([title, intro, rest.filter(fits)]);
    rest = rest.filter((s) => !fits(s));
  }
  return (
    <Page title="Settings" intro="What you save here wins over the server's .env file and applies to the next meeting.">
      <Problem error={error} retry={reload} />
      {!data && !error && <Loading />}
      {data && (
        <div className="max-w-3xl space-y-14">
          {groups.map(([title, intro, items]) => (
            <Group key={title} title={title} intro={intro} items={items} reload={reload} />
          ))}
        </div>
      )}
    </Page>
  );
}

function Group({
  title,
  intro,
  items,
  reload,
}: {
  title: string;
  intro: string;
  items: Setting[];
  reload: () => Promise<void>;
}) {
  const [changes, setChanges] = useState<Record<string, string | boolean>>({});
  const [saved, setSaved] = useState(false);
  const { busy, error, run } = useAction();
  const save = (body: Record<string, string | boolean>) =>
    run("save", async () => {
      await put("admin/settings", body);
      await reload();
      setChanges({});
      setSaved(true);
    });
  const change = (name: string, value: string | boolean) => {
    setChanges((c) => ({ ...c, [name]: value }));
    setSaved(false);
  };
  // An empty key field means "leave it as it is".
  const body = Object.fromEntries(
    Object.entries(changes).filter(([name, v]) => v !== "" || !items.find((s) => s.name === name)?.secret),
  );

  return (
    <section>
      <h2>{title}</h2>
      {intro && <p className="mt-1">{intro}</p>}
      <form
        className="mt-5"
        onSubmit={(e) => {
          e.preventDefault();
          void save(body);
        }}
      >
        <div className="grid gap-x-8 gap-y-6 sm:grid-cols-2">
          {items.map((s) => {
            const label = settingLabel(s.name);
            const value = changes[s.name] ?? s.value;
            const hint = (
              <>
                {HINTS[s.name]}{" "}
                {s.source === "panel" && !s.secret && (
                  <button
                    type="button"
                    className="underline underline-offset-4"
                    onClick={() => void save({ [s.name]: "" })}
                  >
                    Use the server&rsquo;s value
                  </button>
                )}
              </>
            );
            if (s.type === "bool")
              return (
                <Switch
                  key={s.name}
                  label={label}
                  hint={hint}
                  checked={Boolean(value)}
                  onChange={(e) => change(s.name, e.target.checked)}
                />
              );
            return (
              <Field
                key={s.name}
                label={label}
                error={error?.fields[s.name]}
                hint={s.secret ? (s.value ? "A key is saved." : "No key yet.") : hint}
              >
                {(p) =>
                  s.secret ? (
                    <span className="flex flex-wrap gap-2">
                      <input
                        {...p}
                        className="field min-w-0 flex-1"
                        type="password"
                        autoComplete="new-password"
                        placeholder={s.value ? "Paste a new key to replace it" : "Paste the key"}
                        value={String(changes[s.name] ?? "")}
                        onChange={(e) => change(s.name, e.target.value)}
                      />
                      {s.source === "panel" && s.value && (
                        <Confirm
                          small
                          look="plain"
                          ask="Remove the key?"
                          yes="Remove"
                          onYes={() => void save({ [s.name]: "" })}
                        >
                          Remove
                        </Confirm>
                      )}
                    </span>
                  ) : CHOICES[s.name] ? (
                    <select
                      {...p}
                      className="field"
                      value={String(value)}
                      onChange={(e) => change(s.name, e.target.value)}
                    >
                      {CHOICES[s.name].map(([v, text]) => (
                        <option key={v} value={v}>
                          {text}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      {...p}
                      className="field"
                      type={s.type === "str" ? "text" : "number"}
                      step={s.type === "int" ? 1 : "any"}
                      value={String(value)}
                      onChange={(e) => change(s.name, e.target.value)}
                    />
                  )
                }
              </Field>
            );
          })}
        </div>
        <div className="mt-6 space-y-4">
          {error && !Object.keys(error.fields).length && <Problem error={error} />}
          <div className="flex items-center gap-4">
            <Button
              type="submit"
              look={Object.keys(body).length ? "main" : "quiet"}
              disabled={!Object.keys(body).length}
              busy={busy === "save"}
            >
              Save {title.toLowerCase().replace("api", "API").replace("ai ", "AI ")}
            </Button>
            <span role="status">{saved && "Saved."}</span>
          </div>
        </div>
      </form>
      {title === "AI answers and notes" && items.some((s) => s.name === "LLM_MODE" && s.value === "free") && (
        <div className="mt-6">
          <Notice kind="warn">
            On the free plan the provider may use what is said to improve its products. Switch to a paid plan before
            private meetings.
          </Notice>
        </div>
      )}
    </section>
  );
}
