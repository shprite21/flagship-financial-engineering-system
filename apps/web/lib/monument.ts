import { z } from "zod";

const hash = z.string().regex(/^[0-9a-f]{64}$/);
const time = z.string().datetime();
const number = z.number().finite();
const nullable = number.nullable();
const count = number.int().nonnegative();
const cycle = z.enum(["weekly", "monthly"]);
const scenario = z.enum(["fresh", "stale", "partial", "crossed", "recovered"]);
const observation = z.object({ event: time, received: time, sequence: count, symbol: z.string() });
const ref = observation.extend({ value: number.positive() }).strict();
const quote = observation.extend({
  instrument_version: hash, bid: nullable, ask: nullable, last: nullable, traded: time.nullable(),
  bid_size: count.nullable(), ask_size: count.nullable(), volume: count.nullable(),
  oi: count.nullable(), prior_oi: count.nullable(), provider_iv: nullable,
}).strict();
const model = z.object({
  price: number, delta: number, gamma: nullable, theta_day: nullable, vega_pct: nullable, rho_pct: nullable,
}).strict();
const inversion = z.object({
  status: z.enum(["ok","expired","bounds","low_vega","unbracketed","nonconverged"]),
  iv: nullable, residual: nullable, iterations: count, model: model.nullable(),
}).strict().nullable();
const leg = z.object({
  instrument: z.object({
    contract: z.string(), symbol: z.string(), parent: z.literal("NIFTY50"), segment: z.literal("NSE-FO"),
    style: z.literal("European"), settlement: z.literal("cash"), currency: z.literal("INR"),
    side: z.enum(["CE","PE"]), strike: number.positive(), lot: count.positive(), multiplier: count.positive(),
    tick: number.positive(), expiry: time, last_trade: time, valid_from: time, valid_until: time,
    known_from: time, known_until: time.nullable(), source_sha256: hash,
  }).strict(),
  quote: quote.nullable(), age_ms: nullable, reasons: z.array(z.string()),
  moneyness: z.enum(["ITM","OTM","ATM"]).nullable(), oi_change: nullable,
  spread: nullable, mid: nullable, bid_fit: inversion, mid_fit: inversion, ask_fit: inversion,
}).strict();
export const instrumentSchema = leg.shape.instrument;
const chain = z.object({
  cutoff: time, expiry: time, future_expiry: time, cycle, scenario, underlying: z.literal("NIFTY50"),
  provider: z.literal("synthetic-v1"), rights: z.literal("synthetic-local-export"),
  source_sha256: hash, input_sha256: hash, spot: ref, future: ref, vix: ref, rate: number,
  dividend: number, basis: nullable, atm: nullable, years: number, pcr: nullable,
  pcr_reason: z.string().nullable(), expected: count, received: count, usable: count,
  watermark: count, max_age_ms: count, analysis_ready: z.boolean(), execution: z.literal("disabled"),
  reasons: z.array(z.string()), legs: z.array(leg).min(2).max(500),
}).strict().refine(c => c.legs.length === c.expected && c.expected % 2 === 0 &&
  c.legs.every((l, i) => l.instrument.expiry === c.expiry &&
    l.instrument.side === (i % 2 ? "PE" : "CE") &&
    (!i || (i % 2 ? l.instrument.strike === c.legs[i-1].instrument.strike
                  : l.instrument.strike > c.legs[i-1].instrument.strike))));
const snapshot = z.object({ id: hash, chain }).strict();
const profile = z.object({
  provider: z.literal("synthetic-v1"), expiries: z.object({ weekly: time, monthly: time }).strict(),
  fyers: z.literal("restricted"), execution: z.literal("disabled"),
}).strict();

export type Snapshot = z.infer<typeof snapshot>;
export type Chain = Snapshot["chain"];
export type Leg = z.infer<typeof leg>;
export type Cycle = z.infer<typeof cycle>;
export type Scenario = z.infer<typeof scenario>;
export type Request = { id: string } | { cycle: Cycle; scenario: Scenario };
export type Profile = z.infer<typeof profile>;
const base = "/integrations/engine/api/research/monument";
export const exportUrl = (id: string) => base + "/snapshots/" + hash.parse(id) + "/export";
const history = z.array(z.object({
  snapshot: hash, cutoff: time, event: time.nullable(), received: time.nullable(),
  bid: nullable, ask: nullable, last: nullable, volume: count.nullable(), oi: count.nullable(),
  reasons: z.array(z.string()),
}).strict()).min(1).max(60);
export type Observation = z.infer<typeof history>[number];

