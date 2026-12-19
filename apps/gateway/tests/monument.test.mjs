import test from 'node:test';
import assert from 'node:assert/strict';
import {EngineBridge,engineEnvironment} from '../engine.mjs';
import {captureRelay} from '../capture-stream.mjs';

test('Engine settings exclude unrelated credentials and isolate the synthetic profile', () => {
  const parent = {
    Q_ENGINE_TOKEN:'untrusted', Q_MARKET_GATEWAY_URL:'untrusted',
    Q_FLAGSHIP_DATA:'fixture', Q_PERSONAL_DATA:'fixture-private', Q_PAPER_DATA:'fixture-paper',
    Q_INDIA_DATA:'fixture-india', PATH:'python', SYSTEMROOT:'os', OMP_NUM_THREADS:'1',
    PYTHONPATH:'outside', PYTHONSTARTUP:'outside', PYTHONNOUSERSITE:'0', NODE_OPTIONS:'outside',
    FYERS_ACCESS_TOKEN:'outside',ALPACA_PAPER_SECRET_KEY:'outside',OPENAI_API_KEY:'outside',
    AWS_ACCESS_KEY_ID:'outside',Q_SOME_NEW_SECRET:'outside',UNRELATED:'outside',
    ANGEL_PIN:'provider',ANGEL_TOTP_SEED:'provider',GROWW_ACCESS_TOKEN:'provider',
    FRED_API_KEY:'provider',Q_INTELLIGENCE_TAVILY_API_KEY:'provider',Q_GPU_PYTHON:'gpu',
    HTTPS_PROXY:'proxy',NO_PROXY:'internal.test',
  };
  const owner={token:'owner',callback:'http://127.0.0.1:5274'};
  const normal=engineEnvironment(parent,owner);
  const preview=engineEnvironment(parent,{...owner,syntheticOnly:true});
  for(const settings of [normal,preview]){
    assert.equal(settings.Q_ENGINE_TOKEN,owner.token);
    assert.equal(settings.Q_MARKET_GATEWAY_URL,owner.callback);
    assert.equal(settings.PYTHONNOUSERSITE,'1');
    for(const name of ['Q_FLAGSHIP_DATA','Q_PAPER_DATA','Q_PERSONAL_DATA','Q_INDIA_DATA','PATH','SYSTEMROOT','OMP_NUM_THREADS'])
      assert.equal(settings[name],parent[name]);
    assert.ok(!Object.values(settings).includes('outside'));
    assert.ok(settings.NO_PROXY.split(',').includes('127.0.0.1'));
  }
  for (const key of ['ANGEL_PIN','ANGEL_TOTP_SEED','GROWW_ACCESS_TOKEN','FRED_API_KEY',
    'Q_INTELLIGENCE_TAVILY_API_KEY','Q_GPU_PYTHON','HTTPS_PROXY']) {
    assert.equal(normal[key],parent[key]);
    assert.ok(!(key in preview));
  }
  assert.ok(normal.NO_PROXY.includes('internal.test'));
  assert.equal(parent.Q_ENGINE_TOKEN,'untrusted');
});

test('Capture relay rejects a wrong protocol, a stale owner or any non-loopback destination',()=>{
  const request = {
    method:'GET', url:'/integrations/engine/api/research/monument/monitor/stream',
    socket:{remoteAddress:'127.0.0.1'},
    headers:{host:'localhost:5273',origin:'http://localhost:5273',upgrade:'websocket',
      'sec-websocket-key':'A'.repeat(22)+'==','sec-websocket-version':'13'},
  };
  const engine={token:'private',url:'http://127.0.0.1:70000',child:{exitCode:null,signalCode:null}};
  for(const vite of [true,false]){
    const relay=captureRelay(engine,{vite});
    function code(protocol){
      request.headers['sec-websocket-protocol']=protocol+', grant.'+'0'.repeat(64);
      let status;
      const socket={on(){},end(text){status=text.split(' ')[1];},destroySoon(){}};
      relay.upgrade(request,socket,Buffer.alloc(0),5273);
      return status;
    }
    const app='monument.watch.v1',dev='vite.'+app;
    assert.equal(code(vite?app:dev),'403');
    for(const url of ['http://127.0.0.1:70000','http://other.invalid:80','http://127.0.0.1:80/path']){
      engine.url=url;
      assert.equal(code(vite?dev:app),'503');
    }
    engine.url='http://127.0.0.1:5274';
    engine.child.exitCode=0;
    assert.equal(code(vite?dev:app),'503');
    engine.child.exitCode=null;
  }
});

