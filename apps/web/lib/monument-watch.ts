import {acceptCapture, captureSubscription, type CaptureFrame, type Schedule} from "./monument";

const base = "/integrations/engine/api/research/monument/monitor";
// The Cloudflare dev plugin leaves Vite-managed streams to the Vite proxy.
// Keep this protocol distinct from the HMR and production protocols.
const protocol = process.env.NODE_ENV === "development" ? "vite.monument.watch.v1" : "monument.watch.v1";
type Phase = "connecting" | "watching" | "reconnecting" | "hidden" | "failed";
export type CaptureView = {
  phase: Phase;
  status?: Schedule;
  position?: CaptureFrame["cursor"];
  resumed: number;
  recovered: number;
  refreshed: boolean;
};

/** One active subscription per visible dialog. The cursor only advances after verification. */
export function watchCaptures(update: (view: CaptureView) => void) {
  let cursor: CaptureFrame | undefined;
  let generation = 0, failures = 0, resumed = 0, recovered = 0;
  let refreshed = false, failed = false;
  let request: AbortController | undefined;
  let channel: WebSocket | undefined;
  let timer: number;

  function display(phase: Phase) {
    const data = phase === "failed" ? undefined : cursor?.status;
    update({phase, resumed, recovered, refreshed, position:data && cursor?.cursor,
      status: data && {...data.schedule, supervisor:data.supervisor}});
  }

  function stop() {
    generation++;
    window.clearTimeout(timer);
    request?.abort();
    request = undefined;
    if (channel) {
      channel.onclose = channel.onmessage = channel.onerror = null;
      channel.close();
      channel = undefined;
    }
  }

  function reject() {
    stop();
    failed = true;
    display("failed");
  }

  function retry() {
    stop();
    if (++failures > 4) return reject();
    display("reconnecting");
    timer = window.setTimeout(connect, 500 * 2 ** (failures - 1) + Math.random() * 150);
  }

  async function connect() {
    stop();
    const id = generation;
    const guard = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => { if (generation === id) retry(); }, 10000);
    };
    guard();
    request = new AbortController();
    let response: Response;
    try {
      response = await fetch(base + "/subscription", {
        method:"POST", cache:"no-store", signal:request.signal,
        headers:{"Content-Type":"application/json"}, body:JSON.stringify({cursor:cursor?.cursor ?? null}),
      });
    } catch {
      if (id === generation) retry();
      return;
    }
    if (id !== generation) return;
    if (!response.ok) return response.status === 429 || response.status >= 500 ? retry() : reject();
    try {
      const {frame, grant} = captureSubscription.parse(await response.json());
      const previous = cursor;
      const verified = await acceptCapture(previous, frame);
      if (id !== generation) return;
      if (previous) {
        recovered += verified.changes.length;
        refreshed ||= verified.kind === "refresh";
      }
      cursor = verified;
      display(previous ? "reconnecting" : "connecting");
      const address = new URL(base + "/stream", window.location.href);
      address.protocol = address.protocol === "https:" ? "wss:" : "ws:";
      const socket = new WebSocket(address,[protocol, "grant." + grant]);
      channel = socket;
      let pending = false, first = true;
      socket.onclose = event => {
        if (generation === id) {
          if (event.code === 4009 || event.code === 1008) reject();
          else retry();
        }
      };
      socket.onmessage = async event => {
        if (generation !== id) return;
        if (pending || socket.protocol !== protocol || typeof event.data !== "string" ||
            event.data.length > 131072) return reject();
        pending = true;
        try {
          const next = await acceptCapture(cursor, JSON.parse(event.data));
          if (id !== generation || socket.readyState !== WebSocket.OPEN) return;
          socket.send(JSON.stringify({cursor:next.cursor,observed_at:next.observed_at}));
          if (first && previous) resumed++;
          first = false;
          cursor = next;
          failures = 0;
          guard();
          display("watching");
        } catch {
          if (generation === id) reject();
        } finally {
          pending = false;
        }
      };
    } catch {
      if (generation === id) reject();
    }
  }

  function visibility() {
    if (failed) return;
    if (document.hidden) {
      stop();
      display("hidden");
    } else {
      display(cursor ? "reconnecting" : "connecting");
      void connect();
    }
  }
  document.addEventListener("visibilitychange", visibility);
  visibility();
  return () => {
    document.removeEventListener("visibilitychange", visibility);
    stop();
  };
}
