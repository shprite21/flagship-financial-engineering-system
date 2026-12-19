"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowUpRight, ChevronDown, Download, History, LockKeyhole, Moon, RotateCcw, Sun } from "lucide-react";
import { watchCaptures, type CaptureView } from "@/lib/monument-watch";
import { bookmark, chartLink, type View } from "@/lib/monument-tape";
import { ChartReplay } from "./chart-replay";
import { VolatilityLab } from "./volatility-lab";
import { BreadthLab } from "./breadth-lab";
import { CorrelationLab } from "./correlation-lab";
import { DirectionStudy } from "./direction-study";
import { VarianceStudy } from "./variance-study";
import { downloadCaptureLog, exportUrl, loadChain, loadHistory, loadCoverage, reportsThrough, reportUrl,
  previewAccess, restoreExport, watching, type Access, type Coverage,
  type Schedule, type Observation, type Chain, type Cycle, type Leg, type Profile, type Request,
  type Scenario, type Snapshot } from "@/lib/monument";

const scenarios = {
  fresh: "Fresh quotes", stale: "Stale call", partial: "Missing call",
  crossed: "Crossed book", recovered: "Restored quotes",
};
const first: Request = { cycle: "weekly", scenario: "fresh" };
const price = (n?: number | null, digits = 2) => n == null ? "—" :
  n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const pct = (n?: number | null) => n == null ? "—" : price(100 * n) + "%";
const day = (s: string) => new Date(s).toLocaleDateString("en-GB", {
  day: "2-digit", month: "short", year: "numeric", timeZone: "UTC",
});
const clock = (s?: string | null) => s ? s.slice(11, 23).replace(/Z$/, "") : "—";
const reason = (s: string) => s.replaceAll("_", " ");
const marketNames = ["Open int.", "Volume", "IV %", "Bid", "Ask", "Last"];
const greekNames = ["Rho", "Vega", "Theta", "Gamma", "Delta", "IV %"];
const localKey = "fes.monument.snapshots.v1";
type Entry = { id: string; title: string };

function save(snapshot: Snapshot) {
  const c = snapshot.chain;
  const entry = { id: snapshot.id, title: day(c.expiry) + " · " + scenarios[c.scenario] };
  try {
    const prior: Entry[] = JSON.parse(localStorage.getItem(localKey) || "[]");
    const history = [entry, ...prior.filter(h => h.id !== entry.id &&
      typeof h.title === "string" && /^[a-f0-9]{64}$/.test(h.id))].slice(0, 20);
    localStorage.setItem(localKey, JSON.stringify(history));
    return history;
  } catch { return [entry]; }
}

function Field({ title, value, note }: { title: string; value: string; note?: string }) {
  return <div className="mn-field"><span>{title}</span><strong>{value}</strong>{note && <small>{note}</small>}</div>;
}

function LegButton({ leg, greeks, peak, active, select }: {
  leg: Leg; greeks: boolean; peak: number; active: boolean; select: () => void;
}) {
  const q = leg.quote, m = leg.mid_fit?.model, i = leg.instrument;
  const invalid = !!leg.reasons.length;
  const values = greeks ?
    [price(m?.rho_pct), price(m?.vega_pct), price(m?.theta_day), price(m?.gamma, 5),
      price(m?.delta, 3), pct(leg.mid_fit?.iv)] :
    [price(q?.oi, 0), price(q?.volume, 0), pct(leg.mid_fit?.iv),
      price(q?.bid), price(q?.ask), price(q?.last)];
  const notes = greeks ? [] : [price(leg.oi_change, 0), "", "", price(q?.bid_size, 0),
    price(q?.ask_size, 0), clock(q?.event).slice(0,8)];
  const names = greeks ? greekNames : marketNames;
  return <button type="button" className={["mn-leg", i.side, leg.moneyness,
      invalid ? "mn-invalid" : ""].join(" ")}
    aria-label={i.strike + " " + i.side + (invalid ? " " + reason(leg.reasons[0]) : "")}
    aria-pressed={active} onClick={select}>
    {values.map((v, idx) => <span key={names[idx]} className={"mn-col-" + idx}
      title={names[idx] + " " + v + (notes[idx] ? " · " + notes[idx] : "")}>
      {idx === 0 && !greeks && q?.oi != null &&
        <i style={{ width: (100 * q.oi / peak) + "%" }}/>}
      {invalid && idx === 5 ? <b>{reason(leg.reasons[0]).split(" ")[0]}</b> : v}
      {notes[idx] && <small>{notes[idx]}</small>}
    </span>)}
  </button>;
}

