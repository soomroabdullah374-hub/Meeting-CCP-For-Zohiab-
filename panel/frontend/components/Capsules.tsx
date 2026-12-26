const COLORS = ["var(--color-plum)", "var(--color-mint)", "var(--color-lavender)", "var(--color-amber)"];

/** The mark: four voices in one room. */
export function Mark({ size = 28 }: { size?: number }) {
  const tops = [10, 0, 18, 6];
  return (
    <span aria-hidden className="flex flex-none" style={{ height: size, fontSize: size / 6 }}>
      {COLORS.map((color, i) => (
        <span
          key={color}
          className="capsule block"
          style={{
            background: color,
            width: size * 0.34,
            height: size * 0.78,
            marginLeft: i ? -size * 0.09 : 0,
            marginTop: (size * tops[i]) / 100,
          }}
        />
      ))}
    </span>
  );
}

/** The poster on the login and invite pages. */
export function Poster() {
  const place = [
    ["8%", "22%"],
    ["27%", "6%"],
    ["46%", "26%"],
    ["65%", "12%"],
  ];
  return (
    <div aria-hidden className="relative h-full w-full overflow-hidden bg-lavender-pale">
      {COLORS.map((color, i) => (
        <span
          key={color}
          className="capsule absolute block w-[27%]"
          style={{ background: color, left: place[i][0], top: place[i][1], height: "66%", fontSize: "1.6rem" }}
        />
      ))}
    </div>
  );
}

export type Presence = "away" | "coming" | "here" | "muted" | "lost";

/** The agent, drawn as the same four capsules. They move once each time it says something. */
export function AgentPresence({ state, said }: { state: Presence; said: number }) {
  const heights = state === "here" ? [58, 92, 74, 100] : state === "muted" ? [30, 30, 30, 30] : [46, 62, 52, 66];
  const faded = state === "away" || state === "lost";
  return (
    <span aria-hidden className="flex h-20 w-24 flex-none items-center" style={{ fontSize: 9 }}>
      {["var(--color-plum-soft)", ...COLORS.slice(1)].map((color, i) => (
        <span
          key={`${color}${state === "here" ? said : ""}`}
          className={`capsule block w-8 ${i ? "-ml-2" : ""} ${state === "here" && said ? "capsule-heard" : ""} ${state === "coming" ? "capsule-waiting" : ""}`}
          style={{
            background: color,
            height: `${heights[i]}%`,
            opacity: faded ? 0.35 : 1,
            animationDelay: `${i * 0.09}s`,
            transition: "height .3s",
          }}
        />
      ))}
    </span>
  );
}

/** A budget as a capsule that fills up. Amber once little is left. */
export function Gauge({
  name,
  used,
  limit,
  unit,
  note,
}: {
  name: string;
  used: number;
  limit: number;
  unit: string;
  note?: string;
}) {
  const left = Math.max(0, limit - used);
  const rest = limit > 0 ? left / limit : 1;
  const low = rest <= 0.3;
  const nice = (n: number) => Math.round(n).toLocaleString();
  return (
    <div className="flex items-end gap-4">
      <div
        role="meter"
        aria-label={`${name}: how much is left`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(rest * 100)}
        className="relative h-40 w-14 flex-none overflow-hidden rounded-full bg-lavender-pale"
      >
        <span
          className={`absolute inset-x-0 bottom-0 block ${low ? "bg-amber" : "bg-plum"}`}
          style={{ height: `${rest && Math.max(rest * 100, 4)}%` }}
        />
      </div>
      <div className="min-w-0 pb-2">
        <h3>{name}</h3>
        <p className="font-display text-2xl font-semibold tabular-nums">{limit > 0 ? nice(left) : nice(used)}</p>
        <p className="text-lavender-ink">
          {limit > 0 ? `${unit} left of ${nice(limit)}` : `${unit} used, no limit set`}
        </p>
        {note && <p className="mt-1">{note}</p>}
      </div>
    </div>
  );
}
