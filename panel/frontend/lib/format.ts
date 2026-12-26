const time = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
const day = new Intl.DateTimeFormat(undefined, { weekday: "short", day: "numeric", month: "short" });

const at = (value: string | Date) => (typeof value === "string" ? new Date(value) : value);

export const clock = (value: string | Date) => time.format(at(value));
export const date = (value: string | Date) => day.format(at(value));

export function dayName(value: string | Date, now = new Date()): string {
  const start = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((start(at(value)) - start(now)) / 86_400_000);
  return days === 0 ? "Today" : days === 1 ? "Tomorrow" : days === -1 ? "Yesterday" : date(value);
}

export const when = (value: string) => `${dayName(value)}, ${clock(value)}`;

export function minutes(from: string | null, to: string | null, now = new Date()): number {
  if (!from) return 0;
  return Math.max(0, Math.round(((to ? at(to) : now).getTime() - at(from).getTime()) / 60_000));
}

export const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

/** The same moment inside a sentence: "it starts today, 14:30". */
export const whenInline = (value: string) =>
  when(value).replace(/^(Today|Tomorrow|Yesterday)/, (day) => day.toLowerCase());

export const count = (value: number) => Math.round(value).toLocaleString();

/** For <input type="datetime-local">, which wants local time without a zone. */
export function localInput(value: Date): string {
  return new Date(value.getTime() - value.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

/** How full a budget is, from 0 to 1. A limit of 0 means that no limit is set. */
export const share = (used: number, limit: number) => (limit > 0 ? Math.min(1, Math.max(0, used / limit)) : 0);

/** Settings names are written for .env. Say them the way a person would. */
export function settingLabel(name: string): string {
  const keep = new Set(["LLM", "STT", "TTS", "API", "VAD", "ID"]);
  const words: Record<string, string> = {
    GEMINI: "Gemini",
    GROQ: "Groq",
    AZURE: "Azure",
    ELEVENLABS: "ElevenLabs",
    RPM: "requests a minute",
    RPD: "requests a day",
    TPM: "tokens a minute",
    TPD: "tokens a day",
    MS: "(ms)",
    S: "(seconds)",
    DB: "(dB)",
    MIN: "(minutes)",
    PCT: "(%)",
    PAYG: "pay as you go",
  };
  const parts = name.split("_");
  const text = parts
    .map((p, i) => {
      if (p === "MIN" && i < parts.length - 1) return "minimum";
      return words[p] ?? (keep.has(p) ? p : p.toLowerCase());
    })
    .join(" ");
  return text[0].toUpperCase() + text.slice(1);
}

/** Where to go after signing in. Only pages of this panel, never another site. */
export function safeNext(value: string | null): string {
  return value && /^\/(?![/\\])[^\\]*$/.test(value) ? value : "/";
}
