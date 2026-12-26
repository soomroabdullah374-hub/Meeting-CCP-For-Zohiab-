import type { Budget } from "@/lib/types";
import { Gauge } from "./Capsules";
import { Notice } from "./ui";

const NAMES: Record<string, string> = { gemini: "Gemini", groq: "Groq" };
const LEVELS = ["Working normally", "Saving: fewer note updates", "Low: short answers", "Used up: prepared lines only"];

export function Budgets({ budget }: { budget: Budget }) {
  const replay = [
    budget.replay.llm && "AI answers",
    budget.replay.stt && "speech recognition",
    budget.replay.tts && "voices",
  ].filter(Boolean);
  return (
    <section>
      <h2 className="mb-3">What is left</h2>
      {replay.length > 0 && (
        <div className="mb-6">
          <Notice>
            Test mode is on for {new Intl.ListFormat("en").format(replay as string[])}: recordings are used, no provider
            is called and nothing costs money.
          </Notice>
        </div>
      )}
      <div className="grid gap-8 sm:grid-cols-2 xl:grid-cols-3">
        {budget.providers.map((p) => (
          <Gauge
            key={p.provider}
            name={`${NAMES[p.provider] ?? p.provider} today`}
            used={p.requests_day}
            limit={p.requests_limit}
            unit="requests"
            note={`${p.role === "main" ? "Main AI" : "Backup AI"}. ${LEVELS[p.level] ?? LEVELS[3]}.`}
          />
        ))}
        <Gauge
          name="Listening this month"
          used={budget.stt.used_minutes}
          limit={budget.stt.limit_minutes}
          unit="minutes"
        />
        <Gauge
          name="Azure voice this month"
          used={budget.azure_tts.used}
          limit={budget.azure_tts.limit}
          unit="characters"
        />
        <Gauge
          name="ElevenLabs this month"
          used={budget.elevenlabs.used}
          limit={budget.elevenlabs.limit}
          unit="credits"
          note={budget.elevenlabs.reserve ? "Down to the reserve. New meetings use Azure." : undefined}
        />
      </div>
    </section>
  );
}