function HistoryTable({ id, contract }: { id: string; contract: string }) {
  const [rows, setRows] = useState<Observation[]>();
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => { controller.current?.abort(); }, []);
  async function open() {
    const current = new AbortController();
    controller.current = current;
    setBusy(true);
    setError(false);
    const timeout = window.setTimeout(() => current.abort(), 15000);
    try {
      setRows(await loadHistory(id, contract, current.signal));
    } catch { setError(true); }
    finally { clearTimeout(timeout); setBusy(false); }
  }
  return <div className="mn-inside">
    <div className="mn-section">Contract history <span>UTC</span></div>
    {!rows && <button className="mn-observations" onClick={open} disabled={busy}>
      {busy ? "Verifying observations…" : error ? "Retry history" : "Show saved observations"}
    </button>}
    {error && <p role="alert">History unavailable. Check the local partition audit.</p>}
    {rows && <>
      <table aria-label="Saved observations"><thead><tr>
        <th>Cutoff</th><th>Bid</th><th>Ask</th><th>Quality</th>
      </tr></thead><tbody>{rows.map(point => <tr key={point.snapshot}>
        <td><a href={"?snapshot=" + point.snapshot} title={point.cutoff}
          aria-current={point.snapshot === id ? "page" : undefined}>{clock(point.cutoff)}</a></td>
        <td>{price(point.bid)}</td><td>{price(point.ask)}</td>
        <td title={point.reasons.map(reason).join(", ")}>{point.reasons.length ?
          reason(point.reasons[0]).split(" ")[0] : "OK"}</td>
      </tr>)}</tbody></table>
      <p>Matching versions through this cutoff. Select a time to reopen the full chain.</p>
    </>}
  </div>;
}

function Inspector({ leg, chain, id, onChart, onStudy }: {
  leg: Leg; chain: Chain; id: string; onChart: () => void; onStudy: () => void;
}) {
  const i = leg.instrument, q = leg.quote, g = leg.mid_fit?.model;
  return <aside className={"mn-inspector " + i.side} aria-label="Contract inspector" id="mn-contract">
    <div className="mn-inside">
      <div className="mn-section">Selected contract <span>{leg.moneyness}</span></div>
      <h2>{price(i.strike,0)} <em>{i.side === "CE" ? "Call" : "Put"}</em></h2>
      <p>{day(i.expiry)} · {i.style} · {i.settlement}</p>
      {leg.reasons.length > 0 && <div className="mn-problem">{leg.reasons.map(reason).join(" · ")}.
        {" "}Analysis suspended for this contract.</div>}
      <div className="mn-book">
        <Field title="Bid" value={price(q?.bid)} note={price(q?.bid_size,0) + " units"} />
        <Field title="Spread" value={price(leg.spread)} />
        <Field title="Ask" value={price(q?.ask)} note={price(q?.ask_size,0) + " units"} />
      </div>
      <div className="mn-spec">Lot {i.lot} · Tick ₹{price(i.tick)} · Multiplier {i.multiplier}</div>
      <div className="mn-study-actions">
        <button className="mn-chart-open" onClick={onChart} disabled={!chain.analysis_ready}>Replay charts</button>
        <button className="mn-chart-open" onClick={onStudy} disabled={!chain.analysis_ready}>Volatility lab</button>
      </div>
      {!chain.analysis_ready && <p>Restore quotes to model a complete strike pair.</p>}
    </div>
    <div className="mn-inside">
      <div className="mn-section">Implied volatility <span>BSM</span></div>
      <div className="mn-three">
        <Field title="Bid IV" value={pct(leg.bid_fit?.iv)} />
        <Field title="Mid IV" value={pct(leg.mid_fit?.iv)} />
        <Field title="Ask IV" value={pct(leg.ask_fit?.iv)} />
      </div>
      <div className="mn-three">
        <Field title="Delta" value={price(g?.delta, 4)} />
        <Field title="Gamma" value={price(g?.gamma, 6)} />
        <Field title="Theta / day" value={price(g?.theta_day)} />
        <Field title="Vega / pp" value={price(g?.vega_pct)} />
        <Field title="Rho / pp" value={price(g?.rho_pct)} />
        <Field title="Mid mark" value={price(leg.mid)} />
      </div>
      <details><summary>How this is priced</summary>
        <p>Each IV solves for the volatility that reproduces its premium. Greeks use mid IV per
          underlying unit. Delta and gamma use spot points. Vega and rho use one percentage point.</p>
        <p>ACT/365F · {price(chain.years,6)} years · rate {pct(chain.rate)} · yield {pct(chain.dividend)}.
          Mid fit error {leg.mid_fit?.residual?.toExponential(2) ?? "—"}.
          The mid is a model input, never a fill.</p>
      </details>
    </div>
    <HistoryTable key={id + i.contract} id={id} contract={i.contract}/>
    <div className="mn-inside">
      <div className="mn-section">Observation <span>UTC</span></div>
      <dl>{[
        ["Last trade", clock(q?.traded)], ["Quote", clock(q?.event)], ["Received", clock(q?.received)],
        ["Age at cutoff", leg.age_ms == null ? "—" : price(leg.age_ms,0) + " ms"],
        ["Open interest", price(q?.oi,0)], ["Change in OI", price(leg.oi_change,0)],
        ["Volume", price(q?.volume,0)], ["Provider IV", pct(q?.provider_iv)],
      ].map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      <details><summary>Source and contract</summary>
        <p>{i.symbol} · {i.segment} · sequence {q?.sequence ?? "—"}</p>
        <p>Last trading instant {i.last_trade}</p>
        <p>Instrument version <code>{q?.instrument_version ?? "—"}</code></p>
        <p>Input <code>{chain.input_sha256}</code></p>
        <p>Calculation <code>{chain.source_sha256}</code></p>
      </details>
    </div>
  </aside>;
}

function Grid({ chain, count, greeks, chosen, select }: {
  chain: Chain; count: number; greeks: boolean; chosen: Leg; select: (leg: Leg) => void;
}) {
  const legs = chain.legs;
  const center = Math.max(0, legs.findIndex(l => l.instrument.strike === chain.atm) / 2);
  const start = Math.max(0, Math.min(center - Math.floor(count / 2), legs.length/2 - count));
  const calls = legs.filter((_,i) => i % 2 === 0).slice(start, start + count);
  const peak = Math.max(1, ...legs.map(l => l.quote?.oi ?? 0));
  const labels = greeks ? greekNames : marketNames;
  const button = (leg: Leg) => <LegButton leg={leg} greeks={greeks} peak={peak}
    active={leg === chosen} select={() => select(leg)} />;
  return <div className="mn-scroll" aria-label="Option chain" role="region" tabIndex={0}>
    <div className="mn-grid-head">
      <div className="mn-row mn-sides"><strong className="CE">Calls <small>CE</small></strong>
        <span>INR</span><strong className="PE">Puts <small>PE</small></strong></div>
      <div className="mn-row mn-names">
        {["CE","strike","PE"].map(side => side === "strike" ? <strong key={side}>Strike</strong> :
          <div className={"mn-leg " + side} key={side}>
            {labels.map((s,i) => <span className={"mn-col-" + i} key={s}>{s}</span>)}
          </div>)}
      </div>
    </div>
    {calls.map((call, idx) => {
      const strike = call.instrument.strike, atm = strike === chain.atm;
      return <div key={strike} className={"mn-row mn-pair" + (atm ? " mn-atm" : "")}>
        {button(call)}<strong>{price(strike,0)}{atm && <small>ATM</small>}</strong>
        {button(legs[2*(start+idx)+1])}
      </div>;
    })}
  </div>;
}

function useModal() {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const current = dialog.current;
    current?.showModal();
    return () => current?.close();
  }, []);
  return dialog;
}

