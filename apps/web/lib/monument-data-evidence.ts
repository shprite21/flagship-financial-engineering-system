import { z } from "zod";

export const UPSTOX_RECEIPT_LIMIT=16_384;
const id=z.string().regex(/^[0-9a-f]{64}$/);
const count=z.number().int().safe().nonnegative().max(1_000_000);
const utc=z.string().datetime({offset:true}).regex(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)$/);
const normalizeClock=(s:string)=>s.slice(0,19)+s.slice(19).replace(/(?:Z|\+00:00)$/,"").slice(1).padEnd(6,"0");

const receipt=z.object({
  schema:z.literal("upstox-owner-private-nifty-rest-receipt-v1"),
  classification:z.enum(["synthetic-golden","private-live-rest-response"]),
  provider:z.literal("upstox"),scope:z.literal("owner-private"),endpoint:z.literal("GET /v2/option/chain"),
  expiry:z.string().date(),request_started_at:utc,received_at:utc,
  clock:z.literal("local_http_receipt_only"),exchange_event_time:z.literal(false),exchange_sequence:z.literal(false),
  identity_reconciled:z.literal(true),authorization:z.enum(["golden_fixture_only","http_response_accepted"]),
  execution:z.literal("disabled"),snapshot_id:id,
  counts:z.object({
    contract_master:count,strikes:count,contracts_observed:count,absent_legs:count,two_sided_books:count,
    unavailable_books:count,locked_books:count,crossed_books:count,master_unseen_contracts:count,
  }).strict(),
}).strict().refine(r=>
  (r.classification==="synthetic-golden")===(r.authorization==="golden_fixture_only")&&
  normalizeClock(r.request_started_at)<=normalizeClock(r.received_at)&&
  r.counts.contracts_observed+r.counts.master_unseen_contracts===r.counts.contract_master&&
  r.counts.contracts_observed+r.counts.absent_legs===2*r.counts.strikes&&
  r.counts.two_sided_books+r.counts.unavailable_books+r.counts.locked_books+r.counts.crossed_books===r.counts.contracts_observed);

export type UpstoxReceipt=z.infer<typeof receipt>;

/** A selected redacted summary is parsed in memory. It never becomes authority or price data. */
export async function readUpstoxReceipt(file:Blob):Promise<UpstoxReceipt>{
  if(file.size===0||file.size>UPSTOX_RECEIPT_LIMIT)throw Error("Use a redacted receipt up to 16 KB.");
  const text=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
  const data=JSON.parse(text);
  // CLI summaries contain only ASCII strings, booleans and integer counts.
  // Check for overwritten duplicate fields before using JSON.parse's result.
  const compact=text.replace(/("(?:\\.|[^"\\])*")|\s+/g,(_match,quoted)=>quoted??"");
  if(compact!==JSON.stringify(data))throw Error("Ambiguous receipt JSON.");
  return receipt.parse(data);
}