export async function loadHistory(id: string, contract: string, signal: AbortSignal) {
  const path = "/snapshots/" + hash.parse(id) + "/history/" + encodeURIComponent(contract);
  const rows = history.parse(await requestJson(path, signal));
  if (!rows.some(row => row.snapshot === id)) throw new Error("History missing this snapshot.");
  return rows;
}

async function requestJson(path: string, signal: AbortSignal, payload?: unknown) {
  const response = await fetch(base + path, {
    signal, cache: "no-store", ...(payload ? {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    } : {}),
  });
  if (!response.ok) {
    if (response.status === 404) throw new Error("Snapshot missing from this local profile.");
    if (response.status === 409) throw new Error("Snapshot verification failed. Check the saved evidence.");
    throw new Error("Local engine unavailable. Check the FES gateway and retry.");
  }
  return response.json();
}

export async function loadChain(request: Request, signal: AbortSignal) {
  const saved = "id" in request;
  if (saved && !hash.safeParse(request.id).success) throw new Error("Invalid snapshot ID.");
  const [info, response] = await Promise.all([
    requestJson("/profile", signal),
    saved ? requestJson("/snapshots/" + request.id, signal) :
      requestJson("/snapshots", signal, { ...request, provider: "synthetic-v1" }),
  ]);
  const result = snapshot.safeParse(response);
  const feed = profile.safeParse(info);
  if (!feed.success || !result.success) throw new Error("Incompatible local chain data. Reload the engine.");
  const data = result.data;
  if (saved ? data.id !== request.id : data.chain.cycle !== request.cycle ||
      data.chain.scenario !== request.scenario || data.chain.expiry !== feed.data.expiries[request.cycle])
    throw new Error("Snapshot identity differs from selection.");
  return { snapshot: data, profile: feed.data };
}

const previewQuery = z.object({
  symbol: z.literal("NSE:NIFTY50-INDEX"), strikecount: count.min(1).max(50),
  greeks: z.literal(1), timestamp: z.string(),
}).strict();
const access = z.object({
  provider: z.literal("fyers"), usage: z.literal("restricted"), reviewed: z.string().date(),
  terms: z.literal("https://fyers.in/terms-and-conditions-api"), reason: z.string().min(1).max(320),
  account: z.literal("unverified"), plan: z.literal("unverified"), evidence: z.literal("synthetic-v1"),
  execution: z.literal("disabled"), network_requests: z.literal(0), method: z.literal("GET"),
  endpoint: z.literal("/data/options-chain-v3"), nearest: previewQuery, selected: previewQuery,
  expiry_date: z.string().regex(/^\d\d-\d\d-\d{4}$/), requested_legs: count, fixture_legs: count.positive(),
  observed_provider_legs: z.null(),
}).strict();
export type Access = z.infer<typeof access>;

export async function previewAccess(profile: Profile, cycle: Cycle, strikes: number, signal: AbortSignal) {
  const result = access.parse(await requestJson("/discovery",signal,{ cycle, strikes }));
  if (result.nearest.timestamp !== "" || !/^[1-9]\d{8,12}$/.test(result.selected.timestamp) ||
      result.expiry_date !== profile.expiries[cycle].slice(0,10).split("-").reverse().join("-") ||
      result.nearest.strikecount !== strikes || result.selected.strikecount !== strikes ||
      result.requested_legs !== 4 * strikes + 2) throw new Error("Invalid offline preview.");
  return result;
}

const fileHeader = z.object({ id: hash, body: z.object({
  schema_version: z.literal(1), inputs: z.object({
    provider: z.literal("synthetic-v1"), rights: z.literal("synthetic-local-export"), cycle, scenario,
  }), result: z.object({ execution: z.literal("disabled") }),
}) });

// Preserve the original bytes for the digest. JS number round-tripping can alter JSON.
export async function restoreSelection(file: Blob) {
  if (!file.size || file.size > 8_000_000) throw new Error("Select a Monument export up to 8 MB.");
  const bytes = await file.arrayBuffer();
  const header = fileHeader.parse(JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(bytes)));
  const {provider, cycle, scenario} = header.body.inputs;
  const sha = await crypto.subtle.digest("SHA-256",bytes);
  const file_sha256 = Array.from(new Uint8Array(sha),n=>n.toString(16).padStart(2,"0")).join("");
  return { id:header.id, provider, cycle, scenario, file_sha256 };
}

