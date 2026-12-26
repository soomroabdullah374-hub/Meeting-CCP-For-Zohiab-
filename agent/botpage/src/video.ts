/** Draws the showcase's JPEG frames on a canvas and offers the canvas as a video stream. */
export class Screen {
  private canvas = document.createElement("canvas");
  private context = this.canvas.getContext("2d", { alpha: false })!;
  private busy = false;
  private next: ArrayBuffer | null = null;
  private timer = 0;
  private live: MediaStream | null = null;

  open(width: number, height: number): MediaStream {
    this.canvas.width = width;
    this.canvas.height = height;
    this.context.fillStyle = "#474150";
    this.context.fillRect(0, 0, width, height);
    this.live = this.canvas.captureStream(15);
    // A still page sends no frames. Repainting keeps the picture there for people who join late.
    this.timer = window.setInterval(() => this.context.drawImage(this.canvas, 0, 0), 500);
    return this.live;
  }

  async draw(jpeg: ArrayBuffer): Promise<void> {
    if (!this.live) return;
    // When decoding falls behind, only the newest frame matters.
    if (this.busy) {
      this.next = jpeg;
      return;
    }
    this.busy = true;
    try {
      const image = await createImageBitmap(new Blob([jpeg], { type: "image/jpeg" }));
      const { width, height } = this.canvas;
      const scale = Math.min(width / image.width, height / image.height);
      const w = image.width * scale;
      const h = image.height * scale;
      this.context.drawImage(image, (width - w) / 2, (height - h) / 2, w, h);
      image.close();
    } finally {
      this.busy = false;
      const waiting = this.next;
      this.next = null;
      if (waiting) void this.draw(waiting);
    }
  }

  close(): void {
    window.clearInterval(this.timer);
    this.live?.getTracks().forEach((track) => track.stop());
    this.live = null;
  }
}