function AccessPanel({ profile, cycle, close, restored }: {
  profile: Profile; cycle: Cycle; close: () => void; restored: (id: string) => void;
}) {
  const dialog = useModal();
  const [strikes, setStrikes] = useState(10);
  const [plan, setPlan] = useState<Access>();
  const [attempt, setAttempt] = useState(0);
  const [failed, setFailed] = useState(false);
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState("");
  const upload = useRef<AbortController | null>(null);
  useEffect(() => () => upload.current?.abort(), []);
  useEffect(() => {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    let current = true;
    previewAccess(profile, cycle, strikes, controller.signal).then(value => {
      if (current) setPlan(value);
    }).catch(() => { if (current) setFailed(true); }).finally(() => clearTimeout(timeout));
    return () => { current = false; clearTimeout(timeout); controller.abort(); };
  }, [profile, cycle, strikes, attempt]);
  async function importFile(file: File) {
    const controller = new AbortController();
    upload.current = controller;
    const timeout = setTimeout(() => controller.abort(), 65000);
    setImporting(true);
    setError("");
    try {
      const id = await restoreExport(file, controller.signal);
      if (!controller.signal.aborted) restored(id);
    } catch (e) {
      setError(controller.signal.aborted ? "Import timed out. Retry the same file." :
        e instanceof Error && e.name === "Error" ? e.message : "Choose an unmodified Monument synthetic snapshot.");
    } finally { clearTimeout(timeout); setImporting(false); }
  }
  return <dialog ref={dialog} className="mn-log mn-access" aria-labelledby="mn-access-title" onCancel={close}>
    <div className="mn-log-title"><h2 id="mn-access-title">Data access</h2>
      <button onClick={close}>Close</button>
    </div>
    <h3>Import a synthetic snapshot</h3>
    <p>Choose an unchanged JSON export from the same engine version. Only the selection and checksums go to the local engine.</p>
    <input aria-label="Import snapshot" type="file" accept=".json,application/json" disabled={importing}
      onChange={event => {
        const file = event.target.files?.[0];
        event.target.value = "";
        if (file) void importFile(file);
      }}/>
    {importing && <p role="status">Checking export and rebuilding the chain…</p>}
    {error && <p role="alert">{error}</p>}
    <h3>FYERS · Restricted</h3>
    {failed ? <p role="alert">Source review unavailable. Provider access remains off.{" "}
      <button onClick={() => { setFailed(false); setAttempt(n => n + 1); }}>Retry preview</button></p> :
      !plan ? <p role="status">Checking offline contract…</p> : <>
      <p>{plan.reason}</p>
      <a href={plan.terms} target="_blank" rel="noreferrer">API terms · Reviewed {plan.reviewed} <ArrowUpRight size={14}/></a>
      <p>Account and plan unverified. Live coverage unknown.</p>
      <div className="mn-access-span">
        <strong>Offline preview · {cycle}</strong>
        <label>Strikes per side <select aria-label="Strikes per side" value={strikes} onChange={e => {
          setPlan(undefined); setStrikes(Number(e.target.value));
        }}>{[1,5,10,20,30,40,50].map(n => <option key={n}>{n}</option>)}</select></label>
      </div>
      <p>{plan.requested_legs} legs requested · {plan.fixture_legs} in fixture · 0 provider calls</p>
      <details><summary>Discovery parameters</summary>
        <code>{plan.method} {plan.endpoint}<br/>{plan.selected.symbol} · greeks=1<br/>
          Nearest · timestamp=&quot;&quot;<br/>Fixture {plan.expiry_date} · timestamp={plan.selected.timestamp}</code>
      </details>
    </>}
  </dialog>;
}

