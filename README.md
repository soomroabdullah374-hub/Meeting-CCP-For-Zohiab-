# CCP

Meetings on your own computer, with an AI teammate that speaks Urdu. It joins your Jitsi call, answers when someone says its name, draws on the shared whiteboard, runs brainstorms, shows websites and writes the notes.

- The design is in `CCP_PLAN.md`. What changed while building it, and why, is in `DECISIONS.md`.
- Panel: Next.js in `panel/frontend`, Django in `panel/backend`.
- Agent: Python and Pipecat in `agent`, with its Jitsi client in `agent/botpage`.

## What you need

- A computer with about 4 free CPU cores and 8 GB of free memory. These are the plan's estimates and have not been measured on a laptop.
- Docker with Compose, `make`, `curl` and `openssl`. On Windows, use WSL2 with Docker Desktop and run everything inside WSL.
- A fixed address for this computer on the Wi-Fi (a DHCP reservation in the router).

You need no API keys to start. Without them CCP runs in replay mode: recorded lines take the place of the speech service and the AI, and a quiet tone takes the place of the voice.

## Start it

1. Create the settings. This makes fresh secrets and never touches an existing `.env`.

   ```bash
   make env
   ```

   Without a domain it uses a name such as `192-168-1-20.sslip.io`, which points to your computer. With a domain, use `make env HOST=lan.example.com LAN_IP=192.168.1.20`.

2. Open `.env` and put your email address in `ADMIN_EMAILS`.

3. Get and start Jitsi, build CCP, and start it. The first build takes a while.

   ```bash
   make jitsi
   ```

   ```bash
   make build
   ```

   ```bash
   make up
   ```

4. Open `PANEL_URL` from `.env`, for example `https://192-168-1-20.sslip.io:9443`. The certificate is your own, so the browser warns once on this address and once on the one with port 8443. Accept both.

5. Sign in with the address from step 2. While `CCP_ENV=dev`, this test login needs no password, so anyone on the Wi-Fi can use it. Set up Google sign-in and `CCP_ENV=prod` before real use.

6. Create a meeting and press **Start and join**. The agent arrives a few seconds later.

## Your own database

CCP keeps its data in SQLite until you give it something else. For PostgreSQL, set one line in `.env` and run `make up` again. The tables are created on start.

```
DATABASE_URL=postgres://user:password@host:5432/name
```

Data that is already in SQLite is not moved. Set this before you start using CCP for real.

Keep a copy of `FIELD_ENCRYPTION_KEY`. Without it, the API keys saved in the panel can't be read again.

## API keys

Put them in `.env`:

| Name | Where it comes from | Used for |
| --- | --- | --- |
| `GEMINI_API_KEY`, `LLM_MODEL` | Google AI Studio | answers and notes |
| `GROQ_API_KEY` | Groq console | backup when Gemini fails |
| `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION` | Azure, a Speech resource | listening, and the standard voice |
| `ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID` | ElevenLabs | the expressive voice, optional |

Then test them. This makes one small real request for each key and saves the voices in `spikes/out/`. If `LLM_MODEL` is empty, it lists the models that your key can use.

```bash
make check-keys
```

Switch off replay mode in `.env` when the check is fine, and run `make up`:

```
LLM_REPLAY=0
STT_MODE=live
TTS_REPLAY=0
```

You can also enter the keys on the **Settings** page of the panel. They are stored encrypted and never shown again. `make check-keys` only reads `.env`.

Read the real limits in each provider's console and enter them under **Settings**. The free ElevenLabs plan doesn't allow commercial use. On the free Gemini plan, Google may use what is said to improve its products, so keep private meetings for `LLM_MODE=paid`.

## Google sign-in

1. In the Google Cloud console, create an OAuth client of the type *Web application*.
2. Under *Authorized JavaScript origins*, add your `PANEL_URL` exactly, port included. Google refuses bare IP addresses.
3. Put the client ID in `GOOGLE_CLIENT_ID`. The client secret is not needed.
4. Set `CCP_ENV=prod`, which removes the test login, and run `make up`.

