// Developer WebView2 owner. One private stdin request, a fresh offline profile, EOF for shutdown.
import {once} from 'node:events';
import {readFile,writeFile} from 'node:fs/promises';
import {basename,join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {openPreview} from './serve-built.mjs';

const buildPath = new URL('../dist/server/BUILD_ID',import.meta.url);
const protocol = 1;

export function parseLaunch(line, build) {
  if (Buffer.byteLength(line)>256 || !/^[A-Za-z0-9_-]{1,100}$/.test(build))
    throw new Error('Invalid launch');
  const value=JSON.parse(line);
  if (!value || Object.keys(value).sort().join(',')!=='build,nonce,protocol' || value.protocol!==protocol ||
      value.build!==build || typeof value.nonce!=='string' || !/^[0-9a-f]{32}$/.test(value.nonce))
    throw new Error('Incompatible launch');
  return value.nonce;
}

async function ready({app,engine},signal) {
  const request=async path=>{
    const response=await fetch(app.origin+path,{signal,redirect:'error',cache:'no-store'});
    if (!response.ok)throw new Error('Runtime unavailable');
    return response;
  };
  for(const route of ['/','/monument']) {
    const page=await request(route);
    if(!page.headers.get('content-type')?.startsWith('text/html') || !(await page.text()).includes('<html'))
      throw new Error('Invalid entry');
  }
  const api='/integrations/engine/api/research/monument';
  const profile=await (await request(api+'/profile')).json();
  const monitor=await (await request(api+'/monitor')).json();
  if(profile.provider!=='synthetic-v1'||profile.execution!=='disabled'||profile.fyers!=='restricted'||
     monitor.schedule?.state!=='idle'||monitor.schedule.sequence!==0||monitor.schedule.head!==null||
     !engine.runtimePid || engine.child?.exitCode!==null)
    throw new Error('Invalid offline profile');
  const ports=[Number(new URL(app.origin).port), app.callbackPort, Number(new URL(engine.url).port)];
  if(new Set(ports).size!==3 || ports.some(port=>!Number.isInteger(port)||port<1||port>65535))
    throw new Error('Invalid local bindings');
  return {port:ports[0],callback:ports[1],enginePort:ports[2],enginePid:engine.runtimePid};
}

export async function runDesktop(input=process.stdin, output=process.stdout, open=openPreview) {
  const started=performance.now();
  const controller=new AbortController();
  const timeout=setTimeout(()=>controller.abort(),85000);
  const stop=()=>controller.abort();
  process.once('SIGINT',stop);
  process.once('SIGTERM',stop);
  const shutdown=new Promise(resolve=>controller.signal.addEventListener('abort',resolve,{once:true}));
  let instance, challenge='', accepted=false, invalid=false, outcome='startup-failed';
  let launch;
  const received=new Promise(resolve=>{launch=resolve;});
  input.setEncoding('utf8');
  const receive=part=>{
    if(accepted || challenge.length+part.length>256){invalid=true;stop();return;}
    challenge+=part;
    if(challenge.includes('\n')){
      if(!/^[^\r\n]*\r?\n$/.test(challenge)){invalid=true;stop();return;}
      accepted=true;
      launch(challenge.trim());
    }
  };
  const broken=()=>{invalid=true;stop();};
  input.on('data',receive).on('error',broken).once('end',stop);
  try {
    const line=await Promise.race([received,shutdown]);
    if(invalid||!accepted||controller.signal.aborted)throw new Error('No owner');
    const build=(await readFile(buildPath,'utf8')).trim();
    const nonce=parseLaunch(line,build);
    instance=await open();
    if(build!==instance.app.build)throw new Error('Changed build');
    const local=await ready(instance,controller.signal);
    clearTimeout(timeout);
    const child=instance.engine.child;
    const lost=once(child,'exit').then(()=>true,()=>true);
    const info={protocol,build,pid:process.pid,profile:basename(instance.profile),
      mode:'synthetic',execution:'disabled',...local,readyMs:Math.round(performance.now()-started)};
    // This receipt contains no challenge, gateway token, user data or broker settings.
    await writeFile(join(instance.profile,'desktop-ready.json'),JSON.stringify(info),{flag:'wx'});
    if(controller.signal.aborted || child.exitCode!==null)throw new Error('Startup interrupted');
    output.write(JSON.stringify({...info,nonce})+'\n');
    const failed=await Promise.race([lost,shutdown.then(()=>false)]);
    outcome=failed?'engine-lost':invalid?'invalid-owner':'owner-stopped';
    if(failed||invalid)throw new Error('Owner channel or engine lost');
  } finally {
    clearTimeout(timeout);
    input.pause();
    input.off('data',receive).off('error',broken).off('end',stop);
    process.off('SIGINT',stop);
    process.off('SIGTERM',stop);
    if(instance){
      const stopping=performance.now();
      await instance.app.close();
      await writeFile(join(instance.profile,'desktop-closed.json'),JSON.stringify({
        protocol,build:instance.app.build,pid:process.pid,outcome,
        durationMs:Math.round(performance.now()-started),drainMs:Math.round(performance.now()-stopping),
        nodePeakKiB:process.resourceUsage().maxRSS,cpuMicroseconds:process.cpuUsage(),
      }),{flag:'wx'});
    }
  }
}

if(process.argv[1]===fileURLToPath(import.meta.url)) {
  runDesktop().catch(()=>{
    console.error('Desktop service unavailable. Check owner, build, loopback and Python readiness.');
    process.exitCode=1;
  });
}
