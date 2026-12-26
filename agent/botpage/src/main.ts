/** The bot page: a thin, limited hand for the Python brain (section 6.1). */
import { generateCollaborationLinkData } from "@jitsi/excalidraw";
import "./main.css";
import { Audio } from "./audio.ts";
import { Board } from "./board.tsx";
import { Room, type Options } from "./room.ts";
import { Screen } from "./video.ts";

const VOICE = 1;
const IMAGE = 2;

function start({ secret, ...options }: Options & { secret: string }): void {
  // One start only. Afterwards nothing on the page can reach the token or the secret.
  delete (window as any).ccpStart;
  const socket = new WebSocket(`ws://${location.host}/ws`);
  socket.binaryType = "arraybuffer";

  const emit = (event: string, data: object) => {
    if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ event, data }));
  };
  const audio = new Audio((data) => socket.readyState === WebSocket.OPEN && socket.send(data));
  const screen = new Screen();
  const room = new Room(options, emit, {
    onAudio: (id, stream) => audio.listen(id, stream),
    onSilence: (id) => audio.forget(id),
  });
  const board = new Board(options.name, (items) => emit("board", { items }));

  // The whole list of what Python may ask for. There is no code for anything else.
  const commands: Record<string, (args: any) => Promise<object | void>> = {
    async join() {
      await audio.start();
      await room.join();
    },
    async leave() {
      await room.leave();
    },
    async publish_audio({ gain, clear, muted }) {
      if (clear) audio.clear();
      if (gain !== undefined) audio.setGain(gain);
      if (muted !== undefined) await room.speak(audio.stream, muted);
    },
    async publish_video({ width, height }) {
      await room.show(screen.open(width, height));
    },
    async unpublish_video() {
      await room.hide();
      screen.close();
    },
    async whiteboard_open({ create }) {
      if (board.mounted) return { open: true };
      if (!room.whiteboard?.collabDetails) {
        if (!create) return { open: false };
        const { roomKey } = await generateCollaborationLinkData();
        room.announceWhiteboard({
          collabDetails: { roomId: room.name, roomKey },
          collabServerUrl: options.jitsiUrl,
        });
      }
      await board.mount({ collabServerUrl: options.jitsiUrl, collabDetails: room.whiteboard.collabDetails });
      return { open: true };
    },
    async board_op({ op, ...args }) {
      if (!board.mounted) throw new Error("the whiteboard is not open");
      return board.run(op, args);
    },
    async send_chat({ text }) {
      room.chat(String(text));
    },
    async get_state() {
      return { ...room.state(), board: board.mounted };
    },
  };

  socket.onopen = () => socket.send(JSON.stringify({ secret }));
  socket.onmessage = async ({ data }) => {
    if (data instanceof ArrayBuffer) {
      const kind = new Uint8Array(data, 0, 1)[0];
      if (kind === VOICE) audio.play(data.slice(1));
      else if (kind === IMAGE) void screen.draw(data.slice(1));
      return;
    }
    const { id, cmd, args } = JSON.parse(data);
    try {
      if (!Object.hasOwn(commands, cmd)) throw new Error("unknown command");
      const result = await commands[cmd](args ?? {});
      socket.send(JSON.stringify({ id, ok: true, result: result ?? {} }));
    } catch (error) {
      socket.send(JSON.stringify({ id, ok: false, error: String((error as Error)?.message ?? error) }));
    }
  };
}

(window as any).ccpStart = start;
