export type PaperStrategy = {name:string;adapter:'terminal'|'research'|'allocation'|'custom_python'|'custom_javascript';reference:string;parameters:Record<string,unknown>;output:'targets'|'orders';budget:number;research_sleeve?:string|null};
export type PaperDraft = {name:string;market:'US'|'IN';currency:'USD'|'INR';provider:string;universe:string[];capital:number;mode:'strategy'|'combined'|'funded';interval:'1d'|'1m';rebalance:'daily'|'weekly'|'monthly'|'every_bar';strategies:PaperStrategy[];commission_bps:number;slippage_bps:number;participation:number;max_asset_weight:number;max_gross:number;max_order_notional:number;drawdown_limit:number};
export type PaperOrder = {id:string;symbol:string;side:string;quantity:number;remaining:number;status:string;type:string;decision_at:string};
export type PaperFill = {order_id:string;symbol:string;side:string;quantity:number;price:number;fee:number;realized_pnl:number|null;market_at:string;received_at:string};
export type PaperAccount = {cash:number;nav:number;drawdown:number;initial:number;fees:number;positions:Record<string,{quantity:number;cost:number;locked_bonus?:number}>;marks:Record<string,number>;targets:Record<string,number>;unsettled:{amount:number;pay_at:string}[];receivables:{amount:number;pay_at:string|null}[];orders:PaperOrder[];fills:PaperFill[]};
export type PaperDeployment = {id:string;config:{spec:PaperDraft;engine:string;created_at:string};status:'draft'|'active'|'paused'|'stopped';feed_source?:string;accounts:Record<string,PaperAccount>;nav:number;cash:number;reserved:number;pnl:number;last_bar:string|null;last_decision:string|null;last_poll:string|null;next_decision:string|null;exceptions:string[];nav_history:{date:string;value:number;sleeves:Record<string,number>}[]};
export const paperDefaults:PaperDraft={name:'Paper strategy',market:'US',currency:'USD',provider:'unconfigured',universe:[],capital:100000,mode:'strategy',interval:'1d',rebalance:'daily',strategies:[],commission_bps:10,slippage_bps:5,participation:.01,max_asset_weight:1,max_gross:1,max_order_notional:20000,drawdown_limit:.2};
export function openPaperDraft(draft:Partial<PaperDraft>){sessionStorage.setItem('q-paper-draft',JSON.stringify({...paperDefaults,...draft}));window.dispatchEvent(new Event('q-open-paper'));}

export function switchPaperMode(draft:PaperDraft,mode:PaperDraft['mode'],source:PaperStrategy[]):PaperDraft {
  const [first]=draft.strategies;
  const original=source.length===1 ? source[0] : undefined;
  const sleeves=original?.parameters.sleeves as {strategy:string;budget:number}[]|undefined;
  const changed={...draft,mode};
  if(original?.adapter!=='research'||original.research_sleeve||!Array.isArray(sleeves)||!sleeves.length)
    return changed;
  if(mode==='funded'&&draft.strategies.length===1&&first.adapter==='research'&&
     first.reference===original.reference&&!first.research_sleeve){
    const total=sleeves.reduce((sum,s)=>sum+s.budget,0);
    if(!sleeves.every(s=>Number.isFinite(s.budget)&&s.budget>0)||
       (Math.abs(total-100)>1e-6&&Math.abs(total-1)>1e-9))
      throw new Error('Saved research budgets must total 100%. Reopen the completed run.');
    return {...changed,strategies:sleeves.map(s=>({
      ...first,name:s.strategy,budget:s.budget/total,research_sleeve:s.strategy,
      parameters:{paper_sleeve:s.strategy},
    }))};
  }
  // Only reassemble an intact expansion. Preserve independent additions and removals.
  if(mode!=='funded'&&draft.strategies.length===sleeves.length&&draft.strategies.every((s,i)=>
    s.adapter==='research'&&s.reference===original.reference&&s.research_sleeve===sleeves[i].strategy))
    return {...changed,strategies:source};
  return changed;
}
export async function paperApi<T>(path:string,body?:unknown):Promise<T>{const r=await fetch('/integrations/engine/api/paper'+path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});const p=await r.json() as Record<string,unknown>;if(!r.ok){const error=p.detail||p.error;throw new Error(typeof error==='string'?error:JSON.stringify(error||'Paper request failed'));}return p as T;}
