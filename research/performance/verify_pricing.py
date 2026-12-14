"""Build unmodified FES Black-Scholes in an ephemeral Linux directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import numpy as np

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'apps/engine'))
from qresearch.option_benchmark import shared_inputs, BenchmarkConfig, KEYS, values


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    out=parser.parse_args().output
    directory=ROOT/'apps/engine/qresearch/cpp'
    def linux(*args,stdin=None):
        cmd=(['wsl.exe','--exec'] if os.name=='nt' else [])+list(args)
        return subprocess.run(cmd,cwd=directory,input=stdin,text=True,capture_output=True,check=True,timeout=90).stdout.strip()
    compiler=linux('g++','--version').splitlines()[0]
    tmp=linux('mktemp','-d','/tmp/fes-pricing.XXXXXXXX')
    if not tmp.startswith('/tmp/fes-pricing.') or '/' in tmp[5:]:
        raise ValueError('Unexpected Linux build path')
    binary=tmp+'/pricing'
    linux('g++','-O3','-std=c++17','benchmark.cpp','black_scholes.cpp','greeks.cpp','-o',binary)
    cfg=BenchmarkConfig(count=5000,seed=42,repeats=1)
    inputs=shared_inputs(cfg)
    stream=f'{len(inputs)} 1\n'+'\n'.join(' '.join(format(x,'.17g') for x in row[:5])
                         + (' 1' if row[5]=='call' else ' -1') for row in inputs)+'\n'
    native=np.array(json.loads(linux(binary,stdin=stream))['outputs'],float)
    py=np.array([[v[k] for k in KEYS] for v in (values(*row) for row in inputs)],float)
    np.testing.assert_allclose(native,py,atol=1e-8,rtol=1e-9,equal_nan=True)
    trials=[]
    exact=values(100,100,1,.05,.2,'call')['price']
    for seed in range(9100,9132):
        z=np.random.default_rng(seed).standard_normal(100000)
        pay=np.maximum(100*np.exp(.03+.2*z)-100,0)*np.exp(-.05)
        for count in [1000,10000,100000]:
            trials.append(dict(seed=seed,paths=count,value=float(pay[:count].mean())))
    out.mkdir(exist_ok=False,parents=True)
    summary=dict(max_abs_error=dict(zip(KEYS,np.nanmax(abs(native-py),axis=0).tolist())),
                 exact=exact,rmse={str(n):float(np.sqrt(np.mean([(r['value']-exact)**2 for r in trials
                    if r['paths']==n]))) for n in [1000,10000,100000]})
    protocol=dict(compiler=compiler,inputs=cfg.model_dump(),mc_seeds=list(range(9100,9132)),
        status='Numerical validation only',contract='ATM one-year 100 call, 5% rate, 20% volatility',
        sources={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in directory.glob('*') if f.suffix in ('.cpp','.hpp')})
    for name,obj in [('protocol',protocol),('trials',trials),('results',summary)]:
        (out/(name+'.json')).write_text(json.dumps(obj,indent=2,allow_nan=False))
    print(summary)


if __name__=='__main__':
    main()
