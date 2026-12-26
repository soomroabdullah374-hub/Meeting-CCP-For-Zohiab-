"use client";

import { useEffect, useId, useRef, useState, type ComponentProps, type ReactNode } from "react";
import type { ApiError } from "@/lib/api";

type ButtonProps = ComponentProps<"button"> & {
  look?: "main" | "quiet" | "plain" | "alarm";
  small?: boolean;
  busy?: boolean;
};

export function Button({ look = "quiet", small, busy, className = "", children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      type="button"
      {...rest}
      disabled={disabled || busy}
      aria-busy={busy}
      className={`button ${look === "quiet" ? "" : `button-${look}`} ${small ? "button-small" : ""} ${className}`}
    >
      {children}
    </button>
  );
}

/** Asks once more in place, so a slip can't delete anything. */
export function Confirm({
  ask,
  yes,
  onYes,
  children,
  ...rest
}: ButtonProps & { ask: string; yes: string; onYes: () => void }) {
  const [open, setOpen] = useState(false);
  if (!open)
    return (
      <Button {...rest} onClick={() => setOpen(true)}>
        {children}
      </Button>
    );
  return (
    <span role="group" aria-label={ask} className="inline-flex flex-wrap items-center gap-2">
      <span>{ask}</span>
      <Button
        look="alarm"
        small
        autoFocus
        onClick={() => {
          setOpen(false);
          onYes();
        }}
      >
        {yes}
      </Button>
      <Button small look="plain" onClick={() => setOpen(false)}>
        Keep
      </Button>
    </span>
  );
}

export function Field({
  label,
  hint,
  error,
  children,
  className = "",
}: {
  label: string;
  hint?: ReactNode;
  error?: string;
  className?: string;
  children: (props: { id: string; "aria-invalid"?: boolean; "aria-describedby"?: string }) => ReactNode;
}) {
  const id = useId();
  const about = hint || error ? `${id}-about` : undefined;
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-1.5 block font-semibold">
        {label}
      </label>
      {children({ id, "aria-invalid": error ? true : undefined, "aria-describedby": about })}
      {about && (
        <p id={about} className={`mt-1.5 text-[0.9375rem] ${error ? "text-alarm" : "text-lavender-ink"}`}>
          {error || hint}
        </p>
      )}
    </div>
  );
}

export function Switch({
  label,
  hint,
  ...rest
}: { label: string; hint?: ReactNode } & Omit<ComponentProps<"input">, "type" | "className">) {
  const id = useId();
  return (
    <div className="flex items-start gap-4 py-2">
      <input
        id={id}
        type="checkbox"
        role="switch"
        className="switch mt-0.5"
        aria-describedby={hint ? `${id}-h` : undefined}
        {...rest}
      />
      <div>
        <label htmlFor={id} className="block font-semibold">
          {label}
        </label>
        {hint && (
          <p id={`${id}-h`} className="text-[0.9375rem] text-lavender-ink">
            {hint}
          </p>
        )}
      </div>
    </div>
  );
}

export function Notice({
  kind = "info",
  children,
  onClose,
}: {
  kind?: "info" | "warn" | "error";
  children: ReactNode;
  onClose?: () => void;
}) {
  const color = { info: "bg-lavender-pale", warn: "bg-amber-pale", error: "bg-alarm-pale text-alarm" }[kind];
  return (
    <div
      role={kind === "error" ? "alert" : "status"}
      className={`flex items-start gap-3 rounded-xl px-4 py-3 ${color}`}
    >
      <div className="min-w-0 flex-1">{children}</div>
      {onClose && (
        <button type="button" onClick={onClose} className="font-semibold underline underline-offset-4">
          Close
        </button>
      )}
    </div>
  );
}

export function Problem({ error, retry }: { error: ApiError | null; retry?: () => void }) {
  if (!error) return null;
  return (
    <Notice kind="error">
      {error.message}{" "}
      {retry && (
        <button type="button" onClick={retry} className="font-semibold underline underline-offset-4">
          Try again
        </button>
      )}
    </Notice>
  );
}

export function Loading({ what = "Loading" }: { what?: string }) {
  // Only after a moment: most loads finish before anyone would read this.
  const [show, setShow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setShow(true), 400);
    return () => clearTimeout(timer);
  }, []);
  return (
    <p role="status" className="py-10 text-lavender-ink">
      {show ? `${what}…` : ""}
    </p>
  );
}

export function CopyButton({ text, children = "Copy link" }: { text: string; children?: ReactNode }) {
  const [state, setState] = useState<"" | "done" | "failed">("");
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  return (
    <Button
      small
      onClick={async () => {
        const ok = await navigator.clipboard.writeText(text).then(
          () => true,
          () => false,
        );
        setState(ok ? "done" : "failed");
        timer.current = setTimeout(() => setState(""), 2500);
      }}
    >
      <span aria-live="polite">
        {state === "done" ? "Copied" : state === "failed" ? "Select it and copy" : children}
      </span>
    </Button>
  );
}

export function Page({
  title,
  intro,
  action,
  children,
}: {
  title: string;
  intro?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
}) {
  useEffect(() => {
    document.title = `${title} | CCP meetings`;
  }, [title]);
  return (
    <>
      <header className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1>{title}</h1>
          {intro && <p className="mt-2 max-w-[65ch]">{intro}</p>}
        </div>
        {action}
      </header>
      {children}
    </>
  );
}
