// The WebSocket to Umi's core: hello on connect, JSON messages both ways, binary mic frames out,
// reconnect with backoff when the core goes away (it may still be loading her models).
import { CONTRACT, type ClientMessage, type CoreMessage } from "./protocol";

export type ConnectionState = "connecting" | "open" | "closed";

export class CoreConnection {
  private ws: WebSocket | null = null;
  private retry = 0;
  private stopped = false;
  private pingTimer: ReturnType<typeof setInterval> | undefined;

  constructor(
    private url: string,
    private onMessage: (msg: CoreMessage) => void,
    private onState: (state: ConnectionState) => void,
    private onOpen: () => void = () => {},
  ) {}

  connect(): void {
    this.stopped = false;
    this.onState("connecting");
    const ws = new WebSocket(this.url);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    ws.onopen = () => {
      this.retry = 0;
      this.send({ type: "hello", client: "main", contract: CONTRACT });
      this.onState("open");
      this.onOpen();
      this.pingTimer = setInterval(() => this.send({ type: "ping" }), 15000);
    };
    ws.onmessage = (ev) => {
      if (typeof ev.data !== "string") return;
      try {
        this.onMessage(JSON.parse(ev.data) as CoreMessage);
      } catch (err) {
        console.error("bad message from core", err);
      }
    };
    ws.onclose = () => {
      clearInterval(this.pingTimer);
      this.ws = null;
      this.onState("closed");
      if (!this.stopped) {
        const wait = Math.min(5000, 500 * 2 ** this.retry++);
        setTimeout(() => !this.stopped && this.connect(), wait);
      }
    };
  }

  close(): void {
    this.stopped = true;
    this.ws?.close();
  }

  get open(): boolean {
    return this.ws?.readyState === WebSocket.OPEN;
  }

  send(msg: ClientMessage): void {
    if (this.open) this.ws!.send(JSON.stringify(msg));
  }

  sendAudio(frame: ArrayBuffer): void {
    if (this.open) this.ws!.send(frame);
  }
}