function Reports({ close }: { close: () => void }) {
  const dialog = useModal();
  const [archive, setArchive] = useState<Coverage>();
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [session, setSession] = useState("");
  const [position, setPosition] = useState<number>();
  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    const timer = window.setTimeout(() => controller.abort(), 12000);
    void loadCoverage(controller.signal).then(result => {
      if (active) setArchive(result);
    }).catch(() => { if (active) setFailed(true); }).finally(() => window.clearTimeout(timer));
    return () => { active = false; controller.abort(); window.clearTimeout(timer); };
  }, [attempt]);
  const latest = (archive?.timeline.points.length ?? 0) - 1;
  const index = position ?? latest;
  const totals = archive?.timeline.points[index];
  const visible = archive ? reportsThrough(archive, index) : [];
  const report = visible.find(r => r.session === session) ?? visible.at(-1);
  return <dialog ref={dialog} className="mn-log mn-reports" aria-labelledby="mn-reports-title" onCancel={close}>
    <div className="mn-log-title"><h2 id="mn-reports-title">NIFTY · NSE reports</h2>
      <button onClick={close}>Close</button>
    </div>
    <p>Historical coverage · End of day · No bid or ask data</p>
    {failed ? <p role="alert">Historical report verification unavailable.{" "}
      <button onClick={() => { setFailed(false); setAttempt(n => n + 1); }}>Retry reports</button>
    </p> : !archive ? <p role="status">Verifying saved reports…</p> : <>
      <div className="mn-report-cutoff">
        <label htmlFor="mn-received">Reports received through · UTC</label>
        <div>
          <label className="mn-control">
            <select id="mn-received" value={index} onChange={e => {
              setPosition(Number(e.target.value)); setSession("");
            }}>
              <option value={-1}>Before the first receipt</option>
              {archive.timeline.points.map((p,i) =>
                <option key={p.through} value={i}>{p.through.slice(0,-1).replace("T"," ")}</option>)}
            </select><ChevronDown size={14}/>
          </label>
          <button disabled={index === latest} onClick={() => { setPosition(latest); setSession(""); }}>Latest</button>
        </div>
      </div>
      {!totals || !report ? <p role="status">No reports had arrived. Session coverage is unavailable.</p> : <>
      <div className="mn-archive-summary">
        <Field title="Sessions" value={price(totals.sessions,0)}/>
        <Field title="Option rows" value={price(totals.options,0)}/>
        <Field title="Futures rows" value={price(totals.futures,0)}/>
      </div>
      <p aria-live="polite">{price(totals.reused_tokens,0)} of {price(totals.distinct_tokens,0)} IDs
        appeared with different terms by this cutoff. Match each ID to its session.</p>
      <div className="mn-report-controls">
        <label className="mn-control">
          <select aria-label="NSE session" value={report.session} onChange={e => setSession(e.target.value)}>
            {[...visible].reverse().map(r => <option key={r.session} value={r.session}>{day(r.session)}</option>)}
          </select><ChevronDown size={14}/>
        </label>
        <small>Received {report.received.replace("T"," ").replace(/Z$/, "")} UTC</small>
      </div>
      <p>Futures expiries · {report.futures.map(day).join(" · ")}</p>
      <table aria-label="Reported option expiries">
        <thead><tr><th>Expiry</th><th>CE</th><th>PE</th><th>Pairs</th><th>Single</th><th>Vol 0</th></tr></thead>
        <tbody>{report.expiries.map(e => <tr key={e.expiry}>
          <td>{day(e.expiry)}</td><td>{e.calls}</td><td>{e.puts}</td><td>{e.pairs}</td>
          <td data-gap={e.one_sided > 0}>{e.one_sided}</td><td>{e.zero_volume}</td>
        </tr>)}</tbody>
      </table>
      <p>Pairs count strikes with both sides reported. Single counts strikes with only a call or a put.
        Vol 0 counts option rows with zero reported volume. Listed coverage and intraday liquidity remain unverified.</p>
      <a className="mn-report-export" download href={reportUrl(totals.through)}>
        <Download size={14}/> Export reports through cutoff</a>
      <details><summary>Archive evidence</summary>
        <p>{price(totals.distinct_terms,0)} distinct combinations of expiry, strike, side and lot.
          {" "}{price(totals.multiple_ids,0)} appeared under multiple IDs.</p>
        <p>Original file {report.archive}</p><p>Dated identity map {report.identity_map}</p>
        <p>Visible reports {totals.prefix}</p>
        {index === latest && <p>Receipt set {archive.receipt_set}</p>}
        <p>Report reader {archive.parser_sha256}</p><p>Identity reader {archive.timeline.reader}</p>
      </details>
      </>}
    </>}
  </dialog>;
}

