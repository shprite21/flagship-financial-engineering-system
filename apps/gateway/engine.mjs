import {spawn} from 'node:child_process';
import {randomBytes} from 'node:crypto';
import {existsSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');

// Pass only runtime locations, compute settings and explicit FES profile paths.
// Provider reads that still live in the private Python service are named individually.
const runtime = new Set([
  'PATH','PATHEXT','SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP','TMPDIR','LANG','LC_ALL','TZ',
  'USERPROFILE','HOME','APPDATA','LOCALAPPDATA','PROGRAMDATA','PROGRAMFILES','PROGRAMFILES(X86)',
  'SYSTEMDRIVE','HOMEDRIVE','HOMEPATH','PROCESSOR_ARCHITECTURE','NUMBER_OF_PROCESSORS',
  'OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS',
  'CVXPY_DEFAULT_CANON_BACKEND','CUDA_VISIBLE_DEVICES','CUDA_PATH','CUDA_HOME','CUBLAS_WORKSPACE_CONFIG',
  'Q_FLAGSHIP_DATA','Q_PAPER_DATA','Q_INDIA_DATA','Q_PERSONAL_DATA',
]);
const privateSettings = new Set([
  'ANGEL_API_KEY','ANGEL_CLIENT_CODE','ANGEL_PIN','ANGEL_TOTP_SEED','GROWW_ACCESS_TOKEN','FRED_API_KEY',
  'Q_INTELLIGENCE_TAVILY_API_KEY','Q_INTELLIGENCE_OLLAMA_MODEL','Q_INTELLIGENCE_EMBEDDING_MODEL',
  'Q_GPU_PYTHON','Q_PAPER_PYTHON_IMAGE','Q_PAPER_JAVASCRIPT_IMAGE',
  'SSL_CERT_FILE','SSL_CERT_DIR','REQUESTS_CA_BUNDLE','CURL_CA_BUNDLE',
  'HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','NO_PROXY','http_proxy','https_proxy','all_proxy','no_proxy',
]);

export function engineEnvironment(parent, {token, callback, syntheticOnly}) {
  const env = {};
  for (const [key,value] of Object.entries(parent)) {
    const name = process.platform === 'win32' ? key.toUpperCase() : key;
    if (runtime.has(name) || (!syntheticOnly && privateSettings.has(name))) env[name] = value;
  }
  env.PYTHONNOUSERSITE = '1';
  // Keep private callbacks local while respecting proxy configuration for external reads.
  const bypass = [env.no_proxy ?? env.NO_PROXY,'localhost','127.0.0.1','::1'].filter(Boolean).join(',');
  env.NO_PROXY = bypass;
  if ('no_proxy' in env) env.no_proxy = bypass;
  env.Q_ENGINE_TOKEN = token;
  env.Q_MARKET_GATEWAY_URL = callback || '';
  return env;
}

export class EngineBridge {
  constructor({python=process.env.Q_ENGINE_PYTHON||path.join(root,'apps/engine/.venv/Scripts/python.exe'),cwd=path.join(root,'apps/engine'),syntheticOnly=false}={}) {
    this.syntheticOnly=syntheticOnly;
    this.python=python;this.cwd=cwd;this.child=null;this.pending=null;this.url=null;
    this.token=randomBytes(32).toString('hex');this.failure=null;
  }
  status(){return {state:this.url?'ready':this.pending?'starting':'idle',message:this.failure,workers:1};}
  async start(){
    if(this.url)return this.url;
    if(this.pending)return this.pending;
    if(!existsSync(this.python))throw new Error('Set up the research engine with setup-flagship.ps1, then reconnect.');
    this.failure=null;
    this.pending=new Promise((resolve,reject)=>{
      const env=engineEnvironment(process.env,{
        token:this.token,callback:this.marketGatewayUrl,syntheticOnly:this.syntheticOnly,
      });
      const child=spawn(this.python,['-u','serve.py'],{cwd:this.cwd,windowsHide:true,stdio:['pipe','pipe','pipe'],env});
      this.child=child;let buffer='',settled=false;
      const timer=setTimeout(()=>fail('Research engine startup timed out. Check setup-flagship.ps1.'),60000);
      const fail=message=>{this.failure=message;if(!settled){settled=true;clearTimeout(timer);reject(new Error(message));}this.url=null;child.kill();};
      // Raw subprocess logs stay out of browser payloads and connection credentials.
      child.stderr.on('data',()=>{});
      child.on('error',()=>fail('The research engine could not start. Check the Python environment.'));
      child.on('exit',()=>{if(this.child===child){this.child=null;this.url=null;}if(!settled)fail('Research engine exited during startup. Run setup-flagship.ps1.');});
      child.stdout.on('data',chunk=>{
        buffer+=chunk.toString();if(buffer.length>65536)return fail('Invalid research startup response.');
        const lines=buffer.split('\n');buffer=lines.pop()||'';
        for(const line of lines){
          let message;try{message=JSON.parse(line);}catch{continue;}
          const port=message.q_engine_port;
          if(!settled&&Number.isInteger(port)&&port>0&&port<65536){
            settled=true;clearTimeout(timer);this.runtimePid=message.q_engine_pid;this.url=`http://127.0.0.1:${port}`;resolve(this.url);
          }
        }
      });
    });
    try{return await this.pending;}finally{this.pending=null;}
  }
  async forward(req,res,route){
    const rehearsalProof=req.method==='POST' && route==='/api/research/monument/rehearsal/verify';
    const subscription=req.method==='POST' && route==='/api/research/monument/monitor/subscription';
    const metadataOnly=['/api/research/monument/discovery','/api/research/monument/restore',
      '/api/research/monument/tapes','/api/research/monument/surfaces','/api/research/monument/forecasts',
      '/api/research/monument/attributions','/api/research/monument/breadth','/api/research/monument/correlation',
      '/api/research/monument/variance','/api/research/monument/decisions',
      '/api/research/monument/candidate-rank','/api/research/monument/candidate-rank/restore'].includes(route)
      || /^\/api\/research\/monument\/(forecasts|decisions)\/[0-9a-f]{64}\/reviews$/.test(route)
      || /^\/api\/research\/monument\/candidate-rank\/[0-9a-f]{64}\/review$/.test(route);
    if (route.startsWith('/api/research/monument')) {
      const prefix = '/api/research/monument/snapshots';
      const create = req.method === 'POST' && (route === prefix || metadataOnly || rehearsalProof);
      const read = req.method === 'GET' && (route === '/api/research/monument/profile' ||
        /^\/api\/research\/monument\/tapes\/[0-9a-f]{64}\/(export|frames\/([1-9]|[1-5][0-9]|60))$/.test(route) ||
        /^\/api\/research\/monument\/(surfaces|attributions)\/[0-9a-f]{64}\/export$/.test(route) ||
        /^\/api\/research\/monument\/(forecasts|breadth|correlation|variance|decisions|candidate-rank)\/[0-9a-f]{64}(\/export)?$/.test(route) ||
        route === '/api/research/monument/schedule' || route === '/api/research/monument/coverage' ||
        route === '/api/research/monument/coverage/receipts' ||
        /^\/api\/research\/monument\/coverage\/as-of\/\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?Z$/.test(route) ||
        route === '/api/research/monument/monitor' ||
        /^\/api\/research\/monument\/monitor\/export\/[a-f0-9]{64}$/.test(route) ||
        (route.startsWith(prefix + '/') && /^[0-9a-f]{64}(\/export|\/history\/[A-Z0-9._:-]{1,72})?$/.test(route.slice(prefix.length + 1))));
      if (!create && !read && !subscription) {
        res.writeHead(404, {'Content-Type':'application/json','Cache-Control':'no-store'});
        res.end(JSON.stringify({error:'Unknown Monument route.'}));
        return;
      }
    }
    if(!/^\/api\/(research|portfolio|evidence|health|paper)(\/|$)/.test(route))throw new Error('Unknown research route.');
    const controller=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),route.startsWith('/api/portfolio/analyze')?30*60*1000:180000);
    res.once('close',()=>controller.abort());
    try{
      const chunks=[];let bytes=0;
      const tooLarge=()=>{
        const error=metadataOnly?'Monument selection exceeds 1024 bytes.':subscription?'Capture subscription exceeds 1024 bytes.':
          rehearsalProof?'Rehearsal export exceeds 512,000 bytes.':
          'Request exceeds 5 MB. Split the statement by period and upload files up to 3.5 MB.';
        res.writeHead(413,{'Content-Type':'application/json','Cache-Control':'no-store'});
        res.end(JSON.stringify({error}));
      };
      const limit=subscription||metadataOnly?1024:rehearsalProof?512_000:5_000_000;
      if(Number(req.headers['content-length'])>limit)return tooLarge();
      for await(const chunk of req){bytes+=chunk.length;if(bytes>limit)return tooLarge();chunks.push(chunk);}
      const url=await this.start();
      const response=await fetch(url+route,{method:req.method,headers:{'x-q-engine-token':this.token,
        ...(subscription?{Origin:req.headers.origin}:{}),...(req.method==='GET'?{}:{'Content-Type':'application/json'})},
        body:req.method==='GET'?undefined:Buffer.concat(chunks),signal:controller.signal,redirect:'error'});
      const headers={'Content-Type':response.headers.get('content-type')||'application/json','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'};
      if(response.headers.has('content-disposition'))headers['Content-Disposition']=response.headers.get('content-disposition');
      res.writeHead(response.status,headers);
      if(response.body)for await(const chunk of response.body){if(!res.write(chunk))await new Promise((resolve,reject)=>{const clean=()=>{res.off('drain',drain);res.off('close',close);};const drain=()=>{clean();resolve();};const close=()=>{clean();reject(new Error('Client disconnected'));};res.once('drain',drain);res.once('close',close);});}
      res.end();
    }finally{clearTimeout(timeout);}
  }
  async history(symbol,source){
    const url=await this.start();
    const response=await fetch(url+'/api/research/market-history?'+new URLSearchParams({symbol,source}),{headers:{'x-q-engine-token':this.token},signal:AbortSignal.timeout(60000)});
    const body=await response.json();
    if(!response.ok)throw new Error(typeof body.detail==='string'?body.detail:'Research history unavailable.');
    return body;
  }
  stop(){const child=this.child;if(child){child.stdin.end();const timer=setTimeout(()=>child.kill(),6500);timer.unref();child.once('exit',()=>clearTimeout(timer));}this.child=null;this.url=null;this.runtimePid=null;}
}
