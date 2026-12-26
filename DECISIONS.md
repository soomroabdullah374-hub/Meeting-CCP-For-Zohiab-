# Decisions and findings

What differs from `CCP_PLAN.md`, what was checked, and what is still open. Newest facts win over the plan.

## Changes the owner asked for

- **Next.js instead of Vue 3 and TailAdmin** for the panel. The backend stays Django with Channels.
- **Colours** from the owner's palette: plum `#474150`, mint `#F5FFF4`, lavender `#9C99B8`, amber `#FFB800`. Amber marks the main action, live meetings and low budgets, and nothing else.
- **Database later**: one `DATABASE_URL`. Empty means SQLite.
- **API keys last**: all milestones were built together in replay mode, instead of stopping after each one. The M0 checks that need keys or real people are therefore still open (see the end).

## Choices made while building

**Panel**
- Google login uses the ID token from Google's button, so the client secret is not used.
- A first sign-in needs both the invite link and the invited email address. CCP sends no email; an admin passes the link on.
- `pause_listening` was added to live control, next to mute.
- The budget day follows Pacific time, because Google resets its quotas then (`BUDGET_DAY_TZ`).
- The Content Security Policy is on the bot page, as the plan says. The panel sends the usual protective headers but no such policy yet.

**Jitsi**
- The images are on ghcr.io. The web container listens on port 8000, and the config folders belong to user 1000.
- `XMPP_MODULES=presence_identity` is on. Without it nobody sees the signed identities, and the agent can't tell who the host is.
- The TURN names in the pinned release are `TURN_HOST`, `TURN_PORT`, `TURNS_HOST`, `TURNS_PORT`, `TURN_TRANSPORT` and `TURN_CREDENTIALS`.
- After a crash, the agent's old copy stays in the participant list for up to about a minute. Removing it needs a kick, which the agent is not allowed to do.

**Agent**
- A small LLM client of our own and the budget broker replace Pipecat's `LLMSwitcher`, because the ladder must decide before each call.
- One TTS service chooses the provider for each sentence, so a switch never happens inside one.
- Azure listening uses the SDK directly: Pipecat's service drops the offsets that tell whose words they were.
- Listening minutes are counted from the audio sent, gaps included.
- When several people talk, the queue gives no early text. A new speaker who says the name waits for a natural pause of the current speaker (turns of 3 s or more). Someone the agent is already talking with goes first, in under 1 s.
- Only the host can confirm a risky action.
- The ready-made Urdu lines avoid gendered verbs, because the voice is not chosen yet.
- With **Speak** off, or with no budget, the same agent runs and only takes notes.

**Containers**
- The agent gets its token and settings through its environment and removes them from there at once.
- The runner runs as root, because it needs the Docker socket. It has no capabilities and a read-only disk, and accepts only start and stop.
- Chromium runs without its own sandbox inside the showcase container. The container and the egress proxy are the wall.
- `SHOWCASE_MODE=same-container` works but isolates less.
- *On the office network* for an allowed site means private LAN addresses only, never this computer or cloud metadata.

**Bot page**
- lib-jitsi-meet v2255 is loaded as its own file. The scan for moderator calls covers our code and leaves the library out.
- mermaid-to-excalidraw 3.6.0 is used as planned, with `pele` for its layout.

**Edge VPS**
- `meet.<domain>` is also the TURN name, so one certificate is enough.
- Port 80 stays closed. Let's Encrypt checks port 443.
- coturn relays to our own media port and refuses every other address.
- Docker's firewall rules are switched off on the VPS. The containers use the host network, and `nftables.conf` decides.
- The laptop makes its own WireGuard key, so the VPS never holds it.

## Names the plan marked unverified

| Item | Result |
| --- | --- |
| Pipecat 1.19.0 worker classes | Exist. Workers are added with `add_workers`, then `runner.run()` |
| Whiteboard metadata `{ collabDetails: { roomId, roomKey }, collabServerUrl }` | Works in a live meeting |
| TURN variables | See above |
| Azure F0 allows one stream | Not tested. The code keeps to one |
| `eleven_v4_turbo` in Urdu | Not tested |
| LLM model ID | Not chosen. `make check-keys` lists what the key offers |

## What was tested, 26 December 2026

In replay mode on a cloud machine, not on the laptop:

- **Live meeting**: the agent joined in about 3 s, greeted, transcribed, woke on its name, drew a flow with Urdu text that showed in Jitsi, wrote notes and a summary, and left.
- **Browser demo**: a script played in the shared screen, "Buy now" waited for the host's yes, and a link to an internal address was blocked and logged.
- **Crash**: a killed agent came back in a few seconds with the same board and transcript.
- **Live control from the panel**: join, say a line, mute, unmute, stop and resume listening, change mode, remove, end.
- **Panel**: every page on a computer and a phone size, without errors.
- **Database**: the panel's tests pass on SQLite and PostgreSQL 17.
- **Edge**: firewall, media forwarding and TURN over TCP and TLS in simulated networks.

The Jitsi used there was `stable-11031`, because the pinned `stable-11509-2` images could not be downloaded on that machine.

## Still open

Needs keys:
- Real listening, answers, voices and their speed (under 2 s to answer, 300 ms and 800 ms for interruptions)
- The voice, listening (CER) and one-stream tests of M0

Needs people or the laptop:
- The name test with three speakers, the echo test with real loudspeakers, CPU and memory
- The pinned Jitsi release, Google sign-in, the `CADDY_TLS=dns` certificate
- A real VPS and a guest on mobile data
- A full 60-minute meeting

Questions for the owner:
- The agent's name. "CCP" is a placeholder and is hard to recognise in speech
- The laptop's memory and system, the domain and its DNS provider, and the VPS