const supervisorReasons = {
  exit: "Unexpected worker exit", timeout: "Worker timed out", gap: "Capture gap",
  conflict: "Another worker owns the schedule", invalid: "Source or journal verification failed",
  storage: "Storage unavailable", cancelled: "Stop requested",
};

function SupervisorStatus({ status }: { status: Schedule }) {
  const health = status.supervisor;
  if (!health) return null;
  const { latest, last_incident: incident } = health;
  const previous = !watching(status) && latest.head !== status.head;
  return <div className="mn-supervisor">
    <strong>{previous ? "Last supervisor" : "Supervisor"} · {health.expired ? "heartbeat expired" : latest.phase}</strong>
    <span>Attempt {latest.attempt} of {health.policy.restarts + 1}</span>
    {incident?.reason && <p>{supervisorReasons[incident.reason]} on attempt {incident.attempt}
      {incident.return_code !== null && " · code " + incident.return_code}</p>}
    {watching(status) && latest.phase === "waiting" &&
      <p role="status">Waiting for the previous worker’s lease to expire before restarting.</p>}
    {!health.current_source && <p role="alert">Supervisor files changed. Check the recorded version.</p>}
    {health.expired && <p role="alert">Check the supervisor and worker before restarting.</p>}
    <details><summary>Supervisor evidence</summary>
      <p>Last heartbeat {health.heartbeat.replace("T"," ")}</p>
      <p>Run {health.run}</p><p>Source {health.policy.source}</p>
      <p>Schedule at event {latest.sequence} · {latest.head ?? "No captures"}</p>
    </details>
  </div>;
}

function LogDownload({ position }: { position: NonNullable<CaptureView["position"]> }) {
  const request = useRef<AbortController | null>(null);
  const [state, setState] = useState<"ready" | "busy" | "failed" | "limit">("ready");
  useEffect(() => () => request.current?.abort(), []);
  async function download() {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setState("busy");
    try {
      await downloadCaptureLog(position, controller.signal);
      setState("ready");
    } catch (error) {
      if (!controller.signal.aborted)
        setState(error instanceof RangeError ? "limit" : "failed");
    } finally {
      request.current = null;
    }
  }
  return <>
    <button className="mn-log-download" disabled={state === "busy"} onClick={download}>
      <Download size={14}/> {state === "busy" ? "Checking log…" : "Export capture log"}</button>
    {state === "failed" && <p role="alert">Log unavailable. Refresh and check the capture history.</p>}
    {state === "limit" && <p role="alert">Log exceeds the local export limit. Individual snapshots remain available.</p>}
  </>;
}

const countLabel = (n: number, singular: string, plural = singular + "s") =>
  n + " " + (n === 1 ? singular : plural);

