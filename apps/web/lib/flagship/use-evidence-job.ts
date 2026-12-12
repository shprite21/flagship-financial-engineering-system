import {useEffect, useState} from 'react';
import {evidenceApi} from './evidence-api';

type Event={action:string;body:{artifact_id?:string;artifact_kind?:string;reason?:string}};
export type SavedStudy<T>={id:string;artifact:T & {action:string}};
export function useEvidenceJob<T>(jobId:string|undefined, action:string, revision:number) {
  const [watch,setWatch]=useState('');
  const [result,setResult]=useState<SavedStudy<T>|null>(null),[status,setStatus]=useState(''),[error,setError]=useState('');
  useEffect(()=>{
    if(!jobId)return;
    const controller=new AbortController();let timer:ReturnType<typeof setTimeout>;
    setWatch(jobId+'/'+revision);setStatus('Opening saved job');setError('');setResult(null);
    async function poll(){
      try {
        const job=await evidenceApi<{events:Event[]}>('/artifacts/job/'+jobId,undefined,controller.signal);
        const last=job.events.at(-1);
        if(last?.action==='completed'){
          if(last.body.artifact_kind!=='quant_result'||!last.body.artifact_id)throw new Error('The job returned an incompatible artifact.');
          const record=await evidenceApi<SavedStudy<T>>('/artifacts/quant_result/'+last.body.artifact_id,undefined,controller.signal);
          if(record.artifact.action!==action)throw new Error('The result belongs to another research action.');
          setResult(record);setStatus('Saved computation loaded');
        }else if(last&&['failed','cancelled','interrupted'].includes(last.action)){
          throw new Error(last.body.reason||'Job '+last.action);
        }else{setStatus(last?.action==='queued'?'Waiting for engine':'Computing');timer=setTimeout(poll,600);}
      }catch(e){if(!controller.signal.aborted){setError(e instanceof Error?e.message:'Unable to read the job.');setStatus('');}}
    }
    void poll();return()=>{controller.abort();clearTimeout(timer);};
  },[action,jobId,revision]);
  return watch===jobId+'/'+revision ? {result,status,error} : {result:null,status:'',error:''};
}

