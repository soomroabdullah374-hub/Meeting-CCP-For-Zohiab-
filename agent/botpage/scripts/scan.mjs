/** CI check (section 6.1): the bot page must have no code for moderator actions. */
import { readdir, readFile } from "node:fs/promises";

// Names that exist only in lib-jitsi-meet, so any use in our bundle is a call to it.
const NAMES = [
  "kickParticipant", "muteParticipant", "grantOwner", "revokeOwner", "setAffiliation",
  "enableLobby", "disableLobby", "lobbyApproveAccess", "lobbyDenyAccess", "joinLobby",
  "avModerationApprove", "avModerationReject", "enableAVModeration", "disableAVModeration",
  "setStartMutedPolicy", "startRecording", "stopRecording", "createBreakoutRoom", "removeBreakoutRoom",
  "sendToParticipant", "setMembersOnly", "removeMembersOnly", "setRoomPassword", "endConference",
];
// Common words, checked only as calls on the conference in our own source.
const CALLS = /(?:conference|connection|Meet|user|participant)\??\.(?:lock|unlock|end|kick|mute|setSubject|dial)\s*\(|conference\s*\??\.?\[/;

const problems = [];
for (const file of (await readdir("dist")).filter((f) => f.endsWith(".js"))) {
  if (file === "lib-jitsi-meet.min.js" || file.endsWith(".worklet.js")) continue;
  const text = await readFile(`dist/${file}`, "utf8");
  for (const name of NAMES) if (text.includes(name)) problems.push(`dist/${file}: ${name}`);
}
for (const file of await readdir("src")) {
  const text = await readFile(`src/${file}`, "utf8");
  for (const [i, line] of text.split("\n").entries()) {
    if (CALLS.test(line) || NAMES.some((n) => line.includes(n))) problems.push(`src/${file}:${i + 1}: ${line.trim()}`);
  }
}
const calls = (await readFile("src/room.ts", "utf8")).match(/setMetadata\(/g)?.length;
if (calls !== 1) problems.push("setMetadata must be called in one place, which reports it to the audit log");
if (problems.length) {
  console.error("Forbidden calls in the bot page:\n" + problems.join("\n"));
  process.exit(1);
}
console.log("The bot page has no moderator calls.");