function CaptureLog({ close }: { close: () => void }) {
  const dialog = useModal();
  const [view, setView] = useState<CaptureView>();
  const status = view?.status;
  const failed = view?.phase === "failed";
  const [attempt, setAttempt] = useState(0);
  useEffect(() => watchCaptures(setView), [attempt]);
  return <dialog ref={dialog} className="mn-log" aria-labelledby="mn-log-title" onCancel={close}>
    <div className="mn-log-title"><h2 id="mn-log-title">Capture log</h2>
      <button onClick={() => { setView(undefined); setAttempt(n => n + 1); }}>
        {failed ? "Retry check" : "Refresh"}</button>
      <button onClick={close}>Close</button>
    </div>
    <p>Synthetic replay · Read only · UTC</p>
    {view?.phase === "watching" && <p aria-live="polite">
      <span>Capture stream connected</span>
      {view.resumed > 0 && <> · {countLabel(view.resumed, "reconnect")} · {countLabel(view.recovered, "event")} recovered</>}
      {view.refreshed && <> · Verified snapshot refreshed</>}
    </p>}
    {view && !failed && view.phase !== "watching" && <p role="status">
      {view.phase === "hidden" ? "Updates suspended" :
        view.phase === "reconnecting" ? "Reconnecting" : "Connecting"}
      {status && " · Showing the last verified capture"}
    </p>}
    {!failed && status && <SupervisorStatus status={status}/>}
    {failed ? <p role="alert">Capture log unavailable. Check the engine and saved evidence.</p>
      : !status ? <p role="status">Checking local worker…</p>
      : !status.plan ? <p>{status.supervisor ? "No schedule recorded yet." :
        "No scheduled replay in this profile. Manual snapshots are in Snapshot history."}</p>
      : <>
        <h3>{watching(status) && status.supervisor?.latest.phase === "waiting" ? "Restart pending" :
          status.state} · {status.receipts.length} / {status.total} saved</h3>
        <p>{status.plan.interval_ms / 1000} s between steps · {countLabel(status.retries, "retry", "retries")} · {countLabel(status.interruptions, "interruption")}</p>
        <p>Last heartbeat {status.heartbeat?.replace("T"," ")}</p>
        {view?.phase === "watching" && view.position?.head && status.current_source &&
          <LogDownload key={view.position.head} position={view.position}/>}
        {!status.current_source && <p role="alert">Source changed. Revalidate with the recorded version.</p>}
        {!watching(status) && ["expired","paused","gap"].includes(status.state) &&
          <p role="status">Capture stopped. Resume from the local worker with the same settings.</p>}
        <div className="mn-log-list">{status.receipts.map(r =>
          <a href={"/monument?snapshot=" + r.snapshot} key={r.snapshot}>
            <strong>{clock(r.cutoff)} · {r.cycle}</strong>
            <span>{scenarios[r.scenario]}</span>
            <span>{r.usable}/{r.expected} usable</span>
            <small>Saved {r.recorded.replace("T"," ")} · {r.snapshot.slice(0,12)}</small>
          </a>)}</div>
        <details><summary>Schedule evidence</summary>
          <p>Stream {status.stream}</p><p>Event {status.sequence} · {status.head}</p>
          <p>Worker {status.plan.worker}</p><p>Calculation {status.plan.source}</p>
        </details>
      </>}
  </dialog>;
}