export async function restoreExport(file: Blob, signal: AbortSignal) {
  const selection = await restoreSelection(file);
  const saved = snapshot.parse(await requestJson("/restore",signal,selection));
  if (saved.id !== selection.id || saved.chain.cycle !== selection.cycle ||
      saved.chain.scenario !== selection.scenario) throw new Error("Restored snapshot differs.");
  return saved.id;
}

const receipt = z.object({
  snapshot: hash, partition: hash, cutoff: time, recorded: time, cycle, scenario,
  expected: count.positive(), received: count, usable: count, watermark: count,
}).strict().refine(r => r.usable <= r.received && r.received <= r.expected);
const schedule = z.object({
  state: z.enum(["idle", "running", "expired", "paused", "gap", "complete"]),
  stream: hash.nullable(), head: hash.nullable(), heartbeat: time.nullable(),
  plan: z.object({
    schema_version: z.literal(1), provider: z.literal("synthetic-v1"),
    cycles: z.enum(["all", "weekly", "monthly"]), interval_ms: count.min(100).max(60000),
    source: hash, worker: hash,
  }).strict().nullable(),
  sequence: count, retries: count, interruptions: count, total: count.max(10),
  receipts: z.array(receipt).max(10), current_source: z.boolean(), execution: z.literal("disabled"),
}).strict().refine(s => s.receipts.length <= s.total && (s.state === "idle"
  ? !s.plan && !s.stream && !s.head && !s.heartbeat && !s.total
  : !!s.plan && !!s.stream && !!s.head && !!s.heartbeat &&
    s.total === (s.plan.cycles === "all" ? 10 : 5) &&
    (s.state !== "complete" || s.receipts.length === s.total)));
const supervisorEntry = z.object({
  run: hash, sequence: count.positive(), previous: hash, at: time,
  phase: z.enum(["starting","running","waiting","paused","complete","stopped","failed"]),
  attempt: count.min(1).max(4), head: hash.nullable(), return_code: number.int().nullable(),
  reason: z.enum(["exit","timeout","gap","conflict","invalid","storage","cancelled"]).nullable(),
}).strict();
const supervisor = z.object({
  run: hash, heartbeat: time, expired: z.boolean(), current_source: z.boolean(),
  latest: supervisorEntry, last_incident: supervisorEntry.nullable(),
  policy: z.object({
    schema_version: z.literal(1), stream: hash, source: hash, invocation: hash,
    restarts: count.max(3), budget: count.min(1).max(10),
  }).strict(),
}).strict().refine(s => s.latest.run === s.run && s.latest.attempt <= s.policy.restarts + 1 &&
  (!s.last_incident || (s.last_incident.run === s.run && s.last_incident.sequence <= s.latest.sequence)));
const monitor = z.object({schedule, supervisor:supervisor.nullable()}).strict();
export type Schedule = z.infer<typeof schedule> & Pick<z.infer<typeof monitor>, "supervisor">;

export function watching(s: Schedule) {
  return !!s.supervisor && !s.supervisor.expired &&
    ["starting","running","waiting"].includes(s.supervisor.latest.phase);
}

const cursor = z.object({
  channel:hash, source:hash, sequence:count, head:hash.nullable(),
}).strict().refine(c => Boolean(c.sequence) === Boolean(c.head));
const transition = z.object({
  event_id:hash, step:z.object({
    stream:hash, seq:count.positive(), previous:hash, owner:hash, at:time,
    action:z.enum(["start","resume","takeover","retry","saved","gap","pause","complete"]),
    cursor:count.max(10), receipt:receipt.nullable(), delay_ms:count,
  }).strict(),
}).strict();
const captureFrame = z.object({
  schema_version:z.literal(1), scope:z.literal("research.monument.capture"),
  kind:z.enum(["snapshot","heartbeat","delta","refresh"]), observed_at:time,
  cursor, changes:z.array(transition).max(64), status:monitor,
}).strict();
export const captureSubscription = z.object({
  frame:captureFrame, grant:hash, ttl_seconds:z.literal(15),
}).strict();
export type CaptureFrame = z.infer<typeof captureFrame>;

