const PARTICIPANT = 1;
const REFERENCE = 2;

type Send = (data: ArrayBuffer) => void;

function packet(kind: number, at: number, id: string, pcm: ArrayBuffer): ArrayBuffer {
  const name = new TextEncoder().encode(id);
  const out = new Uint8Array(10 + name.length + pcm.byteLength);
  const view = new DataView(out.buffer);
  view.setUint8(0, kind);
  view.setFloat64(1, at, true);
  view.setUint8(9, name.length);
  out.set(name, 10);
  out.set(new Uint8Array(pcm), 10 + name.length);
  return out.buffer;
}

/** Every participant and the agent's own voice go through one 16 kHz context, so they share a clock. */
export class Audio {
  private capture = new AudioContext({ sampleRate: 16000, latencyHint: "interactive" });
  private playback = new AudioContext({ sampleRate: 24000, latencyHint: "interactive" });
  private sources = new Map<string, () => void>();
  private player!: AudioWorkletNode;
  private gain!: GainNode;
  private voice!: MediaStreamAudioDestinationNode;

  constructor(private send: Send) {}

  async start(): Promise<void> {
    await Promise.all([
      this.capture.audioWorklet.addModule("/capture.worklet.js"),
      this.playback.audioWorklet.addModule("/playback.worklet.js"),
    ]);
    await Promise.all([this.capture.resume(), this.playback.resume()]);
    this.player = new AudioWorkletNode(this.playback, "ccp-playback", { numberOfInputs: 0, outputChannelCount: [1] });
    this.gain = this.playback.createGain();
    this.voice = this.playback.createMediaStreamDestination();
    this.player.connect(this.gain).connect(this.voice);
    // After the gain: the echo gate needs what people really hear.
    this.tap(this.voice.stream, REFERENCE, "");
  }

  get stream(): MediaStream {
    return this.voice.stream;
  }

  private tap(stream: MediaStream, kind: number, id: string): () => void {
    const source = this.capture.createMediaStreamSource(stream);
    const node = new AudioWorkletNode(this.capture, "ccp-capture", { channelCount: 1, channelCountMode: "explicit" });
    node.port.onmessage = ({ data }) => this.send(packet(kind, data.at, id, data.pcm));
    // A worklet runs only when it leads somewhere. Its output is silent.
    source.connect(node).connect(this.capture.destination);
    return () => {
      node.port.onmessage = null;
      node.port.postMessage("stop");
      source.disconnect();
      node.disconnect();
    };
  }

  listen(id: string, stream: MediaStream): void {
    this.forget(id);
    // Chrome delivers remote WebRTC audio to Web Audio only while a media element plays it.
    const element = document.createElement("audio");
    element.muted = true;
    element.srcObject = stream;
    void element.play();
    const stop = this.tap(stream, PARTICIPANT, id);
    this.sources.set(id, () => {
      stop();
      element.srcObject = null;
    });
  }

  forget(id: string): void {
    this.sources.get(id)?.();
    this.sources.delete(id);
  }

  play(pcm: ArrayBuffer): void {
    this.player.port.postMessage(pcm, [pcm]);
  }

  clear(): void {
    this.player.port.postMessage("clear");
  }

  setGain(value: number): void {
    this.gain.gain.setTargetAtTime(Math.max(0, Math.min(1, value)), this.playback.currentTime, 0.02);
  }
}
