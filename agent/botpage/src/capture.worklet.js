// Turns one audio source into 20 ms frames of 16-bit PCM. The context runs at 16 kHz.
class Capture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.frame = new Int16Array(320);
    this.filled = 0;
    this.port.onmessage = () => { this.done = true; };
  }

  process([input]) {
    const samples = input[0];
    // No input still counts as silence, so that the timing of frames stays regular.
    const length = samples ? samples.length : 128;
    for (let i = 0; i < length; i++) {
      const value = samples ? Math.max(-1, Math.min(1, samples[i])) : 0;
      this.frame[this.filled++] = value * 32767;
      if (this.filled === 320) {
        // The time at which this frame began.
        const at = currentTime + (i + 1) / sampleRate - 0.02;
        this.port.postMessage({ at, pcm: this.frame.buffer }, [this.frame.buffer]);
        this.frame = new Int16Array(320);
        this.filled = 0;
      }
    }
    return !this.done;
  }
}
registerProcessor("ccp-capture", Capture);