const captureLog = z.object({
  id:hash, body:z.object({
    schema_version:z.literal(1), scope:z.literal("research.monument.capture"), verifier:hash,
    observed_at:time, cursor, schedule, changes:z.array(transition).min(1).max(4096),
    session_head:hash, sessions:z.array(z.object({
      channel:hash, session:z.string().regex(/^[a-f0-9]{32}$/),
      event:z.enum(["connected","disconnect","timeout","invalid_ack","wrong_ack",
        "invalid_journal","storage","rejected_cursor"]),
      cursor:count.nullable(), sequence:count.positive(), previous:hash, at:time,
    }).strict()).max(4096),
  }).strict(),
}).strict();

export async function downloadCaptureLog(position: CaptureFrame["cursor"], signal: AbortSignal) {
  const head = hash.parse(position.head);
  const response = await fetch(base + "/monitor/export/" + head, {cache:"no-store", signal});
  if (response.status === 413) throw new RangeError("This capture log exceeds the local download limit.");
  if (!response.ok) throw new Error("Check the current capture and refresh before exporting.");
  const text = await response.text();
  const {id,body} = captureLog.parse(JSON.parse(text));
  if (text.length > 4194304 || text !== canonical({id,body}) || await checksum(body) !== id ||
      canonical(body.cursor) !== canonical(position) || body.schedule.head !== head ||
      body.changes.length !== position.sequence || body.changes.at(-1)?.event_id !== head)
    throw new Error("Capture log verification failed.");
  signal.throwIfAborted();
  const file = new Blob([text], {type:"application/json"});
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  link.download = "monument-capture-" + head + ".json";
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}

// The schedule payload contains only integers, UTC strings, identifiers and nulls.
// Recreate the registry's sorted UTF-8 representation without reducing timestamp precision.
function canonical(value: unknown) {
  return JSON.stringify(value, (_, item) => item && typeof item === "object" && !Array.isArray(item)
    ? Object.fromEntries(Object.keys(item).sort().map(k => [k, item[k]])) : item);
}

async function checksum(value: unknown) {
  const bytes = new TextEncoder().encode(canonical(value));
  const hash = await crypto.subtle.digest("SHA-256",bytes);
  return Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,"0")).join("");
}

function orderedTime(value: string) {
  return value.slice(0,19) + value.slice(20,-1).padEnd(6,"0");
}

/** Reject a split history before replacing the displayed account of any capture. */
export async function acceptCapture(prior: CaptureFrame | undefined, message: unknown): Promise<CaptureFrame> {
  const frame = captureFrame.parse(message);
  const {status:{schedule:s, supervisor:worker}, cursor:c, changes} = frame;
  const fail = () => { throw new Error("Capture evidence must be revalidated."); };
  if (s.sequence !== c.sequence || s.head !== c.head || (s.heartbeat &&
      orderedTime(s.heartbeat) > orderedTime(frame.observed_at)) ||
      (worker && orderedTime(worker.heartbeat) > orderedTime(frame.observed_at)) ||
      new Set(s.receipts.map(r => r.snapshot)).size !== s.receipts.length) fail();
  if (!prior) {
    if (frame.kind !== "snapshot" || changes.length) fail();
    return frame;
  }
  const prev = prior.cursor, last = prior.status.schedule, owner = prior.status.supervisor;
  if (prev.channel !== c.channel || prev.source !== c.source || prev.sequence > c.sequence ||
      orderedTime(frame.observed_at) < orderedTime(prior.observed_at) ||
      (last.stream && (last.stream !== s.stream || canonical(last.plan) !== canonical(s.plan))) ||
      (last.heartbeat && (!s.heartbeat || orderedTime(last.heartbeat) > orderedTime(s.heartbeat))) ||
      canonical(last.receipts) !== canonical(s.receipts.slice(0,last.receipts.length))) fail();
  if (owner && (!worker || orderedTime(worker.heartbeat) < orderedTime(owner.heartbeat) ||
      (owner.run === worker.run && (owner.latest.sequence > worker.latest.sequence ||
      (owner.latest.sequence === worker.latest.sequence && canonical(owner.latest) !== canonical(worker.latest)))))) fail();
  if (c.sequence === prev.sequence) {
    if (c.head !== prev.head || s.receipts.length !== last.receipts.length ||
        s.retries !== last.retries || s.interruptions !== last.interruptions ||
        (s.state !== last.state && !(last.state === "running" && s.state === "expired"))) fail();
    if (canonical(frame) === canonical(prior)) return prior;
    if (frame.kind !== "heartbeat" || changes.length) fail();
    return frame;
  }
  if (frame.kind === "refresh" && !changes.length && c.sequence - prev.sequence > 64) return frame;
  if (frame.kind !== "delta" || changes.length !== c.sequence - prev.sequence) fail();
  let previous = prev.head ?? s.stream, sequence = prev.sequence, saved = last.receipts.length;
  let eventTime = last.heartbeat;
  for (const {event_id, step} of changes) {
    if (step.stream !== s.stream || step.seq !== ++sequence || step.previous !== previous ||
        step.cursor !== saved || (step.action === "saved") !== Boolean(step.receipt) ||
        (eventTime && orderedTime(step.at) < orderedTime(eventTime)) ||
        orderedTime(step.at) > orderedTime(frame.observed_at) || await checksum(step) !== event_id) fail();
    if (step.receipt && (step.receipt.recorded !== step.at ||
        canonical(step.receipt) !== canonical(s.receipts[saved++]))) fail();
    previous = event_id;
    eventTime = step.at;
  }
  if (previous !== c.head || saved !== s.receipts.length) fail();
  return frame;
}

