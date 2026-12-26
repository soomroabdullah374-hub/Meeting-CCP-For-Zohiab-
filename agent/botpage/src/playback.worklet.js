// Plays 16-bit PCM as it arrives. The context runs at 24 kHz.
class Playback extends AudioWorkletProcessor {
  constructor() {
    super();
    this.queue = [];
    this.offset = 0;
    this.last = 0;
    this.port.onmessage = ({ data }) => {
      if (data === "clear") {
        this.queue = [];
        this.offset = 0;
      } else {
        this.queue.push(new Int16Array(data));
      }
    };
  }

  process(_, [output]) {
    const out = output[0];
    for (let i = 0; i < out.length; i++) {
      const chunk = this.queue[0];
      if (!chunk) {
        // A short fade instead of a click when speech is cut off.
        this.last *= 0.97;
        out[i] = this.last;
        continue;
      }
      this.last = out[i] = chunk[this.offset++] / 32768;
      if (this.offset >= chunk.length) {
        this.queue.shift();
        this.offset = 0;
      }
    }
    return true;
  }
}
registerProcessor("ccp-playback", Playback);
