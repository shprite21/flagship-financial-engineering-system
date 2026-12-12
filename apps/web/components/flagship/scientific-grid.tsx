import {useMemo,useState} from 'react';
import {displayNumber} from '@/lib/flagship/learning-records';

type Column = readonly [key:string, label:string];
type Row = Record<string,number>;

/** Bounded numerical result tables. Keep the engine's original order until a header is selected. */
export function ScientificGrid({rows,columns,filename,caption}:{rows:readonly Row[];columns:readonly Column[];filename:string;caption:string}) {
  const [sort,setSort]=useState<{key:string;ascending:boolean}|null>(null);
  const ordered=useMemo(()=>sort ? [...rows].sort((a,b)=>(a[sort.key]-b[sort.key])*(sort.ascending?1:-1)) : rows,[rows,sort]);
  function exportCsv(){
    const lines=[columns.map(([,name])=>'"'+name.replaceAll('"','""')+'"').join(','),
      ...ordered.map(row=>columns.map(([key])=>String(row[key])).join(','))];
    const url=URL.createObjectURL(new Blob([lines.join('\r\n')],{type:'text/csv;charset=utf-8'}));
    const anchor=document.createElement('a');anchor.href=url;anchor.download=filename;anchor.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  return <><div className="learn-grid-scroll"><table className="scientific-grid"><caption className="sr-only">{caption}</caption>
    <thead><tr>{columns.map(([key,name])=><th key={key} scope="col" aria-sort={sort?.key===key?(sort.ascending?'ascending':'descending'):'none'}>
      <button title={'Sort by '+name} onClick={()=>setSort({key,ascending:sort?.key!==key||!sort.ascending})}>
        {name}{sort?.key===key && <span aria-hidden="true">{sort.ascending?' ▴':' ▾'}</span>}</button></th>)}</tr></thead>
    <tbody>{ordered.map((row,i)=><tr key={i}>{columns.map(([key],col)=>col===0?<th scope="row" key={key}>{displayNumber(row[key],6)}</th>:
      <td key={key}>{displayNumber(row[key],6)}</td>)}</tr>)}</tbody></table></div>
    <button className="learn-link" onClick={exportCsv}>Export table CSV</button></>;
}
