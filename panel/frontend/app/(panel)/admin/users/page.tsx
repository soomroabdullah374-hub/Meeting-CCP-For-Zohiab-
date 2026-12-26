"use client";

import { useState } from "react";
import { useMe } from "@/components/Shell";
import { Button, Confirm, CopyButton, Field, Loading, Notice, Page, Problem } from "@/components/ui";
import { del, patch, post } from "@/lib/api";
import { date } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { Me } from "@/lib/types";

type Invite = { id: number; email: string; role: string; expires_at: string; used_at: string | null; link?: string };

export default function Users() {
  const me = useMe();
  const users = useApi<Me[]>("admin/users");
  const invites = useApi<Invite[]>("admin/invites");
  const action = useAction();
  const add = useAction();
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("user");
  const [fresh, setFresh] = useState<Invite | null>(null);
  const update = (u: Me, fields: Partial<Me>) =>
    action.run(`user-${u.id}`, async () => {
      await patch(`admin/users/${u.id}`, fields);
      await users.reload();
    });
  const open = invites.data?.filter((i) => !i.used_at) ?? [];

  return (
    <Page title="Users">
      <div className="space-y-12">
        <section className="max-w-2xl">
          <h2 className="mb-3">Invite someone</h2>
          <form
            className="flex flex-wrap items-end gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              void add.run("invite", async () => {
                setFresh(await post<Invite>("admin/invites", { email, role }));
                setEmail("");
                await invites.reload();
              });
            }}
          >
            <Field label="Email" className="min-w-60 flex-1">
              {(p) => (
                <input
                  {...p}
                  type="email"
                  className="field"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              )}
            </Field>
            <Field label="Role">
              {(p) => (
                <select {...p} className="field" value={role} onChange={(e) => setRole(e.target.value)}>
                  <option value="user">User</option>
                  <option value="admin">Admin</option>
                </select>
              )}
            </Field>
            <Button type="submit" look="main" busy={add.busy === "invite"}>
              Create invite
            </Button>
          </form>
          <div className="mt-4 space-y-3">
            <Problem error={add.error} />
            {fresh?.link && (
              <Notice>
                <p className="mb-2">
                  Send this link to {fresh.email} yourself. It works once, until {date(fresh.expires_at)}, and is only
                  shown now.
                </p>
                <div className="flex gap-2">
                  <input
                    readOnly
                    aria-label="Invite link"
                    className="field min-w-0"
                    value={fresh.link}
                    onFocus={(e) => e.target.select()}
                  />
                  <CopyButton text={fresh.link} />
                </div>
              </Notice>
            )}
          </div>
          {open.length > 0 && (
            <ul className="mt-6">
              {open.map((i) => (
                <li
                  key={i.id}
                  className="flex flex-wrap items-center justify-between gap-3 border-t border-lavender-pale py-2"
                >
                  <span className="break-all">
                    {i.email}{" "}
                    <span className="text-lavender-ink">
                      {new Date(i.expires_at) < new Date() ? "invite expired" : `invited, until ${date(i.expires_at)}`}
                    </span>
                  </span>
                  <Button
                    small
                    look="plain"
                    onClick={() =>
                      action.run("invite", async () => {
                        await del(`admin/invites/${i.id}`);
                        if (fresh?.id === i.id) setFresh(null);
                        await invites.reload();
                      })
                    }
                  >
                    Take back
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </section>
        <section>
          <h2 className="mb-3">People with an account</h2>
          <Problem error={users.error ?? action.error} />
          {!users.data && !users.error && <Loading />}
          {users.data && (
            <div className="overflow-x-auto">
              <table className="table min-w-[44rem]">
                <thead>
                  <tr>
                    <th>Person</th>
                    <th>Role</th>
                    <th>Meeting minutes a month</th>
                    <th>Access</th>
                  </tr>
                </thead>
                <tbody>
                  {users.data.map((u) => (
                    <tr key={u.id} className={u.is_blocked ? "text-lavender-ink" : ""}>
                      <td>
                        <strong dir="auto">{u.name || u.email}</strong>
                        {u.name && <span className="block break-all">{u.email}</span>}
                      </td>
                      <td>
                        <select
                          aria-label={`Role of ${u.email}`}
                          className="field w-auto!"
                          disabled={u.id === me.id}
                          value={u.role}
                          onChange={(e) => update(u, { role: e.target.value as Me["role"] })}
                        >
                          <option value="user">User</option>
                          <option value="admin">Admin</option>
                        </select>
                      </td>
                      <td>
                        <Limit
                          key={u.monthly_minutes_limit ?? ""}
                          user={u}
                          save={(v) => update(u, { monthly_minutes_limit: v })}
                        />
                      </td>
                      <td>
                        {u.id === me.id ? (
                          "This is you"
                        ) : u.is_blocked ? (
                          <Button small onClick={() => update(u, { is_blocked: false })}>
                            Unblock
                          </Button>
                        ) : (
                          <Confirm
                            small
                            ask="Block and sign out?"
                            yes="Block"
                            onYes={() => void update(u, { is_blocked: true })}
                          >
                            Block
                          </Confirm>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </Page>
  );
}

function Limit({ user, save }: { user: Me; save: (v: number | null) => void }) {
  const before = user.monthly_minutes_limit?.toString() ?? "";
  const [value, setValue] = useState(before);
  return (
    <form
      className="flex gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        save(value === "" ? null : +value);
      }}
    >
      <input
        aria-label={`Monthly minutes for ${user.email}`}
        className="field w-32!"
        type="number"
        min={0}
        placeholder="No limit"
        value={value}
        onChange={(e) => setValue(e.target.value)}
      />
      {value !== before && (
        <Button type="submit" small>
          Save
        </Button>
      )}
    </form>
  );
}
