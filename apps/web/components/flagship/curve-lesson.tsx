import {useState} from 'react';
import {CartesianGrid,Line,LineChart,ResponsiveContainer,Tooltip,XAxis,YAxis} from 'recharts';
import {evidenceApi,evidenceBase} from '@/lib/flagship/evidence-api';
import {useEvidenceJob} from '@/lib/flagship/use-evidence-job';
import {displayNumber as fmt,type Entry} from '@/lib/flagship/learning-records';
import {comparisonColor} from '@/lib/performance-colors';
import {ScientificGrid} from './scientific-grid';

type Curve={configuration:{par_yields:number[];shock_bp:number;quote_source:string};results:{Curve:{nodes:Record<string,number>[];metrics:Record<string,number>}}};
// Semiannual grid from research/allocation/figures/validation.json.
const treasuryQuotes = '3.59, 3.48, 3.475, 3.47, 3.51, 3.55, 3.595, 3.64, 3.685, 3.73, 3.7825, 3.835, 3.8875, 3.94, 3.98, 4.02, 4.06, 4.1, 4.14, 4.18';
const treasurySource = 'US Treasury CMT 2025-12-31, linearly interpolated par grid, archive SHA256 09f0a14a15295b1ff4f6e8cb17cefd4dc19d4113ffb68fb7de6eb9dae6871534';
const exercise='discount-factor-v1';