test('Monument exposes no orders, mutations of retained chains or unknown paths', async () => {
  const bridge = new EngineBridge();
  bridge.start = () => assert.fail('rejected before starting the engine');
  const prefix = '/api/research/monument/snapshots', id = 'a'.repeat(64);
  for (const [method, route] of [
    ['POST', '/api/research/monument/schedule'], ['GET', '/api/research/monument/schedule?start=1'],
    ['GET', '/api/research/monument/schedule/start'],
    ['POST', '/api/research/monument/monitor'], ['GET', '/api/research/monument/monitor?restart=1'],
    ['GET', '/api/research/monument/monitor/log'],
    ['GET', '/api/research/monument/monitor/stream'], ['POST', '/api/research/monument/monitor/stream'],
    ['GET', '/api/research/monument/monitor/subscription'],
    ['POST', '/api/research/monument/monitor/subscription?cursor=3'],
    ['GET', '/api/research/monument/monitor/export/bad'],
    ['GET', '/api/research/monument/monitor/export/'+id+'?live=1'],
    ['POST', '/api/research/monument/monitor/export/'+id],
    ['POST', '/api/research/monument/coverage'], ['GET', '/api/research/monument/coverage?raw=true'],
    ['GET', '/api/research/monument/coverage/receipts?raw=1'],
    ['GET', '/api/research/monument/coverage/as-of/2026-12-08'],
    ['POST', '/api/research/monument/coverage/as-of/2026-12-08T00:00:00Z'],
    ['GET', '/api/research/monument/coverage/as-of/2026-12-08T00:00:00Z?token=1'],
    ['POST', '/api/research/monument/orders'], ['GET', prefix], ['DELETE', prefix+'/'+id],
    ['GET', prefix+'/bad'], ['GET', prefix+'/'+id+'?live=1'], ['POST', prefix+'/'+id+'/export'],
    ['GET', prefix+'/'+id+'/orders'], ['PUT', prefix], ['GET', '/api/research/monument/profile?mode=live'],
  ]) {
    let code;
    await bridge.forward({method}, {writeHead(n) {code=n;}, end() {}}, route);
    assert.equal(code, 404);
  }
});

for(const study of ['breadth','correlation','variance','direction','momentum'])test(study+' accepts only bounded study selections and scoped reads',async()=>{
  const bridge=new EngineBridge();
  bridge.start=()=>assert.fail('unexpected engine request');
  const path='/api/research/monument/'+study, stored=path+'/'+'b'.repeat(64);
  const response={once(){},writeHead(status){this.status=status;},end(){}};
  for(const [method,url] of [['GET',path],['POST',stored],['GET',stored+'/orders'],
    ['GET',stored+'?raw=1'],['GET',stored+'/export?live=true'],['POST',path+'/import']]){
    await bridge.forward({method},response,url);
    assert.equal(response.status,404);
  }
  for(const req of [{headers:{'content-length':'1025'}},
    {headers:{},async *[Symbol.asyncIterator](){yield Buffer.alloc(1024);yield Buffer.alloc(1);}}]){
    await bridge.forward({method:'POST',...req},response,path);
    assert.equal(response.status,413);
  }
});

test('Decision replay review accepts bounded synthetic references, never order paths',async()=>{
  const bridge=new EngineBridge();
  bridge.start=()=>assert.fail('unexpected engine request');
  const path='/api/research/monument/decisions', id='d'.repeat(64);
  const response={once(){},writeHead(status){this.status=status;},end(){}};
  for(const [method,suffix] of [['GET',''],['POST','/'+id],['POST','/'+id+'/orders'],
    ['POST','/bad/reviews'],['POST','/'+id+'/reviews?provider=live'],['GET','/'+id+'/export?raw=1'],
    ['DELETE','/'+id],['POST','/import']]){
    await bridge.forward({method},response,path+suffix);
    assert.equal(response.status,404);
  }
  for(const suffix of ['', '/'+id+'/reviews']){
    await bridge.forward({method:'POST',headers:{'content-length':'1025'}},response,path+suffix);
    assert.equal(response.status,413);
  }
});
