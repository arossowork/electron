// Scripted server-sent events for the demo: a per-run event log that streams can replay and follow.

export interface DemoEvent {
  id: number;
  type: string;
  data: Record<string, unknown>;
}

export class Hub {
  readonly events: DemoEvent[];
  private subs = new Set<(e: DemoEvent) => void>();

  /** `initial` restores a saved log; new ids continue after it. */
  constructor(initial: DemoEvent[] = []) {
    this.events = [...initial];
  }

  emit(type: string, data: Record<string, unknown> = {}): DemoEvent {
    const e = { id: this.events.length + 1, type, data };
    this.events.push(e);
    this.subs.forEach((s) => s(e));
    return e;
  }

  subscribe(fn: (e: DemoEvent) => void): () => void {
    this.subs.add(fn);
    return () => this.subs.delete(fn);
  }
}

function headerOf(init: RequestInit | undefined, name: string): string | undefined {
  const h = init?.headers;
  if (!h) return undefined;
  if (h instanceof Headers) return h.get(name) ?? undefined;
  if (Array.isArray(h)) return h.find(([k]) => k.toLowerCase() === name)?.[1];
  return Object.entries(h).find(([k]) => k.toLowerCase() === name)?.[1];
}

const enc = new TextEncoder();

/** The wire form of one event (CloudEvents envelope as in ADR 0001 section 5; the UI reads `data`). */
export function frame(e: DemoEvent): string {
  const env = { specversion: "1.0", id: String(e.id), type: e.type, source: "hwplatform/demo", data: e.data };
  return `id: ${e.id}\nevent: ${e.type}\ndata: ${JSON.stringify(env)}\n\n`;
}

/** An SSE response: replays what is after `Last-Event-ID`, then follows the hub until aborted or cancelled. */
export function sseResponse(hub: Hub, init?: RequestInit): Response {
  const last = Number(headerOf(init, "last-event-id") ?? 0) || 0;
  let unsub: (() => void) | undefined;
  const stream = new ReadableStream<Uint8Array>({
    start(c) {
      const send = (e: DemoEvent) => {
        try {
          c.enqueue(enc.encode(frame(e)));
        } catch {
          /* the stream was closed */
        }
      };
      hub.events.filter((e) => e.id > last).forEach(send);
      unsub = hub.subscribe(send);
      init?.signal?.addEventListener("abort", () => {
        unsub?.();
        try {
          c.close();
        } catch {
          /* already closed */
        }
      });
    },
    cancel() {
      unsub?.();
    },
  });
  return new Response(stream, { status: 200, headers: { "content-type": "text/event-stream" } });
}

/** A stream that stays open and says nothing (project and tenant event streams in the demo). */
export function idleSse(init?: RequestInit): Response {
  return sseResponse(new Hub(), init);
}
