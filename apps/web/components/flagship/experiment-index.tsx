'use client';
import {useEffect,useState} from 'react';
import {evidenceApi} from '@/lib/flagship/evidence-api';
import {Button} from '@/components/ui/button';
import {Input} from '@/components/ui/input';
import {NativeSelect as Select,NativeSelectOption as Option} from '@/components/ui/native-select';

type Row = {
  id:string; created:string; status:string; action:string; name:string|null;
  result_id:string|null; result_kind:string|null; hypothesis:string|null; baseline:string|null;
  family:string|null; fold:string|null; data_rights:string|null; integrity:string|null;
  finding:string|null; reason:string|null; failure_type:string|null; parent:string|null; configuration_sha256:string|null;
};
const size=15;

export function ExperimentIndex({open}:{open:(kind:string,id:string)=>void}){
  const [draft,setDraft]=useState(''),[query,setQuery]=useState(''),[status,setStatus]=useState('');
  const [finding,setFinding]=useState(''),[offset,setOffset]=useState(0),[refresh,setRefresh]=useState(0);
  const [data,setData]=useState<{items:Row[],has_more:boolean}|null>(null),[error,setError]=useState('');
  useEffect(()=>{
    const controller=new AbortController();
    setData(null);setError('');
    const params=new URLSearchParams({q:query,status,finding,limit:String(size),offset:String(offset)});
    evidenceApi<{items:Row[],has_more:boolean}>('/experiments?'+params,undefined,controller.signal)
      .then(value=>{if(!controller.signal.aborted)setData(value);})
      .catch(e=>{if(!controller.signal.aborted)setError(e.message);});
    return ()=>controller.abort();
  },[query,status,finding,offset,refresh]);
  return <section className="flagship-panel" aria-label="Experiment index">
    <h2>Experiment index</h2>
    <form className="flagship-fields" onSubmit={e=>{e.preventDefault();setQuery(draft.trim());setOffset(0);setRefresh(n=>n+1);}}>
      <label>Search experiments<Input value={draft} maxLength={300} onChange={e=>setDraft(e.target.value)} placeholder="Study, hypothesis or ID"/></label>
      <label>Run status<Select value={status} onChange={e=>{setStatus(e.target.value);setOffset(0);}}>
        <Option value="">All statuses</Option>{['completed','failed','interrupted','cancelled','running','queued'].map(s=><Option key={s} value={s}>{s}</Option>)}
      </Select></label>
      <label>Paired finding<Select value={finding} onChange={e=>{setFinding(e.target.value);setOffset(0);}}>
        <Option value="">All findings</Option><Option value="inconclusive">Interval includes zero</Option>
        <Option value="positive">Interval above zero</Option><Option value="negative">Interval below zero</Option>
      </Select></label><Button type="submit" variant="outline">Search</Button>
    </form>
    {error&&<p role="alert">{error}</p>}
    {!error&&!data&&<p role="status">Loading experiments…</p>}
    {data?.items.map(row=><article className="my-3 border-b pb-3" key={row.id}>
      <strong>{row.name||row.action}</strong><p>{row.created} · {row.status}{row.integrity&&' · '+row.integrity}</p>
      {row.finding&&<p>Combined versus static, ordinary costs, four-session blocks · {row.finding==='inconclusive'?'95% interval includes zero':'95% interval '+(row.finding==='positive'?'above':'below')+' zero'}</p>}
      {row.reason&&<p>{row.failure_type&&row.failure_type+' · '}{row.reason}</p>}
      <details><summary>Experiment record</summary><dl className="grid gap-1 break-words">
        {Object.entries({'Hypothesis':row.hypothesis,'Baseline':row.baseline,'Trial family':row.family,'Fold':row.fold,
          'Declared data rights':row.data_rights,'Parent result':row.parent,'Configuration hash':row.configuration_sha256,'ID':row.id})
          .map(([name,value])=><div key={name}><dt>{name}</dt><dd>{value||'Unrecorded'}</dd></div>)}
      </dl></details>
      <Button variant="outline" onClick={()=>open(row.result_kind||'job',row.result_id||row.id)}>{row.result_id?'Inspect saved result':'Inspect attempt'}</Button>
    </article>)}
    {data&&!data.items.length&&<p>No matching experiments.</p>}
    {data&&(offset>0||data.has_more)&&<div className="flagship-toolbar"><Button variant="outline" disabled={!offset} onClick={()=>setOffset(offset-size)}>Previous experiments</Button>
      <span>Page {1+offset/size}</span><Button variant="outline" disabled={!data.has_more} onClick={()=>setOffset(offset+size)}>Next experiments</Button></div>}
  </section>;
}

export function ExperimentPlanFields({value,change}:{value:Record<string,string>,change:(p:Record<string,string>)=>void}){
  return <details><summary>Record a research plan</summary><div className="flagship-fields">
    {Object.entries({hypothesis:'Experiment hypothesis',baseline:'Comparison baseline',family:'Trial family',fold:'Fold or window',
      data_rights:'Declared data rights',parent_result_id:'Parent quantitative result ID'}).map(([field,label])=>
      <label key={field}>{label}<Input value={value[field]||''} onChange={e=>change({...value,[field]:e.target.value})}/></label>)}
  </div></details>;
}
