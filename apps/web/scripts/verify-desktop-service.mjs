import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {randomBytes} from 'node:crypto';
import {once} from 'node:events';
import {readFile} from 'node:fs/promises';
import {createInterface} from 'node:readline';
import {PassThrough} from 'node:stream';
import {fileURLToPath} from 'node:url';
import test from 'node:test';
import {parseLaunch,runDesktop} from './desktop-service.mjs';
import {openPreview} from './serve-built.mjs';

const entry=fileURLToPath(new URL('./desktop-service.mjs',import.meta.url));
const build=(await readFile(new URL('../dist/server/BUILD_ID',import.meta.url),'utf8')).trim();
const start=()=>({protocol:1,build,nonce:randomBytes(16).toString('hex')});

function launch(command) {
  const child=spawn(process.execPath,[entry],{windowsHide:true,stdio:['pipe','pipe','pipe']});
  const exited=once(child,'exit');
  const messages=createInterface({input:child.stdout});
  let err='';
  child.stderr.on('data',b=>{err+=b.toString();});
  child.stdin.on('error',()=>{});
  child.stdin.write(command);
  return {child,exited,messages,err:()=>err};
}

test('Private launch accepts only the current build and one bounded challenge',()=>{
  const valid=start();
  assert.equal(parseLaunch(JSON.stringify(valid),build),valid.nonce);
  for(const change of [{protocol:0},{nonce:'abc'},{nonce:[valid.nonce]},{port:5273},{build:build+'0'},
      {provider:'fyers'},{root:'C:/'},{execution:true},{nonce:'x'.repeat(300)}])
    assert.throws(()=>parseLaunch(JSON.stringify({...valid,...change}),build));
});

test('Mismatched build and oversized private message fail before any listener is reported',async()=>{
  for(const command of [JSON.stringify({...start(),build:'other'})+'\n','x'.repeat(257),
      JSON.stringify(start())+'\n'+JSON.stringify(start())+'\n']){
    const p=launch(command);
    const lines=[];
    p.messages.on('line',line=>lines.push(line));
    p.child.stdin.end();
    assert.equal((await p.exited)[0],1);
    assert.deepEqual(lines,[]);
    assert.match(p.err(),/Desktop service unavailable/);
  }
});

test('Independent server proves both entries, engine identity, capture and owned shutdown', {timeout:120000},async()=>{
  const spec=start();
  const p=launch(JSON.stringify(spec)+'\r\n');
  let info;
  try {
    const [line]=await Promise.race([once(p.messages,'line'),p.exited.then(()=>{throw Error(p.err());})]);
    info=JSON.parse(line);
    const {nonce,...publicInfo}=info;
    assert.equal(nonce,spec.nonce);
    assert.equal(info.pid,p.child.pid);
    assert.equal(info.execution,'disabled');
    assert.equal(info.build,build);
    assert.equal(info.protocol,1);
    assert.equal(info.mode,'synthetic');
    assert.match(info.profile,/^monument-preview-[a-zA-Z0-9]+$/);
    const receipt=JSON.parse(await readFile(new URL('../../../outputs/verification/'+info.profile+
      '/desktop-ready.json',import.meta.url),'utf8'));
    assert.deepEqual(receipt,publicInfo);
    assert.equal(new Set([info.port,info.callback,info.enginePort]).size,3);
    const origin='http://127.0.0.1:'+info.port;
    const api='/integrations/engine/api/research/monument';
    for(const path of ['/','/monument'])assert.equal((await fetch(origin+path)).status,200);
    assert.equal((await fetch(origin+'/integrations/engine/api/paper/deployments')).status,403);
    assert.equal((await fetch('http://127.0.0.1:'+info.enginePort+'/api/research/monument/profile')).status,403);
    assert.equal((await fetch('http://127.0.0.1:'+info.callback+'/internal/paper-feed')).status,403);
    const captured=await fetch(origin+api+'/snapshots',{method:'POST',
      headers:{Origin:origin,'Content-Type':'application/json'},
      body:JSON.stringify({provider:'synthetic-v1',cycle:'weekly',scenario:'fresh'})});
    assert.equal(captured.status,200);
    const {chain,id}=await captured.json();
    assert.equal(chain.usable,42);
    assert.equal(chain.execution,'disabled');
    console.log('Desktop service',JSON.stringify({...publicInfo,id}));
  }finally{
    p.child.stdin.end();
    const [code]=await p.exited;
    assert.equal(code,0,p.err());
  }
  for(const port of [info.port,info.callback,info.enginePort])
    await assert.rejects(fetch('http://127.0.0.1:'+port+'/',{signal:AbortSignal.timeout(3000)}),
      e=>['ECONNREFUSED','UND_ERR_SOCKET','ECONNRESET'].includes(e.cause?.code));
  const closed=JSON.parse(await readFile(new URL('../../../outputs/verification/'+info.profile+
    '/desktop-closed.json',import.meta.url),'utf8'));
  assert.equal(closed.pid,info.pid);
  assert.equal(closed.outcome,'owner-stopped');
  assert.ok(closed.durationMs>=info.readyMs && closed.nodePeakKiB>0);
});

test('A second owner command cannot change a running profile', {timeout:120000},async()=>{
  const p=launch(JSON.stringify(start())+'\n');
  try{
    const [line]=await Promise.race([once(p.messages,'line'),p.exited.then(()=>{throw Error(p.err());})]);
    const info=JSON.parse(line);
    p.child.stdin.write(JSON.stringify(start())+'\n');
    assert.equal((await p.exited)[0],1);
    const closed=JSON.parse(await readFile(new URL('../../../outputs/verification/'+info.profile+
      '/desktop-closed.json',import.meta.url),'utf8'));
    assert.equal(closed.outcome,'invalid-owner');
    assert.equal(closed.pid,p.child.pid);
    console.log('Invalid owner',info.profile);
  }finally{p.child.stdin.end();}
});

test('Engine loss ends the session without replacing the engine or reusing a listener',{timeout:120000},async()=>{
  const input=new PassThrough(), output=new PassThrough();
  const messages=createInterface({input:output});
  let owner;
  const line=once(messages,'line');
  const done=runDesktop(input,output,async()=>{
    owner=await openPreview();
    return owner;
  });
  try{
    input.write(JSON.stringify(start())+'\n');
    const [value]=await Promise.race([line,done]);
    const info=JSON.parse(value);
    assert.equal(info.enginePid,owner.engine.runtimePid);
    // Close only the Python stdin inherited by this test's own child.
    owner.engine.child.stdin.end();
    await assert.rejects(done,/engine lost/);
    const result=JSON.parse(await readFile(owner.profile+'/desktop-closed.json','utf8'));
    assert.equal(result.outcome,'engine-lost');
    assert.equal(owner.engine.child,null);
    for(const port of [info.port,info.callback,info.enginePort])
      await assert.rejects(fetch('http://127.0.0.1:'+port+'/',{signal:AbortSignal.timeout(3000)}),
        e=>['ECONNREFUSED','UND_ERR_SOCKET','ECONNRESET'].includes(e.cause?.code));
    console.log('Engine loss',info.profile);
  }finally{input.end();messages.close();}
});
