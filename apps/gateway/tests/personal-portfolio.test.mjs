import test from 'node:test';
import assert from 'node:assert/strict';
import {Readable} from 'node:stream';
import {EventEmitter} from 'node:events';
import {EngineBridge} from '../engine.mjs';
import {allowedRequest} from '../server.mjs';

test('private portfolio uploads require the configured local JSON origin',()=>{
  const request={method:'POST',socket:{remoteAddress:'127.0.0.1'},headers:{host:'127.0.0.1:5274',origin:'http://127.0.0.1:5273','content-type':'application/json'}};
  assert.ok(allowedRequest(request,5273,5274));
  for(const delta of [{origin:''},{origin:'http://localhost:9999'},{'content-type':'text/plain'},{'sec-fetch-site':'cross-site'}]){
    assert.equal(allowedRequest({...request,headers:{...request.headers,...delta}},5273,5274),false);
  }
});
test('bounded portfolio upload rejects excessive declared or streamed JSON before starting an engine',async()=>{
  for(const declared of [true,false]){
    const bridge=new EngineBridge();
    bridge.start=()=>assert.fail('oversize requests must end at gateway');
    const req=Readable.from([Buffer.alloc(declared?0:5000001)]);req.method='POST';req.headers=declared?{'content-length':'5000001'}:{};
    const res=new EventEmitter();let status,body;
    res.writeHead=code=>{status=code;};res.end=text=>{body=JSON.parse(text);};
    await bridge.forward(req,res,'/api/portfolio/personal/upload');
    assert.equal(status,413);assert.match(body.error,/3.5 MB/);
  }
});
