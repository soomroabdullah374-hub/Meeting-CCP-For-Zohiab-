import type { Line, MeetingDetail, Note, Participant } from "./types.ts";

export type LiveState = { meeting: MeetingDetail | null; lines: Line[]; notes: Note[]; error: string };
export type LiveEvent = { type: string; data: any };

function upsert<T extends { id: number }>(list: T[], item: T): T[] {
  const at = list.findIndex((x) => x.id === item.id);
  return at < 0 ? [...list, item] : list.map((x, i) => (i === at ? item : x));
}

/** One message from /ws/meetings/{id}. Messages may repeat, so every case can run twice. */
export function applyEvent(state: LiveState, { type, data }: LiveEvent): LiveState {
  const change = (fields: Partial<MeetingDetail>) =>
    state.meeting ? { ...state, meeting: { ...state.meeting, ...fields } } : state;
  switch (type) {
    case "transcript.line":
      return { ...state, lines: upsert(state.lines, data as Line) };
    case "transcript.deleted":
      return { ...state, lines: [] };
    case "note.saved":
      return {
        ...state,
        notes: data.text ? upsert(state.notes, data as Note) : state.notes.filter((n) => n.id !== data.id),
      };
    case "summary.saved":
      return change({ summary: data.text });
    case "budget.level":
      return change({ budget_level: data.level });
    case "participant":
      return change({ participants: upsert(state.meeting?.participants ?? [], data as Participant) });
    case "agent.status":
    case "meeting":
    case "mode.changed":
    case "board.saved":
      return change(data);
    case "error":
      return { ...state, error: data.message };
    default:
      return state;
  }
}

export type LineGroup = { key: number; speaker: string; is_agent: boolean; at: string; lines: Line[] };

export function groupLines(lines: Line[]): LineGroup[] {
  const groups: LineGroup[] = [];
  for (const line of lines) {
    const last = groups.at(-1);
    if (last && last.speaker === line.speaker && last.is_agent === line.is_agent) last.lines.push(line);
    else
      groups.push({ key: line.id, speaker: line.speaker, is_agent: line.is_agent, at: line.started_at, lines: [line] });
  }
  return groups;
}
