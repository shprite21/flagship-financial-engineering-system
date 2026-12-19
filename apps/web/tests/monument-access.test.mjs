import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {restoreSelection, previewAccess} from '../lib/monument.ts';

test('restore sends only the selection and the original file digest',async()=>{
  const id='a'.repeat(64);
  const inputs={provider:'synthetic-v1',cycle:'weekly',scenario:'crossed',rights:'synthetic-local-export'};
  const body={schema_version:1,inputs,result:{execution:'disabled'},private:'local-only'};
  const raw=JSON.stringify({id,body})+'\n';
  const file_sha256=createHash('sha256').update(raw).digest('hex');
  assert.deepEqual(await restoreSelection(new Blob([raw])),
    {id,provider:'synthetic-v1',cycle:'weekly',scenario:'crossed',file_sha256});
  for(const change of [{provider:'fyers'},{cycle:'bad'},{rights:'unverified'}]){
    const bad={id,body:{...body,inputs:{...inputs,...change}}};
    await assert.rejects(restoreSelection(new Blob([JSON.stringify(bad)])));
  }
  await assert.rejects(restoreSelection(new Blob([new Uint8Array(8000001)])),/8 MB/);
  await assert.rejects(restoreSelection(new Blob([new Uint8Array([255])])));
});

test('discovery fails closed on a live flag, changed expiry, plan or link',async t=>{
  const query={symbol:'NSE:NIFTY50-INDEX',strikecount:20,greeks:1,timestamp:''};
  const plan={provider:'fyers',usage:'restricted',reviewed:'2026-12-17',
    terms:'https://fyers.in/terms-and-conditions-api',reason:'Restricted',account:'unverified',
    plan:'unverified',evidence:'synthetic-v1',execution:'disabled',network_requests:0,
    method:'GET',endpoint:'/data/options-chain-v3',nearest:query,selected:{...query,timestamp:'1797588000'},
    expiry_date:'18-12-2026',requested_legs:82,fixture_legs:42,observed_provider_legs:null};
  let change={};
  t.mock.method(globalThis,'fetch',async()=>Response.json({...plan,...change}));
  const load=()=>previewAccess({expiries:{weekly:'2026-12-18T10:00:00Z'}},'weekly',20,new AbortController().signal);
  assert.deepEqual(await load(),plan);
  for(change of [{execution:'enabled'},{expiry_date:'17-12-2026'},{terms:'https://example.invalid/'},
    {plan:'Standard'},{network_requests:1},{requested_legs:84},{observed_provider_legs:0},{selected:query}]){
    await assert.rejects(load());
  }
});
