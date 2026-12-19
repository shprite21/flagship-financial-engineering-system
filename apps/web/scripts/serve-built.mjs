// One browser origin, private callbacks on a distinct ephemeral port, one owned gateway.
// Embeddable by the desktop supervisor. Calling this function does not start a paper account.
import {once} from 'node:events';
import {readFile} from 'node:fs/promises';
import {createServer} from 'node:http';
import {join, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {sendWebResponse, tryServeStatic} from 'vinext/server/prod-server';
import {createGateway} from '../../gateway/server.mjs';
import {EngineBridge} from '../../gateway/engine.mjs';

const host = '127.0.0.1';
const dist = new URL('../dist/', import.meta.url);
const client = fileURLToPath(new URL('client/', dist));
let loadedBuild;

function deny(res, status) {
  res.writeHead(status, {'Content-Type':'application/json', 'Cache-Control':'no-store'});
  res.end(JSON.stringify({error:'Local route unavailable.'}));
}

function localPath(req, origin) {
  const source = req.headers.origin;
  if (req.socket.remoteAddress !== host || 'http://' + req.headers.host !== origin ||
      (source !== undefined && source !== origin) ||
      ![undefined,'same-origin','none'].includes(req.headers['sec-fetch-site']) ||
      ['x-q-engine-token','forwarded','x-forwarded-host','x-forwarded-proto','x-forwarded-for']
        .some(key => key in req.headers)) return null;
  const raw = req.url.split('?')[0];
  if (!raw.startsWith('/') || raw.includes('//') || raw.includes('\\') || raw.includes('#')) return null;
  let decoded;
  try { decoded = decodeURIComponent(raw); } catch { return null; }
  if (decoded.split('/').some(part => part === '.' || part === '..') ||
      /[%\\?#]/.test(decoded) || /%2f/i.test(raw) || [...decoded].some(c => c.charCodeAt(0) < 32))
    return null;
  return raw;
}

function handler(app, gateway, preview) {
  return async (req, res) => {
    res.setHeader('X-Content-Type-Options','nosniff');
    res.setHeader('X-Frame-Options','DENY');
    res.setHeader('Referrer-Policy','no-referrer');
    res.setHeader('Cross-Origin-Resource-Policy','same-origin');
    res.setHeader('Content-Security-Policy',"frame-ancestors 'none'; object-src 'none'; base-uri 'none'");
    const origin = 'http://' + host + ':' + req.socket.localPort;
    try {
      const pathname = localPath(req, origin);
      if (!pathname) return deny(res, 403);
      if (pathname.startsWith('/integrations/')) {
        if (pathname.startsWith('/integrations/internal/')) return deny(res, 403);
        if (preview && !pathname.startsWith('/integrations/engine/api/research/monument/') &&
            !(req.method === 'GET' && ['/integrations/status','/integrations/flagship/status',
              '/integrations/codex/projects','/integrations/market/catalogue'].includes(pathname)))
          return deny(res, 403);
        if (!gateway.listening) return deny(res, 503);
        // Do not proxy to an address that can be rebound after another process exits.
        return await gateway.handleBrowser(req, res);
      }
      if (!['GET','HEAD'].includes(req.method)) return deny(res, 405);
      if ((pathname.startsWith('/_next/static/') && /^[/a-zA-Z0-9_.-]+\.(js|css|woff2?)$/.test(pathname)) ||
          /^\/(favicon\.svg|monument\.png|persistence-[0-9a-f]{8}\.json)$/.test(pathname)) {
        if (await tryServeStatic(req, res, client, pathname, true, undefined, {
          'Cache-Control': pathname.startsWith('/_next/static/') ?
            'public, max-age=31536000, immutable' : 'no-cache',
        })) return;
        return deny(res, 404);
      }
      if (!['/','/monument','/monument/','/index.rsc','/monument.rsc'].includes(pathname)) return deny(res, 404);
      const headers = new Headers();
      for (const key of ['accept','accept-language','rsc','next-url','next-router-state-tree','next-router-prefetch'])
        if (req.headers[key]) headers.set(key, req.headers[key]);
      const response = await app.fetch(new Request(origin + req.url, {method:req.method, headers}));
      if (response.status >= 300 && response.status < 400) {
        const target = response.headers.get('location');
        if (!target || new URL(target, origin).origin !== origin) return deny(res, 403);
      }
      const output = new Response(response.body, response);
      output.headers.set('Cache-Control','no-store');
      await sendWebResponse(output, req, res, true);
    } catch {
      if (res.headersSent) res.destroy();
      else deny(res, 500);
    }
  };
}

async function stop(server) {
  if (!server?.listening) return;
  const closed = once(server, 'close');
  server.close();
  server.closeAllConnections();
  await closed;
}

export async function serveBuilt({port = 5273, services = {}, preview = false} = {}) {
  if (!Number.isInteger(port) || port < 0 || port > 65535) throw new Error('Invalid local port');
  const build = (await readFile(new URL('server/BUILD_ID', dist), 'utf8')).trim();
  if (loadedBuild && loadedBuild !== build) throw new Error('Build changed. Restart the local service.');
  const app = (await import(new URL('server/index.js', dist))).default;
  if (!build || typeof app?.fetch !== 'function') throw new Error('Rebuild the local application');
  loadedBuild = build;
  const engine = services.engine ?? new EngineBridge({syntheticOnly:preview});
  const gateway = createGateway({...services, engine, privateCallbacks:true});
  const server = createServer(handler(app, gateway, preview));
  server.on('upgrade', gateway.upgradeBrowser);
  let closing;
  async function shutdown() {
    gateway.closeStreams();
    await stop(server);
    const child = engine.child;
    const exited = child && child.exitCode === null && child.signalCode === null ? once(child, 'exit') : null;
    await stop(gateway);
    if (exited) await exited;
  }
  const close = () => closing ??= shutdown();
  try {
    gateway.listen(0, host);
    await once(gateway, 'listening');
    server.listen(port, host);
    await once(server, 'listening');
    return {origin:'http://' + host + ':' + server.address().port,
      callbackPort:gateway.address().port, build, closeStreams:gateway.closeStreams, close};
  } catch (error) {
    await close();
    throw error;
  }
}

// A direct invocation permits only a fresh, synthetic preview. Installed profile selection
// belongs to the eventual desktop supervisor, never to a URL, browser or query parameter.
export async function openPreview(port = 0) {
  const {mkdir, mkdtemp} = await import('node:fs/promises');
  const parent = fileURLToPath(new URL('../../../outputs/verification/',import.meta.url));
  await mkdir(parent, {recursive:true});
  const profile = await mkdtemp(join(parent,'monument-preview-'));
  for (const key of Object.keys(process.env)) {
    if (/GROWW|ANGEL|SMARTAPI|IBKR|ALPACA|MASSIVE|FYERS|TOKEN|API_KEY|SECRET|PASSWORD/i.test(key))
      delete process.env[key];
  }
  for (const name of ['PAPER','FLAGSHIP','PERSONAL','INDIA','MARKET'])
    process.env['Q_'+name+'_DATA'] = join(profile,name);
  const offline = {status:() => ({connected:false})};
  const services = {
    paperDirectory:join(profile,'feeds'), angel:offline, ibkr:offline, alpaca:offline,
    codex:{...offline,projects:() => ({projects:[], project:null}),stop(){}},
    market:{massive:offline,catalogue:() => ({instruments:[],sources:[]}),
      history:() => { throw new Error('Offline preview'); }},
  };
  const engine = new EngineBridge({syntheticOnly:true});
  const app = await serveBuilt({port,services:{...services,engine},preview:true});
  return {app,profile,engine};
}

async function previewMain() {
  if (process.argv[2] !== '--preview' || process.argv.length > 4) throw new Error('Expected --preview [port]');
  const {app,profile} = await openPreview(Number(process.argv[3] ?? 0));
  const end = async () => {
    process.stdin.pause();
    await app.close();
  };
  process.once('SIGINT',end);
  process.once('SIGTERM',end);
  process.stdin.once('end',end);
  process.stdin.resume();
  console.log(JSON.stringify({mode:'synthetic preview',url:app.origin+'/monument',build:app.build,profile}));
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  previewMain().catch(error => {
    console.error(error.code === 'EADDRINUSE' ? 'Preview port is occupied.' :
      'Preview unavailable. Check the build and use --preview [port].');
    process.exitCode = 1;
  });
}
