"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { forgetToken, get, post, type ApiError } from "@/lib/api";
import type { Me } from "@/lib/types";
import { Mark } from "./Capsules";
import { Loading, Problem } from "./ui";

const MeContext = createContext<Me | null>(null);
export const useMe = () => useContext(MeContext)!;

const MINE = [
  ["/", "My meetings"],
  ["/new", "New meeting"],
];
const ADMIN = [
  ["/admin", "Dashboard"],
  ["/admin/live", "Live control"],
  ["/admin/meetings", "All meetings"],
  ["/admin/agents", "Agents"],
  ["/admin/demos", "Browser demos"],
  ["/admin/users", "Users"],
  ["/admin/usage", "Usage"],
  ["/admin/settings", "Settings"],
  ["/admin/audit", "Audit log"],
];

function Links({ items, path, close }: { items: string[][]; path: string; close: () => void }) {
  return (
    <ul>
      {items.map(([href, name]) => {
        const here = path === href;
        return (
          <li key={href}>
            <Link
              href={href}
              onClick={close}
              aria-current={here ? "page" : undefined}
              className={`-mx-4 my-0.5 block rounded-full px-4 py-2 ${here ? "bg-mint font-semibold text-plum-deep" : "text-mint hover:bg-plum-soft"}`}
            >
              {name}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [open, setOpen] = useState(false);
  const router = useRouter();
  const path = usePathname();

  useEffect(() => {
    get<Me>("me").then(setMe, (e: ApiError) => {
      if (e.status === 401 || e.status === 403)
        router.replace(path === "/" ? "/login" : `/login?next=${encodeURIComponent(path)}`);
      else setError(e);
    });
    // Once for each visit. Changing pages does not sign anyone out.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!me)
    return (
      <main className="mx-auto max-w-xl p-8">
        {error ? <Problem error={error} retry={() => location.reload()} /> : <Loading />}
      </main>
    );

  const admin = me.role === "admin";
  return (
    <MeContext value={me}>
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-10 focus:bg-amber focus:p-3">
        Skip to the page
      </a>
      <div className="min-h-dvh lg:grid lg:grid-cols-[15.5rem_minmax(0,1fr)]">
        <div className="bg-plum text-mint">
          <div className="lg:sticky lg:top-0 lg:max-h-dvh lg:overflow-y-auto">
            <div className="flex items-center justify-between px-5 py-4 lg:block lg:px-8 lg:pt-8">
              <Link href="/" className="flex items-center gap-3 font-display text-xl font-semibold">
                <span className="rounded-xl bg-lavender-ink p-1.5">
                  <Mark />
                </span>
                CCP
              </Link>
              <button
                type="button"
                className="rounded-full bg-plum-soft px-4 py-2 font-semibold lg:hidden"
                aria-expanded={open}
                aria-controls="menu"
                onClick={() => setOpen(!open)}
              >
                Menu
              </button>
            </div>
            <nav
              id="menu"
              aria-label="Main"
              className={`${open ? "block" : "hidden"} px-9 pb-6 lg:block lg:pt-6 lg:pl-12 lg:pr-9`}
            >
              <Links items={MINE} path={path} close={() => setOpen(false)} />
              {admin && (
                <div className="mt-6 border-t border-plum-soft pt-6">
                  <Links items={ADMIN} path={path} close={() => setOpen(false)} />
                </div>
              )}
              <div className="mt-6 border-t border-plum-soft pt-6">
                <p className="truncate" title={me.email}>
                  {me.name || me.email}
                </p>
                <button
                  type="button"
                  className="mt-1 underline decoration-lavender underline-offset-4"
                  onClick={async () => {
                    await post("auth/logout").catch(() => {});
                    forgetToken();
                    location.href = "/login";
                  }}
                >
                  Sign out
                </button>
              </div>
            </nav>
          </div>
        </div>
        <main id="main" tabIndex={-1} className="min-w-0 px-5 py-8 outline-none sm:px-8 lg:px-12 lg:py-10">
          <div className="mx-auto max-w-6xl">
            {path.startsWith("/admin") && !admin ? <p>Only an admin can open this page.</p> : children}
          </div>
        </main>
      </div>
    </MeContext>
  );
}
