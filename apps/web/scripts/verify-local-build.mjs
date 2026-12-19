// Run after the normal Sites production build. All injected services are offline.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {randomBytes} from 'node:crypto';
import {once} from 'node:events';
import {readFile} from 'node:fs/promises';
import {createServer, request} from 'node:http';
import {createInterface} from 'node:readline';
import test from 'node:test';
import {fileURLToPath} from 'node:url';
import {serveBuilt} from './serve-built.mjs';

function probe(origin, path, headers = {}, method = 'GET') {
  return new Promise((resolve, reject) => {
    const req = request(origin, {path, headers, method, agent:false}, res => {
      res.resume();
      res.on('end', () => resolve(res.statusCode));
    });
    req.on('upgrade', (_res, socket) => { socket.destroy(); reject(new Error('Unexpected upgrade')); });
    req.on('error', reject);
    req.setTimeout(5000, () => req.destroy(new Error('Local probe timed out')));
    req.end();
  });
}

async function open(port = 0) {
  const engine = {token:randomBytes(32).toString('hex'), status:() => ({state:'offline'}),
    stop() { this.stopped = true; }};
  const market = {history:async symbol => ({symbol, source:'fixture'})};
  const server = await serveBuilt({port,services:{engine,market,codex:{stop(){}}}});
  return {...server, engine, callback:'http://127.0.0.1:' + server.callbackPort};
}

test('Built document and exact public assets are available without the developer proxy', async t => {
  const app = await open();
  t.after(app.close);
  for (const path of ['/', '/?page=Research%20evidence', '/monument?snapshot=invalid']) {
    const response = await fetch(app.origin + path);
    assert.equal(response.status, 200);
    assert.equal(response.headers.get('cache-control'),'no-store');
    assert.equal(response.headers.get('x-frame-options'),'DENY');
    const html = await response.text();
    assert.ok(html.includes('</html>') && !html.includes('@vite/client') && !html.includes(app.engine.token));
    const asset = html.match(/"(\/_next\/static\/[^"]+?\.(?:js|css))"/)?.[1];
    assert.ok(asset);
    const chunk = await fetch(app.origin + asset);
    assert.equal(chunk.status, 200);
    assert.match(chunk.headers.get('cache-control'), /immutable/);
    await chunk.arrayBuffer();
  }
  for (const file of ['monument.png','favicon.svg','persistence-8d8e5f32.json']) {
    const body = Buffer.from(await (await fetch(app.origin+'/'+file)).arrayBuffer());
    assert.deepEqual(body, await readFile(new URL('../public/'+file,import.meta.url)));
  }
  const response = await fetch(app.origin + '/integrations/flagship/status');
  assert.equal(response.headers.get('cache-control'),'no-store');
  assert.deepEqual(await response.json(),{engine:{state:'offline'},liveOrderSubmission:false});
  assert.equal(app.engine.marketGatewayUrl,app.callback);
});

test('Only the private callback can reach approved engine reads with the owner token', async t => {
  const app = await open();
  t.after(app.close);
  const endpoint = '/internal/market-history?symbol=TEST';
  const trusted = {'x-q-engine-token':app.engine.token};
  const response = await fetch(app.callback + endpoint,{headers:trusted});
  assert.deepEqual(await response.json(), {symbol:'TEST',source:'fixture'});
  assert.equal(await probe(app.callback, endpoint),403);
  assert.equal(await probe(app.callback, '/integrations/flagship/status'),403);
  assert.equal(await probe(app.callback, '/internal/../flagship/status'),403);
  assert.equal(await probe(app.origin, '/integrations' + endpoint),403);
  assert.equal(await probe(app.origin, endpoint, trusted),403);
});

test('Local origin and production file boundaries apply before rendering or dispatch', async t => {
  const app = await open();
  t.after(app.close);
  for (const path of ['/monument','/integrations/flagship/status']) {
    for (const headers of [{Host:'other.invalid'}, {Origin:'https://example.invalid'},
      {'Sec-Fetch-Site':'cross-site'}, {'X-Forwarded-Host':'localhost'}, {'X-Q-Engine-Token':'untrusted'}]) {
      assert.equal(await probe(app.origin,path,headers),403);
    }
  }
  for (const path of ['/.vite/manifest.json','/server/index.js','/vinext-server.json','/.assetsignore',
    '/_next/static/absent.js','/scripts/serve-built.mjs','/internal/paper-feed'])
    assert.equal(await probe(app.origin,path),404);
  for (const path of ['/../server/index.js','/%2e%2e/server','//localhost/','/%2f/%2f','/bad%','/a\\b'])
    assert.equal(await probe(app.origin,path),403);
  assert.equal(await probe(app.origin,'/monument',{},'POST'),405);
  assert.equal(await probe(app.origin,'/integrations/engine/api/research/monument/snapshots',{},'POST'),403);
  assert.equal(await probe(app.origin,'/integrations/events',{Connection:'Upgrade',Upgrade:'websocket'}),404);
});

