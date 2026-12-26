"use client";

import { useState } from "react";
import { Button, Confirm, Field, Loading, Page, Problem, Switch } from "@/components/ui";
import { del, patch, post } from "@/lib/api";
import { useAction, useApi } from "@/lib/hooks";

type Site = { id: number; host: string; port: number; allow_private: boolean };
type Demo = { id: number; name: string; start_url: string; steps: string; is_active: boolean };
const EXAMPLE = `- say: یہ ہمارا نیا لاگ ان پیج ہے۔
- click: Sign in
- wait: 2
- type: Email
  text: demo@example.com
- say: بس اتنا ہی!`;

export default function Demos() {
  return (
    <Page
      title="Browser demos"
      intro="The shared browser can only open the websites listed here. Everything else is blocked, and every try is logged."
    >
      <div className="grid gap-14 lg:grid-cols-[20rem_minmax(0,1fr)]">
        <Sites />
        <Scripts />
      </div>
    </Page>
  );
}

function Sites() {
  const { data, error, reload } = useApi<Site[]>("admin/sites");
  const [host, setHost] = useState("");
  const [port, setPort] = useState("443");
  const [lan, setLan] = useState(false);
  const { busy, error: failed, run } = useAction();
  return (
    <section>
      <h2 className="mb-3">Allowed websites</h2>
      <Problem error={error} retry={reload} />
      {!data && !error && <Loading />}
      {data && !data.length && <p className="mb-4">None yet, so the browser can&rsquo;t open anything.</p>}
      <ul className="mb-6">
        {data?.map((s) => (
          <li
            key={s.id}
            className="flex flex-wrap items-center justify-between gap-2 border-t border-lavender-pale py-2"
          >
            <span className="break-all">
              {s.host}
              {s.port !== 443 && `:${s.port}`}
              {s.allow_private && <span className="text-lavender-ink"> (office network)</span>}
            </span>
            <Confirm
              small
              look="plain"
              ask="Remove?"
              yes="Remove"
              onYes={() =>
                void run("delete", async () => {
                  await del(`admin/sites/${s.id}`);
                  await reload();
                })
              }
            >
              Remove
            </Confirm>
          </li>
        ))}
      </ul>
      <form
        className="space-y-4"
        onSubmit={async (e) => {
          e.preventDefault();
          const ok = await run("add", async () => {
            await post("admin/sites", { host, port: +port, allow_private: lan });
            await reload();
          });
          if (ok) {
            setHost("");
            setPort("443");
            setLan(false);
          }
        }}
      >
        <Field label="Website" hint="One exact name. Subdomains need their own entry." error={failed?.fields.host}>
          {(p) => (
            <input
              {...p}
              className="field"
              required
              placeholder="app.example.com"
              autoCapitalize="none"
              value={host}
              onChange={(e) => setHost(e.target.value)}
            />
          )}
        </Field>
        <Field label="Port" error={failed?.fields.port}>
          {(p) => (
            <input
              {...p}
              className="field w-28!"
              type="number"
              min={1}
              max={65535}
              required
              value={port}
              onChange={(e) => setPort(e.target.value)}
            />
          )}
        </Field>
        <Switch
          label="On the office network"
          hint="Needed for addresses such as 192.168.1.20."
          checked={lan}
          onChange={(e) => setLan(e.target.checked)}
        />
        {failed && !failed.fields.host && !failed.fields.port && <Problem error={failed} />}
        <Button type="submit" busy={busy === "add"}>
          Allow website
        </Button>
      </form>
    </section>
  );
}

function Scripts() {
  const { data, error, reload } = useApi<Demo[]>("admin/demos");
  const [open, setOpen] = useState<Partial<Demo> | null>(null);
  const { busy, error: failed, run } = useAction();
  const set = (fields: Partial<Demo>) => setOpen((d) => ({ ...d, ...fields }));
  return (
    <section>
      <div className="mb-3 flex items-center justify-between gap-4">
        <h2>Demo scripts</h2>
        {!open && (
          <Button onClick={() => setOpen({ name: "", start_url: "https://", steps: EXAMPLE, is_active: true })}>
            Write a demo
          </Button>
        )}
      </div>
      <Problem error={error} retry={reload} />
      {!data && !error && <Loading />}
      {!open && data && !data.length && (
        <p>A demo is a list of steps the AI plays and explains. Someone asks for it by name in the meeting.</p>
      )}
      {!open && (
        <ul>
          {data?.map((d) => (
            <li
              key={d.id}
              className="flex flex-wrap items-center justify-between gap-3 border-t border-lavender-pale py-3"
            >
              <div className="min-w-0">
                <h3 dir="auto">{d.name}</h3>
                <p className="break-all text-lavender-ink">
                  {d.start_url}
                  {!d.is_active && " (switched off)"}
                </p>
              </div>
              <Button small onClick={() => setOpen(d)}>
                Edit
              </Button>
            </li>
          ))}
        </ul>
      )}
      {open && (
        <form
          className="space-y-5"
          onSubmit={(e) => {
            e.preventDefault();
            void run("save", async () => {
              const { id, ...fields } = open;
              await (id ? patch(`admin/demos/${id}`, fields) : post("admin/demos", fields));
              await reload();
              setOpen(null);
            });
          }}
        >
          <Field label="Name" hint="Say it like this: “CCP, run the login demo”." error={failed?.fields.name}>
            {(p) => (
              <input
                {...p}
                dir="auto"
                className="field"
                required
                maxLength={60}
                value={open.name ?? ""}
                onChange={(e) => set({ name: e.target.value })}
              />
            )}
          </Field>
          <Field label="First page" hint="Its website must be on the allowed list." error={failed?.fields.start_url}>
            {(p) => (
              <input
                {...p}
                className="field"
                type="url"
                required
                value={open.start_url ?? ""}
                onChange={(e) => set({ start_url: e.target.value })}
              />
            )}
          </Field>
          <Field
            label="Steps"
            hint="One step on each line: open, click, type, wait or say. Buying, sending and deleting always ask the host first."
            error={failed?.fields.steps}
          >
            {(p) => (
              <textarea
                {...p}
                className="field font-mono text-[0.9375rem]"
                rows={10}
                required
                spellCheck={false}
                value={open.steps ?? ""}
                onChange={(e) => set({ steps: e.target.value })}
              />
            )}
          </Field>
          <Switch
            label="Ready to use"
            checked={open.is_active ?? true}
            onChange={(e) => set({ is_active: e.target.checked })}
          />
          {failed && !Object.keys(failed.fields).length && <Problem error={failed} />}
          <div className="flex flex-wrap gap-3">
            <Button type="submit" look="main" busy={busy === "save"}>
              Save demo
            </Button>
            <Button onClick={() => setOpen(null)}>Cancel</Button>
            {open.id && (
              <Confirm
                look="plain"
                ask="Delete this demo?"
                yes="Delete demo"
                onYes={() =>
                  void run("delete", async () => {
                    await del(`admin/demos/${open.id}`);
                    await reload();
                    setOpen(null);
                  })
                }
              >
                Delete demo
              </Confirm>
            )}
          </div>
        </form>
      )}
    </section>
  );
}
