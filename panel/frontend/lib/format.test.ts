import assert from "node:assert/strict";
import test from "node:test";
import { dayName, localInput, minutes, safeNext, settingLabel, share } from "./format.ts";
import { readError } from "./api.ts";
import type { Note } from "./types.ts";
import { applyEvent, groupLines, type LiveState } from "./live.ts";

test("days near today have names", () => {
  const now = new Date(2026, 11, 26, 23, 30);
  assert.equal(dayName(new Date(2026, 11, 26, 1), now), "Today");
  assert.equal(dayName(new Date(2026, 11, 27, 0, 5), now), "Tomorrow");
  assert.equal(dayName(new Date(2026, 11, 25, 23), now), "Yesterday");
});

test("a meeting that has not started has lasted no time", () => {
  assert.equal(minutes(null, null), 0);
  assert.equal(minutes("2026-12-26T10:00:00Z", "2026-12-26T10:45:20Z"), 45);
});

test("the date field gets local time", () => {
  assert.equal(localInput(new Date(2026, 0, 5, 9, 7)), "2026-01-05T09:07");
});

test("a budget share never leaves 0 to 1", () => {
  assert.equal(share(50, 100), 0.5);
  assert.equal(share(500, 100), 1);
  assert.equal(share(5, 0), 0);
});

test("settings read like words", () => {
  assert.equal(settingLabel("GEMINI_RPD"), "Gemini requests a day");
  assert.equal(settingLabel("NOTES_INTERVAL_MIN"), "Notes interval (minutes)");
  assert.equal(settingLabel("VAD_MIN_DB"), "VAD minimum (dB)");
});

test("server errors keep their field and message", () => {
  const error = readError(400, { email: ["This person already has an account."] });
  assert.equal(error.fields.email, "This person already has an account.");
  assert.equal(error.message, error.fields.email);
  assert.equal(readError(403, { detail: "No." }).message, "No.");
  assert.equal(readError(400, ["The meeting is not live."]).message, "The meeting is not live.");
  assert.match(readError(500, null).message, /server/);
});

const line = (id: number, speaker: string, is_agent = false) => ({
  id,
  uid: String(id),
  speaker,
  is_agent,
  text: "x",
  started_at: "",
  ended_at: "",
  is_late: false,
});
const note = (id: number, text: string): Note => ({
  id,
  uid: String(id),
  text,
  type: "task",
  owner_name: "",
  due_date: null,
  source_lines: [],
  is_edited: false,
});
const empty: LiveState = { meeting: null, lines: [], notes: [], error: "" };

test("the same line or note arriving twice is shown once", () => {
  let state = applyEvent(empty, { type: "transcript.line", data: line(1, "A") });
  state = applyEvent(state, { type: "transcript.line", data: line(1, "A") });
  state = applyEvent(state, { type: "note.saved", data: note(1, "a") });
  state = applyEvent(state, { type: "note.saved", data: note(1, "b") });
  assert.equal(state.lines.length, 1);
  assert.deepEqual(
    state.notes.map((n) => n.text),
    ["b"],
  );
});

test("a note emptied by a person disappears, and a deleted transcript is gone", () => {
  let state = applyEvent(
    { ...empty, notes: [note(1, "a")], lines: [line(1, "A")] },
    { type: "note.saved", data: note(1, "") },
  );
  state = applyEvent(state, { type: "transcript.deleted", data: {} });
  assert.equal(state.notes.length + state.lines.length, 0);
});

test("lines in a row by one speaker form one group", () => {
  const groups = groupLines([line(1, "A"), line(2, "A"), line(3, "CCP", true), line(4, "A")]);
  assert.deepEqual(
    groups.map((g) => g.lines.length),
    [2, 1, 1],
  );
});

test("signing in never leads to another site", () => {
  assert.equal(safeNext("/meetings/4"), "/meetings/4");
  for (const bad of [null, "", "//evil.test", "/\\evil.test", "https://evil.test", "javascript:alert(1)"])
    assert.equal(safeNext(bad), "/");
});
