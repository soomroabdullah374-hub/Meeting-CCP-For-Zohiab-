/** The only file that talks to lib-jitsi-meet. It has no moderator calls, and scan.mjs checks that. */

const Meet = (window as any).JitsiMeetJS;

export interface Options {
  token: string;
  jitsiUrl: string;
  xmppDomain: string;
  room: string;
  name: string;
}
type Emit = (event: string, data: object) => void;
interface Listener {
  onAudio(id: string, stream: MediaStream): void;
  onSilence(id: string): void;
}

export class Room {
  private connection: any;
  private conference: any;
  private voice: any;
  private screen: any;
  private metadata: Record<string, any> = {};
  private leaving = false;

  constructor(
    private options: Options,
    private emit: Emit,
    private listener: Listener,
  ) {}

  async join(): Promise<void> {
    const { jitsiUrl, xmppDomain, room, token, name } = this.options;
    this.options.token = "";
    Meet.init({ disableAudioLevels: true, enableAnalyticsLogging: false, disableThirdPartyRequests: true });
    Meet.setLogLevel("warn");
    const host = new URL(jitsiUrl).host;
    this.connection = new Meet.JitsiConnection(null, token, {
      hosts: { domain: xmppDomain, muc: `muc.${xmppDomain}` },
      serviceUrl: `wss://${host}/xmpp-websocket?room=${room}`,
      enableWebsocketResume: true,
      p2pStunServers: [],
    });
    const connected = Meet.events.connection;
    await new Promise<void>((resolve, reject) => {
      this.connection.addEventListener(connected.CONNECTION_ESTABLISHED, () => resolve());
      this.connection.addEventListener(connected.CONNECTION_FAILED, (error: string, message: string) => {
        const reason = `connection: ${error} ${message ?? ""}`;
        reject(new Error(reason));
        this.fail(reason);
      });
      this.connection.addEventListener(connected.CONNECTION_DISCONNECTED, () => this.fail("connection lost"));
      this.connection.connect({ name: room });
    });

    this.conference = this.connection.initJitsiConference(room, {
      openBridgeChannel: "websocket",
      p2p: { enabled: false },
      disableSimulcast: true,
      channelLastN: 0,
    });
    const events = Meet.events.conference;
    const on = (event: string, handler: (...args: any[]) => void) => this.conference.on(event, handler);
    on(events.USER_JOINED, (id: string, user: any) => this.person(id, user, "joined"));
    on(events.USER_LEFT, (id: string, user: any) => this.person(id, user, "left"));
    on(events.TRACK_ADDED, (track: any) => {
      if (!track.isLocal() && track.getType() === "audio") {
        this.listener.onAudio(track.getParticipantId(), track.getOriginalStream());
      }
    });
    on(events.TRACK_REMOVED, (track: any) => {
      if (!track.isLocal() && track.getType() === "audio") this.listener.onSilence(track.getParticipantId());
    });
    on(events.METADATA_UPDATED, (metadata: Record<string, any>) => (this.metadata = metadata ?? {}));
    on(events.KICKED, () => this.emit("removed", {}));
    await new Promise<void>((resolve, reject) => {
      on(events.CONFERENCE_JOINED, () => resolve());
      on(events.CONFERENCE_FAILED, (error: string) => {
        reject(new Error(`conference: ${error}`));
        this.fail(`conference: ${error}`);
      });
      this.conference.setDisplayName(name);
      this.conference.join();
    });
    this.conference.setReceiverConstraints({ lastN: 0 });
  }

  private fail(reason: string): void {
    if (!this.leaving) this.emit("failed", { reason });
  }

  private person(id: string, user: any, state: string): void {
    if (user?.isHidden?.()) return;
    // The identity comes from the signed token, so nobody can pretend to be the host.
    const identity = user?.getIdentity?.()?.user;
    this.emit("participant", {
      jitsi_id: id,
      state,
      token_id: identity?.id ?? "",
      name: identity?.name || user?.getDisplayName?.() || "",
    });
    if (state === "left") this.listener.onSilence(id);
  }

  private track(mediaType: string, stream: MediaStream, videoType?: string): any {
    const [track] = stream.getTracks();
    const made = Meet.createLocalTracksFromMediaStreams([
      { mediaType, sourceType: "canvas", stream, track, ...(videoType ? { videoType } : {}) },
    ]);
    return made[0];
  }

  async speak(stream: MediaStream, muted: boolean): Promise<void> {
    if (!this.voice) {
      this.voice = this.track("audio", stream);
      await this.conference.addTrack(this.voice);
    }
    // The agent's own microphone. There is no way to reach anyone else's.
    if (muted !== this.voice.isMuted()) await (muted ? this.voice.mute() : this.voice.unmute());
  }

  async show(stream: MediaStream): Promise<void> {
    await this.hide();
    this.screen = this.track("video", stream, "desktop");
    await this.conference.addTrack(this.screen);
  }

  async hide(): Promise<void> {
    const screen = this.screen;
    this.screen = null;
    if (screen) {
      await this.conference.removeTrack(screen);
      await screen.dispose();
    }
  }

  chat(text: string): void {
    this.conference.sendTextMessage(text);
  }

  get whiteboard(): any {
    return this.metadata.whiteboard;
  }

  get name(): string {
    return this.conference.getName();
  }

  /** Room metadata is how Jitsi announces a whiteboard. Each change is reported to the audit log. */
  announceWhiteboard(data: object): void {
    this.conference.getMetadataHandler().setMetadata("whiteboard", data);
    this.metadata.whiteboard = data;
    this.emit("metadata", { key: "whiteboard" });
  }

  state(): object {
    return {
      joined: this.conference?.isJoined() ?? false,
      role: this.conference?.getRole() ?? "",
      people: (this.conference?.getParticipants() ?? []).map((user: any) => ({
        jitsi_id: user.getId(),
        name: user.getDisplayName(),
        role: user.getRole(),
        tracks: user.getTracks().map((track: any) => track.getType()),
      })),
      metadata: Object.keys(this.metadata),
    };
  }

  async leave(): Promise<void> {
    this.leaving = true;
    await this.conference?.leave().catch(() => {});
    await this.connection?.disconnect();
  }
}
