import { WS_BASE } from "./utils";
import type { AnalysisEvent } from "./types";

export type EventHandler = (event: AnalysisEvent) => void;

export class AnalysisSocket {
  private ws: WebSocket | null = null;
  private sessionId: string;
  private handlers: EventHandler[] = [];

  constructor(sessionId: string) {
    this.sessionId = sessionId;
  }

  connect(): Promise<void> {
    return new Promise((resolve, reject) => {
      const url = `${WS_BASE}/api/ws/analyze/${this.sessionId}`;
      this.ws = new WebSocket(url);

      this.ws.onopen = () => resolve();
      this.ws.onerror = (e) => reject(e);

      this.ws.onmessage = (msg) => {
        try {
          const event: AnalysisEvent = JSON.parse(msg.data);
          this.handlers.forEach((h) => h(event));
        } catch {
          // ignore malformed messages
        }
      };

      this.ws.onclose = () => {
        this.ws = null;
      };
    });
  }

  onEvent(handler: EventHandler) {
    this.handlers.push(handler);
    return () => {
      this.handlers = this.handlers.filter((h) => h !== handler);
    };
  }

  send(query: string) {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      throw new Error("WebSocket not connected");
    }
    this.ws.send(JSON.stringify({ query }));
  }

  sendApproval(approved: boolean, code?: string) {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return;
    this.ws.send(
      JSON.stringify({
        type: "approval",
        approved,
        code,
      })
    );
  }

  disconnect() {
    this.ws?.close();
    this.ws = null;
    this.handlers = [];
  }

  get connected() {
    return this.ws?.readyState === WebSocket.OPEN;
  }
}
