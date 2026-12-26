"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Mark, Poster } from "@/components/Capsules";
import { Button, Field, Loading, Notice, Problem } from "@/components/ui";
import { forgetToken, get, post } from "@/lib/api";
import { useAction, useApi } from "@/lib/hooks";
import { safeNext } from "@/lib/format";

type Config = { csrf: string; google_client_id: string; dev_login: boolean };
type Google = {
  accounts: {
    id: {
      initialize: (o: { client_id: string; callback: (r: { credential: string }) => void }) => void;
      renderButton: (el: HTMLElement, o: Record<string, string | number>) => void;
    };
  };
};

export default function Login() {
  const { data: config, error: failed, reload } = useApi<Config>("auth/config");
  const { busy, error, run } = useAction();
  const [invite, setInvite] = useState("");
  const [email, setEmail] = useState("");
  const google = useRef<HTMLDivElement>(null);
  const [googleFailed, setGoogleFailed] = useState(false);

  useEffect(() => {
    document.title = "Sign in | CCP meetings";
    setInvite(new URLSearchParams(location.search).get("invite") ?? "");
    get("me").then(enter, () => {});
  }, []);

  const signIn = useCallback(
    (path: string, body: object) =>
      run("sign-in", async () => {
        const token = new URLSearchParams(location.search).get("invite") ?? "";
        await post(path, { ...body, invite: token });
        forgetToken();
        enter();
      }),
    [run],
  );

  useEffect(() => {
    if (!config?.google_client_id || !google.current) return;
    const spot = google.current;
    const script = document.createElement("script");
    script.src = "https://accounts.google.com/gsi/client";
    script.async = true;
    script.onerror = () => setGoogleFailed(true);
    script.onload = () => {
      const { id } = (window as unknown as { google: Google }).google.accounts;
      id.initialize({
        client_id: config.google_client_id,
        callback: ({ credential }) => void signIn("auth/google", { credential }),
      });
      id.renderButton(spot, { theme: "outline", size: "large", shape: "pill", text: "signin_with", width: 280 });
    };
    document.head.append(script);
    return () => script.remove();
  }, [config, signIn]);

  return (
    <main className="grid min-h-dvh lg:grid-cols-2">
      <div className="h-[38dvh] lg:h-auto">
        <Poster />
      </div>
      <div className="flex items-center px-6 py-10 sm:px-12 lg:px-20">
        <div className="w-full max-w-md">
          <p className="mb-8 flex items-center gap-3 font-display text-xl font-semibold">
            <Mark size={34} /> CCP
          </p>
          <h1>Meet with a teammate who takes the notes</h1>
          <p className="mt-3 mb-8 text-lg">
            CCP is an AI that joins your call, talks in Urdu, draws on the whiteboard and writes down what you decide.
          </p>
          {invite && (
            <div className="mb-6">
              <Notice>You have an invite. Sign in with the email address it was sent to.</Notice>
            </div>
          )}
          <Problem error={failed} retry={reload} />
          {!config && !failed && <Loading />}
          {config && (
            <div className="space-y-6">
              {config.google_client_id && <div ref={google} className="min-h-11" />}
              {googleFailed && (
                <Notice kind="error">Google sign-in could not load. Check your connection and reload.</Notice>
              )}
              {config.dev_login && (
                <form
                  className="space-y-4"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void signIn("auth/dev-email", { email });
                  }}
                >
                  <Field label="Email" hint="Test login without a password. It only exists while CCP_ENV is dev.">
                    {(p) => (
                      <input
                        {...p}
                        className="field"
                        type="email"
                        required
                        autoComplete="email"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                      />
                    )}
                  </Field>
                  <Button type="submit" look="main" busy={busy === "sign-in"}>
                    Sign in
                  </Button>
                </form>
              )}
              {!config.google_client_id && !config.dev_login && (
                <Notice kind="warn">
                  Sign-in is not set up yet. Add GOOGLE_CLIENT_ID to the server&rsquo;s .env file.
                </Notice>
              )}
              <Problem error={error} />
              <p className="text-lavender-ink">New here? An admin has to invite you first.</p>
            </div>
          )}
        </div>
      </div>
    </main>
  );
}

function enter() {
  location.replace(safeNext(new URLSearchParams(location.search).get("next")));
}
