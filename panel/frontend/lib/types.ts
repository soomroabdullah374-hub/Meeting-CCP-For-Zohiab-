export type Me = {
  id: number;
  email: string;
  name: string;
  role: "admin" | "user";
  is_blocked: boolean;
  monthly_minutes_limit: number | null;
  created_at: string;
};

export type Ability = "speak" | "whiteboard" | "browser" | "notes";
export type Mode = "notes" | "brainstorm" | "whiteboard" | "showcase";
export type Status = "scheduled" | "starting" | "live" | "ended" | "failed";
export type AgentStatus = "off" | "starting" | "joined" | "lost" | "left" | "failed" | "removed";

export type Meeting = {
  id: number;
  title: string;
  agenda: string;
  agent: number;
  agent_name: string;
  host_name: string;
  abilities: Ability[];
  voice_mode: "dev" | "live";
  mode: Mode;
  status: Status;
  starts_at: string;
  started_at: string | null;
  ended_at: string | null;
  max_minutes: number;
  forecast_requests: number;
  summary: string;
  agent_status: AgentStatus;
  agent_seen_at: string | null;
  agent_error: string;
  agent_muted: boolean;
  listening_paused: boolean;
  budget_level: number;
  echo_dropped: number;
  invite_link: string;
  notes_waiting: boolean;
};

export type Participant = {
  id: number;
  name: string;
  is_guest: boolean;
  joined_at: string | null;
  left_at: string | null;
};

export type MeetingDetail = Meeting & {
  files: { id: number; name: string; readable: boolean }[];
  participants: Participant[];
  has_board: boolean;
};

export type Line = {
  id: number;
  uid: string;
  speaker: string;
  text: string;
  started_at: string;
  ended_at: string;
  is_agent: boolean;
  is_late: boolean;
};

export type NoteType = "decision" | "task" | "question" | "point";
export type Note = {
  id: number;
  uid: string;
  type: NoteType;
  text: string;
  owner_name: string;
  due_date: string | null;
  source_lines: string[];
  is_edited: boolean;
};

export type Forecast = {
  llm_requests: number;
  llm_left: number;
  stt_minutes: number;
  stt_left: number;
  ok: boolean;
  warnings: string[];
  free_tier: boolean;
  max_meeting_minutes?: number;
  voice_mode?: "dev" | "live";
};

export type Budget = {
  providers: {
    provider: string;
    role: string;
    level: number;
    day_left: number;
    requests_day: number;
    requests_limit: number;
    tokens_day: number;
    requests_minute: number;
    minute_limit: number;
  }[];
  stt: { used_minutes: number; limit_minutes: number };
  azure_tts: { used: number; limit: number };
  elevenlabs: { used: number; limit: number; reserve: boolean };
  free_tier: boolean;
  dev_cap: number;
  replay: { llm: boolean; stt: boolean; tts: boolean };
};

export type Variant = {
  id: number;
  agent: number;
  text: string;
  script: "urdu" | "latin";
  source: "admin" | "heard";
  approved: boolean;
  times_heard: number;
};

export type Agent = {
  id: number;
  name: string;
  character_prompt: string;
  language: string;
  voice_provider: "azure" | "elevenlabs";
  voice_id: string;
  talkativeness: number;
  humour: number;
  affiliation: "" | "owner" | "member";
  is_default: boolean;
  variants: Variant[];
};