const reportDate = z.string().date();
const reportedExpiry = z.object({
  expiry: reportDate, calls: count, puts: count, pairs: count, one_sided: count, zero_volume: count,
}).strict().refine(e => e.calls + e.puts === e.pairs * 2 + e.one_sided &&
  e.pairs <= Math.min(e.calls,e.puts) && e.zero_volume <= e.calls + e.puts);
const historicalReport = z.object({
  session: reportDate, received: time, archive: hash, identity_map: hash,
  expiries: z.array(reportedExpiry).min(1).max(100), futures: z.array(reportDate).min(1).max(12),
}).strict().refine(r => r.expiries.every((e,i) => e.expiry >= r.session && (!i || e.expiry > r.expiries[i-1].expiry))
  && r.futures.every((d,i) => d >= r.session && (!i || d > r.futures[i-1])));
const coverage = z.object({
  schema_version: z.literal(1), provider: z.literal("NSE-FO"),
  classification: z.literal("retrospective-report-only"), execution: z.literal("disabled"),
  parser_sha256: hash, receipt_set: hash, reports: z.array(historicalReport).min(1).max(366),
  distinct_tokens: count, reused_tokens: count, options: count, futures: count, zero_volume: count, one_sided: count,
}).strict().refine(c => c.reused_tokens <= c.distinct_tokens &&
  c.reports.every((r,i) => !i || c.reports[i-1].session < r.session));
const receiptPoint = z.object({
  through:time, sessions:count.positive(), options:count, futures:count,
  distinct_tokens:count.positive(), reused_tokens:count, distinct_terms:count.positive(),
  multiple_ids:count, prefix:hash,
}).strict().refine(p => p.reused_tokens <= p.distinct_tokens && p.multiple_ids <= p.distinct_terms);
const receiptTimeline = z.object({
  schema_version:z.literal(1), classification:z.literal("retrospective-report-only"),
  execution:z.literal("disabled"), provider:z.literal("NSE-FO"), reader:hash, release:hash,
  points:z.array(receiptPoint).min(1).max(366),
}).strict();
export type Coverage = z.infer<typeof coverage> & {timeline:z.infer<typeof receiptTimeline>};

export function reportsThrough(archive: Coverage, position: number) {
  const point = archive.timeline.points[position];
  return point ? archive.reports.filter(r => orderedTime(r.received) <= orderedTime(point.through)) : [];
}

export const reportUrl = (cutoff: string) => base + "/coverage/as-of/" + time.parse(cutoff);

export async function verifyCoverage(reports: unknown, history: unknown): Promise<Coverage> {
  const data = coverage.parse(reports);
  const timeline = receiptTimeline.parse(history);
  const [release, receiptHash] = await Promise.all([checksum(data),checksum(timeline)]);
  if (timeline.release !== release ||
      receiptHash !== "c4f7a5db8142ef03f7333514f1b85d834560984155d50f2a5e2e5a1e3300fbfa")
    throw new Error("Report release mismatch.");
  return {...data,timeline};
}

export async function loadCoverage(signal: AbortSignal) {
  const [reports,history] = await Promise.all([
    requestJson("/coverage", signal), requestJson("/coverage/receipts", signal),
  ]);
  return verifyCoverage(reports,history);
}