test('Occupied web port fails without borrowing the listener, shutdown closes both ports', async () => {
  let requests = 0;
  const occupied = createServer((_req,res) => { requests++; res.end(); });
  occupied.listen(0,'127.0.0.1');
  await once(occupied,'listening');
  const port = occupied.address().port;
  try {
    await assert.rejects(open(port), {code:'EADDRINUSE'});
    assert.equal(requests,0);
    assert.ok(occupied.listening);
  } finally {
    await new Promise(resolve => occupied.close(resolve));
  }
  const app = await open(port);
  assert.equal(app.origin,'http://127.0.0.1:'+port);
  await Promise.all([app.close(), app.close()]);
  assert.equal(app.engine.stopped,true);
  for (const url of [app.origin,app.callback]) await assert.rejects(probe(url,'/'),{code:'ECONNREFUSED'});
  await assert.rejects(open(-1),/Invalid local port/);
});

async function checkStream(origin) {
  const base='/integrations/engine/api/research/monument/monitor';
  const subscribe=body=>fetch(origin+base+'/subscription',{
    method:'POST',headers:{Origin:origin,'Content-Type':'application/json'},body:JSON.stringify(body),
  });
  const response=await subscribe({cursor:null});
  assert.equal(response.status,200);
  assert.equal(response.headers.get('cache-control'),'no-store');
  const {grant,frame}=await response.json();
  assert.equal(frame.kind,'snapshot');
  const cursor={...frame.cursor,channel:'0'.repeat(64)};
  assert.equal((await subscribe({cursor})).status,409);
  const oversized=await subscribe({cursor:'x'.repeat(1024)});
  assert.equal(oversized.status,413);
  assert.match((await oversized.json()).error,/1024 bytes/);
  const headers={Origin:origin,Connection:'Upgrade',Upgrade:'websocket',
    'Sec-WebSocket-Key':randomBytes(16).toString('base64'),'Sec-WebSocket-Version':'13',
    'Sec-WebSocket-Protocol':'monument.watch.v1, grant.'+grant};
  const path=base+'/stream';
  for(const extra of [{Origin:'https://example.invalid'},{'X-Q-Engine-Token':'invalid'},
    {'Sec-WebSocket-Protocol':'vite.monument.watch.v1, grant.'+grant},
    {'X-Forwarded-Host':'localhost'}, {Host:'localhost:1'},
    {'Sec-WebSocket-Protocol':'monument.watch.v1'}, {'Sec-Fetch-Site':'cross-site'}])
    assert.equal(await probe(origin,path,{...headers,...extra}),403);
  assert.equal(await probe(origin,path+'?extra=1',headers),404);
  const socket=await new Promise((resolve,reject)=>{
    const req=request(origin,{path,headers,agent:false});
    req.once('upgrade',(res,socket)=>{
      assert.equal(res.headers['sec-websocket-protocol'],'monument.watch.v1');
      assert.ok(!JSON.stringify(res.headers).includes(grant));
      resolve(socket);
    });
    req.once('error',reject);
    req.once('response',r=>{r.resume();reject(new Error('Unexpected '+r.statusCode));});
    req.setTimeout(6000,()=>req.destroy(new Error('No upgrade')));
    req.end();
  });
  socket.on('error',()=>{});
  socket.resume();
  assert.equal(await probe(origin,path,headers),403);
  return {closed:new Promise(resolve=>socket.once('close', resolve))};
}

test('Standalone preview starts a synthetic snapshot, denies account access and drains on EOF', async () => {
  const child = spawn(process.execPath,
    [fileURLToPath(new URL('./serve-built.mjs',import.meta.url)),'--preview'],
    {windowsHide:true, stdio:['pipe','pipe','inherit']});
  const lines = createInterface({input:child.stdout});
  const exited = once(child,'exit');
  let origin, streamClosed;
  try {
    const [line] = await Promise.race([once(lines,'line'),exited.then(() => {throw new Error('No preview');})]);
    const info = JSON.parse(line);
    assert.equal(info.mode,'synthetic preview');
    assert.match(info.url,/^http:\/\/127\.0\.0\.1:\d+\/monument$/);
    origin = new URL(info.url).origin;
    assert.equal(await probe(origin,'/monument'),200);
    assert.equal(await probe(origin,'/integrations/engine/api/paper/deployments'),403);
    assert.equal(await probe(origin,'/integrations/alpaca-paper/account'),403);
    assert.equal(await probe(origin,'/integrations/codex/login',{Origin:origin,'Content-Type':'application/json'},'POST'),403);
    const response = await fetch(origin+'/integrations/engine/api/research/monument/snapshots',{
      method:'POST',headers:{Origin:origin,'Content-Type':'application/json'},
      body:JSON.stringify({cycle:'weekly',scenario:'fresh',provider:'synthetic-v1'}),
      signal:AbortSignal.timeout(70000),
    });
    assert.equal(response.status,200);
    const snapshot = await response.json();
    assert.equal(snapshot.chain.cycle,'weekly');
    assert.match(snapshot.id,/^[0-9a-f]{64}$/);
    streamClosed=await checkStream(origin);
    console.log('Synthetic preview',info.profile,info.build,snapshot.id);
  } finally {
    child.stdin.end();
    assert.equal((await exited)[0],0);
    lines.close();
  }
  await assert.rejects(probe(origin,'/monument'),{code:'ECONNREFUSED'});
  await streamClosed.closed;
});
