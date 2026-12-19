// Provider adapters publish atomic, credential-free raw-data envelopes here.
// This is separate from historical caches and never synthesizes a market feed.
import {readFile, realpath,lstat} from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../../.data/paper-feeds');
async function dailyScope(base,symbols){
  const config=path.join(base,'fyers-IN-1d.routes.json');
  let info;
  try{info=await lstat(config);}
  catch(error){
    if(error.code!=='ENOENT')throw error;
    for(const group of ['stocks','etf']){
      try{await lstat(path.join(base,group,'fyers-IN-1d.json'));}
      catch(missing){if(missing.code==='ENOENT')continue;throw missing;}
      throw new Error('Missing FYERS routing file.');
    }
    return null;
  }
  if(!info.isFile()||info.size>16384)throw new Error('Invalid FYERS routing file.');
  const routes=JSON.parse(await readFile(config,'utf8'));
  const owners=new Map();
  if(!routes||Object.keys(routes).sort().join(',')!=='etf,stocks')throw new Error('Expected stock and ETF routes.');
  for(const scope of ['stocks','etf']){
    const members=routes[scope];
    if(!Array.isArray(members)||!members.length||members.length>30)throw new Error('Invalid FYERS group.');
    for(const s of members){
      if(typeof s!=='string'||!/^[A-Z0-9][A-Z0-9&_-]{0,29}\.NS$/.test(s)||owners.has(s))
        throw new Error('Invalid or ambiguous FYERS symbol.');
      owners.set(s,scope);
    }
  }
  if(!symbols.length||symbols.length>30||new Set(symbols).size!==symbols.length||
     symbols.some(s=>!owners.has(s)||owners.get(s)!==owners.get(symbols[0])))
    throw new Error('Deployment needs exactly one configured FYERS group.');
  const scope=owners.get(symbols[0]);
  const expected=path.join(base,scope);
  if(await realpath(expected)!==expected)throw new Error('Invalid FYERS group directory.');
  return {directory:expected,members:new Set(routes[scope])};
}

export class RestrictedFeed extends Error {}

export async function paperFeed(provider,...args){
  if(/^fyers$/i.test(provider))throw new RestrictedFeed('FYERS API terms section 11 restrict paper trading.');
  return readEnvelope(provider,...args);
}

// Decode legacy envelopes for integrity checks and isolated artificial routing tests.
export async function readEnvelope(provider,market,interval,directory=root,symbols=[]){
  if(!/^[a-zA-Z0-9_-]{1,64}$/.test(provider||'')||!['US','IN'].includes(market)||!['1d','1m'].includes(interval))throw new Error('Invalid paper feed selection.');
  let base,file,scope;
  try{
    base=await realpath(directory);
    if(provider==='fyers'&&market==='IN'&&interval==='1d'){
      scope=await dailyScope(base,symbols);
      if(scope)base=scope.directory;
    }
    file=await realpath(path.join(base,`${provider}-${market}-${interval}.json`));
  }
  catch{throw new Error('Paper provider is not configured. Historical caches are not executable paper feeds.');}
  if(path.dirname(file)!==base)throw new Error('Paper feed must remain inside its provider directory.');
  const data=await readFile(file);
  if(data.length>32_000_000)throw new Error('Paper feed exceeds 32 MB.');
  const feed=JSON.parse(data.toString('utf8'));
  if(feed.provider!==provider||feed.market!==market||feed.interval!==interval||feed.price_basis!=='raw')throw new Error('Paper feed identity or price basis mismatch.');
  if(scope){
    const present=new Map();
    for(const bar of feed.bars){
      if(!scope.members.has(bar.symbol))throw new Error('Unexpected FYERS instrument.');
      const seen=present.get(bar.session)||new Set();
      if(seen.has(bar.symbol))throw new Error('Duplicate FYERS daily observation.');
      seen.add(bar.symbol);
      present.set(bar.session,seen);
    }
    if(!present.size||[...present.values()].some(seen=>seen.size!==scope.members.size)||
       feed.sessions.some(s=>Date.parse(s.close)<=Date.parse(feed.generated_at)&&!present.has(s.date))||
       (feed.actions||[]).some(a=>!scope.members.has(a.symbol)))
      throw new Error('FYERS publisher coverage differs from its configured group.');
  }
  return feed;
}