New people need an invite from the **Users** page. The panel shows the link once; send it yourself, because CCP sends no email.

## A certificate without warnings

You need a domain whose DNS is at Cloudflare.

1. Point `lan.<domain>` to this computer's Wi-Fi address.
2. In `.env`, set `CADDY_TLS=dns`, `DNS_API_TOKEN` (a Cloudflare token that may edit that zone's DNS), `AGENT_IGNORE_TLS_ERRORS=0`, and the new name in `PUBLIC_HOST`, `PANEL_URL` and `JITSI_URL`.
3. Run `make jitsi`, `make build` and `make up`.

If the name doesn't resolve at home, the router is blocking DNS answers with private addresses. Allow the domain in its DNS rebinding settings.

## Guests outside the Wi-Fi

A small VPS passes meetings to your computer through WireGuard. It stores nothing. Choose a region with less than 80 ms ping, with Debian or Ubuntu and a public IPv4 address, and sign in to it with an SSH key.

1. Point `meet.<domain>` and `app.<domain>` to the VPS.
2. On this computer, install WireGuard and create a tunnel from `edge/wg0.conf.example`. The app makes the key pair. Leave the VPS key empty for now.
3. Copy the `edge` folder to the VPS. There, copy `.env.example` to `.env` and fill it in. Then run this as root:

   ```bash
   ./setup.sh
   ```

   It turns off SSH passwords, installs the firewall, tunnel, HTTPS and TURN, and prints the VPS key.
4. Put that key in this computer's tunnel and switch the tunnel on.
5. In this computer's `.env`:

   ```
   PANEL_URL=https://app.<domain>
   JITSI_URL=https://meet.<domain>
   EDGE_ENABLED=1
   EDGE_PUBLIC_IP=<address of the VPS>
   EDGE_BIND=10.13.13.2
   NUM_PROXIES=2
   TURN_HOST=meet.<domain>
   TURN_CREDENTIALS=<same as on the VPS>
   ```

6. Run `make jitsi` and `make up`. The tunnel must be on first, because CCP listens on its address.
7. Add the new `PANEL_URL` to the origins in the Google console.

All guest media passes through the VPS, so check its monthly traffic allowance.

## When something is wrong

| What you see | What to do |
| --- | --- |
| The agent never arrives | `docker compose logs runner consumer`, then the meeting page, which shows the agent's error |
| `network ccp-jitsi_meet.jitsi ... not found` | Run `make jitsi` before `make up` |
| People connect but nobody hears anything | `LAN_IP` in `.env` is not this computer's address. Correct it and run `make jitsi`. Outside guests also need UDP 10000 on the VPS |
| The agent can't open the whiteboard | It needs `AGENT_AFFILIATION=owner`, or the host opens the board first |
| Everyone is a moderator | Check `ENABLE_AUTO_OWNER=0` and `token_affiliation` in `jitsi/docker-jitsi-meet/.env` |
| The name doesn't wake it | Approve the spellings under **Agents**, *Heard as*, or add your own |
| The agent uses the same lines every time | Replay mode is still on |

## Working on it

Tests need Python 3.11 or newer and Node 22:

```bash
pip install ruff playwright -e common -e "agent[dev]" -r runner/requirements.txt -r panel/backend/requirements-dev.txt
```

```bash
make test
```

`make lint` checks the style. Three scripts try the running system:

- `spikes/panel_check.py` opens every page on two screen sizes and saves pictures.
- `spikes/live_check.py` joins a meeting as the host, with a recorded voice, and reports what the agent did.
- `spikes/check_keys.py` is `make check-keys`.

## Moving to a server later

The plan is for one laptop. For a server, use real certificates (`CADDY_TLS=dns`), PostgreSQL and paid API plans. Raise `MAX_LIVE_MEETINGS` only together with `STT_MAX_STREAMS`, because the free Azure plan is expected to allow one stream at a time.