export default function Monument() {
  const [chart, setChart] = useState<View>();
  const [breadth,setBreadth] = useState<string|null>(null);
  const [correlation,setCorrelation] = useState<string|null>(null);
  const [direction,setDirection] = useState<string|null>(null);
  const [variance,setVariance] = useState<string|null>(null);
  const [panel, setPanel] = useState<"archive" | "log" | "access" | "surface" | null>(null);
  const [data, setData] = useState<{ snapshot: Snapshot; profile: Profile }>();
  const [entries, setEntries] = useState<Entry[]>([]);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [light, setLight] = useState(false);
  const [count, setCount] = useState(11);
  const [greeks, setGreeks] = useState(false);
  const [chosen, setChosen] = useState<Leg>();
  const last = useRef<Request>(first);
  const current = useRef<AbortController | null>(null);
  const fetchSnapshot = useCallback(async (req: Request) => {
    current.current?.abort();
    const controller = new AbortController();
    current.current = controller;
    last.current = req;
    const timeout = window.setTimeout(() => controller.abort(), 65000);
    try {
      const next = await loadChain(req,controller.signal);
      if (controller !== current.current) return;
      const { snapshot } = next;
      const { legs, atm } = snapshot.chain;
      const url = new URL(window.location.href);
      const view = "id" in req && url.searchParams.get("snapshot") === snapshot.id && snapshot.chain.analysis_ready
        ? bookmark(url) : undefined;
      const resumed = view && legs.find(l => l.instrument.contract === view.name);
      const paired=!resumed && "id" in req && url.searchParams.get("snapshot")===snapshot.id &&
        snapshot.chain.analysis_ready ? url.searchParams.get("breadth") : null;
      setBreadth(paired);
      if(paired===null)url.searchParams.delete("breadth");
      const study=!resumed && paired===null && "id" in req && url.searchParams.get("snapshot")===snapshot.id &&
        snapshot.chain.analysis_ready ? url.searchParams.get("correlation") : null;
      setCorrelation(study);
      if(study===null)url.searchParams.delete("correlation");
      const varianceKey=!resumed && paired===null && study===null && "id" in req &&
        url.searchParams.get("snapshot")===snapshot.id ? url.searchParams.get("variance") : null;
      setVariance(varianceKey);
      if(varianceKey===null)url.searchParams.delete("variance");
      const directionKey=!resumed && paired===null && study===null && varianceKey===null && "id" in req &&
        url.searchParams.get("snapshot")===snapshot.id ? url.searchParams.get("direction") : null;
      setDirection(directionKey);
      if(directionKey===null)url.searchParams.delete("direction");
      setChart(resumed ? view : undefined);
      if (!resumed) chartLink(url);
      setData(next);
      setChosen(resumed ?? legs.find(l => l.reasons.length) ?? legs.find(l => l.instrument.strike === atm) ?? legs[0]);
      setEntries(save(snapshot));
      url.searchParams.set("snapshot",snapshot.id);
      window.history.replaceState(window.history.state,"",url);
    } catch (e) {
      if (controller === current.current) setError(controller.signal.aborted ? "Engine request timed out." :
        e instanceof Error && e.name === "Error" ? e.message : "Cannot reach the local engine.");
    } finally {
      clearTimeout(timeout);
      if (current.current === controller) setBusy(false);
    }
  }, []);
  useEffect(() => {
    const id = new URL(window.location.href).searchParams.get("snapshot");
    // Defer the initial capture until mount commits so a discarded mount cannot issue a POST.
    const frame = requestAnimationFrame(() => { void fetchSnapshot(id === null ? first : { id }); });
    return () => { cancelAnimationFrame(frame); current.current?.abort(); current.current = null; };
  }, [fetchSnapshot]);
  const load = (req: Request) => {
    setBusy(true);
    setError("");
    void fetchSnapshot(req);
  };
  const c = data?.snapshot.chain;
  const blocked = busy || !!error;
  const fault = c?.legs.find(l => l.reasons.length);
  const reload = () => { if (c) void load({ cycle:c.cycle, scenario:"recovered" }); };
  return <main className={"mn" + (light ? " mn-light" : "")}>
    <header className="mn-header">
      <div className="mn-brand">
        <span className="mn-logo" aria-hidden="true"/>
        <div>MONUMENT<small>Powered by FES</small></div>
      </div>
      <span className="mn-mode"><LockKeyhole size={13}/> Synthetic replay · Execution disabled</span>
      <div className="mn-actions">
        <a href="/" target="_blank" rel="noopener noreferrer" title="Open FES Research in a new tab">
          FES Research <ArrowUpRight size={14}/></a>
        <button aria-label="Toggle theme" onClick={() => setLight(v => !v)}>
          {light ? <Moon size={16}/> : <Sun size={16}/>}</button>
      </div>
    </header>
    {error && <div role="alert" className="mn-error">{error}
      <button onClick={() => load(last.current)}>Retry</button>
      <button onClick={() => load(first)}>Open fresh fixture</button></div>}
    {busy && <div role="status" className="mn-error">Opening local replay…</div>}
    {c && data && chosen && !blocked && <>
      <div className="mn-tape">
        <Field title="NIFTY 50" value={price(c.spot.value)} note="Index spot"/>
        <Field title="Futures" value={price(c.future.value)} note={day(c.future_expiry)} />
        <Field title="Basis" value={price(c.basis)} note="Points"/>
        <Field title="India VIX" value={price(c.vix.value)} note="Index points"/>
        <Field title="OI put / call" value={price(c.pcr,3)} note={c.pcr_reason ? reason(c.pcr_reason) : "Full expiry"}/>
        <Field title="Replay cutoff" value={clock(c.cutoff) + " UTC"} note={day(c.cutoff)}/>
      </div>
      <div className="mn-work">
        <section className="mn-board">
          <div className="mn-toolbar">
            <h1>Option chain</h1>
            <label className="mn-control">
              <select aria-label="Expiry" value={c.cycle}
                onChange={e => load({ cycle:e.target.value as Cycle, scenario:c.scenario })}>
                {Object.entries(data.profile.expiries).map(([cycle,s]) =>
                  <option key={cycle} value={cycle}>{day(s)} · {cycle}</option>)}
              </select><ChevronDown size={14}/>
            </label>
            <label className="mn-control">
              <select aria-label="Strikes" value={count} onChange={e => {
                setCount(Number(e.target.value)); setChosen(c.legs.find(l => l.instrument.strike === c.atm) ?? c.legs[0]);
              }}>
                {[7,11,21].map(n => <option key={n} value={n}>{n} strikes</option>)}
              </select><ChevronDown size={14}/>
            </label>
            <button className="mn-b-open" disabled={!c.analysis_ready} onClick={()=>setBreadth("")}>Market breadth</button>
            <button className="mn-b-open" disabled={!c.analysis_ready} onClick={()=>setCorrelation("")}>Correlation lab</button>
            <button className="mn-b-open" onClick={()=>setDirection("")}>Direction study</button>
            <button className="mn-b-open" onClick={()=>setVariance("")}>Variance study</button>
            <div className="mn-tabs">{["Market","Greeks"].map((item,i) =>
              <button key={item} aria-pressed={greeks === !!i} onClick={() => setGreeks(!!i)}>{item}</button>)}</div>
          </div>
          <div className="mn-status" data-good={c.analysis_ready} role="status">
            <strong>{c.analysis_ready ? "Analysis ready" : "Analysis blocked"}</strong>
            <span>{c.usable}/{c.expected} usable · {c.received} received</span>
            {fault && <span>{fault.instrument.strike} {fault.instrument.side} · {reason(fault.reasons[0])}
              {fault.age_ms != null && " · " + price(fault.age_ms/1000,1) + " s"}</span>}
            {fault && <button onClick={reload}><RotateCcw size={13}/> Restore quotes</button>}
          </div>
          <Grid chain={c} count={count} greeks={greeks} chosen={chosen} select={leg => {
            setChosen(leg);
            if (window.innerWidth < 980) document.getElementById("mn-contract")?.scrollIntoView({ block:"start" });
          }}/>
          <div className="mn-caption">{greeks ? "Spot Greeks · Theta per day · Vega and rho per percentage point" :
            "OI change, bid / ask size and quote time (UTC) below each value."} Nearest strike wins, ties go lower.</div>
        </section>
        <Inspector leg={chosen} chain={c} id={data.snapshot.id} onStudy={() => setPanel("surface")} onChart={() => setChart({
          name:chosen.instrument.contract, side:chosen.instrument.side, underlying:"spot", width:1, zoom:30,
        })}/>
      </div>
    </>}
    {c && data && !blocked && <footer className="mn-footer">
      <label className="mn-control">
        <select aria-label="Replay scenario" value={c.scenario}
          onChange={e => load({ cycle:c.cycle, scenario:e.target.value as Scenario })}>
          {Object.entries(scenarios).map(([id,title]) => <option key={id} value={id}>{title}</option>)}
        </select><ChevronDown size={14}/>
      </label>
      <label className="mn-control mn-history"><History size={14}/>
        <select aria-label="Snapshot history" value={data.snapshot.id}
          onChange={e => load({id:e.target.value})}>
          {entries.map(h => <option key={h.id} value={h.id}>{h.title} · {h.id.slice(0,8)}</option>)}
        </select><ChevronDown size={14}/>
      </label>
      <button className="mn-log-open" onClick={() => setPanel("log")}>Capture log</button>
      <button className="mn-log-open" onClick={() => setPanel("archive")}>NSE reports</button>
      <button className="mn-log-open" onClick={() => setPanel("access")}>Data access</button>
      <span>Max age {c.max_age_ms/1000} s · FYERS {data.profile.fyers}</span>
      <a href={exportUrl(data.snapshot.id)} download><Download size={15}/> Export snapshot</a>
    </footer>}
    {chart && data && !blocked && <ChartReplay anchor={data.snapshot} initial={chart} close={() => {
      setChart(undefined);
      window.history.replaceState(window.history.state,"",chartLink(new URL(window.location.href)));
    }}/>}
    {breadth!==null && data && !blocked &&
      <BreadthLab anchor={data.snapshot} restore={breadth||undefined} close={()=>{
        const url=new URL(window.location.href);
        url.searchParams.delete("breadth");
        window.history.replaceState(window.history.state,"",url);
        setBreadth(null);
      }}/>}
    {correlation!==null && data && !blocked &&
      <CorrelationLab anchor={data.snapshot} restore={correlation||undefined} close={()=>{
        const url=new URL(window.location.href);
        url.searchParams.delete("correlation");
        window.history.replaceState(window.history.state,"",url);
        setCorrelation(null);
      }}/>}
    {direction!==null && data && !blocked && <DirectionStudy restore={direction||undefined} close={()=>{
      const url=new URL(window.location.href);
      url.searchParams.delete("direction");
      window.history.replaceState(window.history.state,"",url);
      setDirection(null);
    }}/>}
    {variance!==null && data && !blocked && <VarianceStudy restore={variance||undefined} close={()=>{
      const url=new URL(window.location.href);
      url.searchParams.delete("variance");
      window.history.replaceState(window.history.state,"",url);
      setVariance(null);
    }}/>}
    {panel === "surface" && data && chosen && !blocked &&
      <VolatilityLab anchor={data.snapshot} selected={chosen} close={() => setPanel(null)}/>}
    {panel === "log" && <CaptureLog close={() => setPanel(null)}/>}
    {panel === "archive" && <Reports close={() => setPanel(null)}/>}
    {panel === "access" && data && <AccessPanel profile={data.profile} cycle={data.snapshot.chain.cycle}
      close={() => setPanel(null)} restored={id => { setPanel(null); load({id}); }}/>}
  </main>;
}
