// Relay exactly one read-only protocol to the existing, authenticated engine.
// Browser upgrades never select a backend, target path, extension or engine header.
import {createHash} from 'node:crypto';
import {request} from 'node:http';

const resource = '/api/research/monument/monitor/stream';
const protocol = 'monument.watch.v1';
const limit = 8;
const local = new Set(['127.0.0.1', '::1', '::ffff:127.0.0.1']);

export function sameBrowser(req, port) {
  const {host, origin} = req.headers;
  return local.has(req.socket.remoteAddress) &&
    (host === '127.0.0.1:' + port || host === 'localhost:' + port) &&
    origin === 'http://' + host &&
    [undefined, 'same-origin'].includes(req.headers['sec-fetch-site']) &&
    !['x-q-engine-token','forwarded','x-forwarded-host','x-forwarded-proto','x-forwarded-for']
      .some(key => key in req.headers);
}

function deny(socket, status) {
  if (!socket.destroyed) {
    socket.end('HTTP/1.1 ' + status + ' Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n');
    socket.destroySoon();
  }
}

export function captureRelay(engine, {vite = false} = {}) {
  const browserProtocol = vite ? 'vite.' + protocol : protocol;
  const active = new Set();
  function upgrade(req, socket, head, port) {
    socket.on('error', () => socket.destroy());
    if (req.url !== '/integrations/engine' + resource) return deny(socket, 404);
    const key = req.headers['sec-websocket-key'] ?? '';
    const [requested,grant,...rest] = (req.headers['sec-websocket-protocol'] ?? '').split(',').map(s=>s.trim());
    if (req.method !== 'GET' || !sameBrowser(req, port) ||
        req.headers.upgrade?.toLowerCase() !== 'websocket' || req.headers['sec-websocket-version'] !== '13' ||
        req.headers['transfer-encoding'] || req.headers['content-length'] || head.length ||
        !/^[A-Za-z0-9+/]{22}==$/.test(key) || requested !== browserProtocol || rest.length ||
        !/^grant\.[a-f0-9]{64}$/.test(grant))
      return deny(socket, 403);
    // A grant is issued by the current engine. A new owner requires a fresh subscription.
    if (!/^http:\/\/127\.0\.0\.1:[1-9][0-9]{0,4}$/.test(engine.url) ||
        Number(engine.url.split(':').at(-1)) > 65535 || !engine.child || engine.child.killed ||
        engine.child.exitCode !== null || engine.child.signalCode !== null || !engine.token || active.size >= limit)
      return deny(socket, 503);
    const child = engine.child;
    const backend = request(engine.url + resource, {
      method:'GET', agent:false, headers:{
        Connection:'Upgrade', Upgrade:'websocket', Origin:req.headers.origin,
        'Sec-WebSocket-Key':key, 'Sec-WebSocket-Version':'13', 'Sec-WebSocket-Protocol':protocol+', '+grant,
        'X-Q-Engine-Token':engine.token,
      },
    });
    let peer;
    const abort = () => {
      clearTimeout(timer);
      active.delete(abort);
      child.off('exit', abort);
      socket.destroy();
      peer?.destroy();
      backend.destroy();
    };
    const timer = setTimeout(abort, 5000);
    active.add(abort);
    child.once('exit', abort);
    socket.once('close', abort);
    socket.once('end', abort);
    backend.once('error', abort);
    backend.once('response', response => {
      response.resume();
      deny(socket, response.statusCode === 403 ? 403 : 503);
    });
    backend.once('upgrade', (res, upstream, initial) => {
      peer = upstream;
      clearTimeout(timer);
      peer.on('error', abort);
      peer.once('close', abort);
      const accept = createHash('sha1').update(key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest('base64');
      if (socket.destroyed || engine.child !== child || res.statusCode !== 101 ||
          res.headers['sec-websocket-accept'] !== accept ||
          res.headers['sec-websocket-protocol'] !== protocol || res.headers['sec-websocket-extensions'])
        return abort();
      socket.write('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n' +
        'Sec-WebSocket-Accept: ' + accept + '\r\nSec-WebSocket-Protocol: ' + browserProtocol + '\r\n\r\n');
      if (initial.length) socket.write(initial);
      socket.setTimeout(20000, abort);
      peer.setTimeout(20000, abort);
      socket.pipe(peer).pipe(socket);
    });
    backend.end();
  }
  return {upgrade, close() { for (const abort of active) abort(); }};
}