export function CurveLesson({back,entries,record,storageError}:{back:()=>void;entries:Entry[];record:(entry:Entry)=>void;storageError:string}){
  const [quotes,setQuotes]=useState('4, 4.1, 4.2, 4.3, 4.4, 4.5'),[shock,setShock]=useState('100');
  const [id,setId]=useState(''),[posting,setPosting]=useState(false),[error,setError]=useState('');
  const [answer,setAnswer]=useState(''),[feedback,setFeedback]=useState('');
  const job=useEvidenceJob<Curve>(id,'bond-curve',0);
  const saved=job.result?.artifact, result=saved?.results.Curve;
  async function run(){
    setError('');
    const parts=quotes.split(',').map(p=>p.trim()), yields=parts.map(s=>Number(s)/100);
    if(parts.length<6||parts.length>60||parts.includes('')||!yields.every(v=>Number.isFinite(v)&&v>=-.1&&v<=.5)){
      setError('Enter 6 to 60 comma-separated rates between −10 and 50 percent.');return;
    }
    setPosting(true);
    try{const j=await evidenceApi<{id:string}>('/actions/bond-curve',{par_yields:yields,frequency:2,bond_coupon:.05,face:100,shock_bp:Number(shock),quote_source:quotes===treasuryQuotes?treasurySource:'Learning lab · user-entered illustrative par curve'});setId(j.id);}
    catch(e){setError(e instanceof Error?e.message:'Curve engine unavailable.');}finally{setPosting(false);}
  }
  return <article className="learning-lab"><button className="learn-link" onClick={back}>Return to put–call parity</button>
    <header className="learn-head"><div><div className="learn-kicker">Learning lab / Fixed income</div><h1>Bond bootstrapping</h1><p>What does a future unit of cash cost when each maturity has its own rate?</p></div></header>
    <section className="learn-panel"><h2>From one discount factor to a curve</h2>
      <p>Put–call parity discounts a single strike. A coupon bond pays cash on several dates. Its price is the sum of those payments multiplied by their date-specific discount factors.</p>
      <details className="learn-details"><summary>Derive the next discount factor</summary><p>A unit-face par bond costs one. Write c for its annual par coupon divided by two. At dates before maturity its cash flow is c. At the last date it pays 1 + c.</p>
        <div className="learn-math">1 = c(D₁ + ⋯ + Dₙ₋₁) + (1 + c)Dₙ</div><p>Subtract the present value of the earlier coupons, then divide by the last payment. The first bond has no earlier coupons, giving D₁ = 1/(1 + c). Repeat in maturity order. A negative rate can give a discount factor above one.</p></details>
    </section><section className="learn-panel"><h2>Reprice a semiannual coupon bond</h2><p>Enter a par rate for each successive half-year. The target bond pays a 5% annual coupon on face 100 and matures at the last node. Predict how its value changes when all continuously compounded zero rates rise.</p>
    <button className="learn-secondary" onClick={()=>{setQuotes(treasuryQuotes);setShock('100');}}>Load 31 Dec 2025 Treasury curve</button>
    <p>The historical preset uses seven published US Treasury par yields from six months to ten years. Intermediate half-year rates use linear interpolation. The parallel shock is hypothetical.</p>
    <form onSubmit={e=>{e.preventDefault();void run();}}><label>Annual par rates in percent<input value={quotes} onChange={e=>setQuotes(e.target.value)} required/></label>
    <label>Parallel zero-rate shock in basis points<input type="number" min="-500" max="500" step="any" required value={shock} onChange={e=>setShock(e.target.value)}/></label>
    <button className="learn-primary" disabled={posting||!!id&&!job.result&&!job.error}>Run curve experiment</button></form>
    <p aria-live="polite">{posting?'Submitting':job.status}</p>{(error||job.error)&&<p role="alert">{error||job.error}</p>}</section>
    {result&&saved&&<section className="learn-panel"><h2>Frozen curve result</h2><p>{saved.configuration.quote_source===treasurySource?'31 Dec 2025 Treasury reconstruction':'Illustrative curve'} · Par quotes (%) · {saved.configuration.par_yields.map(v=>fmt(v*100)).join(', ')}. Price {fmt(result.metrics.price,6)}. After {saved.configuration.shock_bp} bp the price is {fmt(result.metrics.stressed_price,6)}. Maximum unit-face par repricing error {fmt(result.metrics.max_par_repricing_error)}.</p>
      <p>Annual continuously compounded rates, in decimals, by maturity in years.</p><ResponsiveContainer width="100%" height={220}><LineChart data={result.nodes} accessibilityLayer><CartesianGrid stroke="#293647"/><XAxis dataKey="years" type="number" domain={['dataMin','dataMax']}/><YAxis domain={[(minimum:number)=>Math.floor(minimum*1000)/1000-.001,(maximum:number)=>Math.ceil(maximum*1000)/1000+.001]} tickFormatter={v=>fmt(v,4)}/><Tooltip contentStyle={{background:'#111c28'}}/>
        <Line dataKey="zero" name="Zero rate" stroke={comparisonColor(0)} isAnimationActive={false}/><Line dataKey="forward" name="Interval forward" stroke={comparisonColor(1)} isAnimationActive={false}/></LineChart></ResponsiveContainer>
      <div className="learn-legend"><span style={{color:comparisonColor(0)}}>Zero rate</span><span style={{color:comparisonColor(1)}}>Interval forward</span></div>
      <ScientificGrid rows={result.nodes} caption="Bootstrapped discount factors and bond contributions" filename="discount-curve.csv" columns={[[ 'years','Years' ],['discount','Discount factor'],['par_value','Repriced par (face 1)'],['cash_flow','Bond cash flow'],['discounted_cash_flow','Present value']]}/>
      <p>Repricing checks the input equations. Market accuracy also depends on quote quality, coupon dates and conventions. This grid assumes coupon-date settlement, equal intervals and no accrued interest or credit spread.</p>
      <a className="learn-link" href={evidenceBase+'/artifacts/quant_result/'+job.result!.id+'/export'}>Download replayable curve</a></section>}
    <section className="learn-panel"><h2>Check your discount factor</h2><p>A six-month unit-face bond pays 1.025 at maturity and costs one today. Find its discount factor to four decimal places.</p>
      <form onSubmit={e=>{e.preventDefault();const value=Number(answer), correct=Math.abs(value-1/1.025)<=.00005;
        record({kind:'attempt',id:crypto.randomUUID(),time:new Date().toISOString(),exercise,answer:value,correct,hints:0});
        setFeedback(correct?'Correct. Multiplying the payment by this factor recovers its price.':'Revisit the first bootstrap equation and divide price by the maturity payment.');}}>
      <label>Six-month discount factor<input required type="number" step="any" value={answer} onChange={e=>{setAnswer(e.target.value);setFeedback('');}}/></label><button className="learn-secondary" disabled={!!feedback}>Check discount factor</button></form>
      <p role="status">{feedback}</p>{storageError&&<p role="alert">{storageError}</p>}
      {entries.map(e=>e.kind==='attempt'&&e.exercise===exercise?<p key={e.id}>{e.time.slice(0,10)} UTC · {e.answer} · {e.correct?'Correct':'Revisit'}</p>:null)}</section></article>;
}
