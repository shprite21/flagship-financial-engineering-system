"""Matched Python/C++ FES pricing workload, with kernel and subprocess receipts."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[2] / 'apps' / 'engine'
sys.path.insert(0, str(ENGINE))

KEYS = ('price','delta','gamma','vega','theta','rho')
ATOL, RTOL = 1e-8, 1e-9


def _python_worker():
    from qresearch.options import values
    words = sys.stdin.buffer.read().split()
    count, repeats = int(words[0]), int(words[1])
    if not 1 <= count <= 20_000 or not 1 <= repeats <= 5 or len(words)!=2+6*count:
        raise ValueError('Invalid pricing benchmark packet')
    inputs = []
    for i in range(count):
        a, b, t, r, v, sign = map(float, words[2+6*i:8+6*i])
        if sign not in (1,-1):
            raise ValueError('Invalid option type')
        inputs.append((a,b,t,r,v,'call' if sign==1 else 'put'))
    outputs, durations = [None] * count, []
    for _ in range(repeats):
        start = time.perf_counter()
        for i, row in enumerate(inputs):
            result = values(*row)
            outputs[i] = tuple(result[k] for k in KEYS)
        durations.append(time.perf_counter()-start)
    print(json.dumps(dict(seconds=durations,outputs=outputs),allow_nan=False,separators=(',',':')))


def _packet(inputs, repeats):
    return (f'{len(inputs)} {repeats}\n'+'\n'.join(
        ' '.join(format(x,'.17g') for x in row[:5])+(' 1' if row[5]=='call' else ' -1')
        for row in inputs
    )).encode('ascii')


def parity(a,b, count):
    if len(a)!=count or len(b)!=count:
        raise ValueError('Pricer returned an incompatible row count')
    errors = [0.] * len(KEYS)
    nulls = [0] * len(KEYS)
    for ra,rb in zip(a,b,strict=True):
        if len(ra)!=len(KEYS) or len(rb)!=len(KEYS):
            raise ValueError('Pricer returned an incompatible column count')
        for i, (left,right) in enumerate(zip(ra,rb,strict=True)):
            if (left is None) != (right is None):
                raise ValueError(f'Greek availability disagrees for {KEYS[i]}')
            if left is None:
                nulls[i] += 1
            else:
                if not math.isfinite(left) or not math.isfinite(right) or abs(left-right)>ATOL+RTOL*abs(left):
                    raise ValueError(f'Independent pricing comparison disagrees for {KEYS[i]}')
                errors[i] = max(errors[i], abs(left-right))
    return {k:dict(max_absolute_error=e,undefined_count=n) for k,e,n in zip(KEYS,errors,nulls,strict=True)}


def _launch(command,payload,repeats):
    start=time.perf_counter()
    process=subprocess.run(command,input=payload,capture_output=True,check=True,timeout=45)
    captured=time.perf_counter()
    record=json.loads(process.stdout)
    decoded=time.perf_counter()
    if (len(record['seconds'])!=repeats or any(not math.isfinite(t) or t<=0 for t in record['seconds'])
            or sum(record['seconds'])>captured-start+.002):
        raise ValueError('Invalid worker timing packet')
    return dict(wall_seconds=captured-start, host_json_decode_seconds=decoded-captured,
                nonsweep_subprocess_seconds=max(0.,captured-start-sum(record['seconds'])),
                first_sweep_seconds=record['seconds'][0],
                warmed_sweep_seconds=record['seconds'][1:],
                input_bytes=len(payload),output_bytes=len(process.stdout)), record['outputs']


def benchmark(count=5000, repeats=5, launches=5):
    from evidence.storage import digest
    from qresearch.option_benchmark import BenchmarkConfig, compile_cpp, shared_inputs

    if not 20 <= count <= 20_000 or not 2 <= repeats <= 5 or not 2 <= launches <= 9:
        raise ValueError('Benchmark range: rows 20–20,000; sweeps 2–5; launch pairs 2–9')
    with tempfile.TemporaryDirectory(prefix='fes-paired-pricer-') as folder:
        start=time.perf_counter()
        binary, build = compile_cpp(folder)
        cold=time.perf_counter()-start
        start=time.perf_counter()
        cached, _ = compile_cpp(folder)
        cache_setup=time.perf_counter()-start
        if cached != binary:
            raise ValueError('Inconsistent cached benchmark target')
        start=time.perf_counter()
        inputs=shared_inputs(BenchmarkConfig(seed=42,count=count,repeats=repeats))
        inputs[12:14] = [[100.,100.,1.,.05,.2,kind] for kind in ('call','put')]
        generation=time.perf_counter()-start
        start=time.perf_counter()
        payload=_packet(inputs,repeats)
        encoding=time.perf_counter()-start
        commands={'python': [sys.executable,'-B',str(Path(__file__).resolve()),'--worker'],
                  'cpp': [str(binary)]}
        times={'python': [],'cpp': []}
        result={}; parity_receipt=None; output_digests={}
        for i in range(launches):
            for name in (('python','cpp') if i%2==0 else ('cpp','python')):
                clocks, outputs = _launch(commands[name],payload,repeats)
                times[name].append(clocks)
                fingerprint=digest(outputs)
                if fingerprint!=output_digests.setdefault(name,fingerprint):
                    raise ValueError(f'{name} worker disagrees with its repeated outputs')
                result[name]=outputs
            parity_receipt=parity(result['python'],result['cpp'],count)
            for out in result.values():
                if not (math.isclose(out[12][0],10.450583572185565,abs_tol=ATOL,rel_tol=0)
                        and math.isclose(out[13][0],5.573526022256971,abs_tol=ATOL,rel_tol=0)):
                    raise ValueError('Known European price failed independent reference')
        stages={}
        for k, rows in times.items():
            stages[k]=dict(
                median_warm_compute_seconds=statistics.median(t for r in rows for t in r['warmed_sweep_seconds']),
                median_subprocess_wall_seconds=statistics.median(r['wall_seconds'] for r in rows),
                median_nonsweep_subprocess_seconds=statistics.median(r['nonsweep_subprocess_seconds'] for r in rows),
                median_host_json_decode_seconds=statistics.median(r['host_json_decode_seconds'] for r in rows),
                samples=rows,
            )
        return dict(protocol='paired-fes-pricing-benchmark-v1',synthetic=True,
                    no_system_speed_claim=True, rows=count, sweeps_per_launch=repeats, launch_pairs=launches,
                    input_sha256=digest(payload), output_sha256=output_digests, seed=42,
                    environment=dict(platform=platform.platform(),python=sys.version.split()[0],numpy=sys.modules['numpy'].__version__),
                    source_sha256={p.name:digest(p.read_bytes()) for p in (
                        Path(__file__),ENGINE/'qresearch/option_benchmark.py',ENGINE/'qresearch/options.py')},
                    build=build, cold_compile_and_setup_seconds=cold, cached_compiler_probe_seconds=cache_setup,
                    shared_input_generation_seconds=generation, shared_packet_encoding_seconds=encoding,
                    parity=parity_receipt, absolute_tolerance=ATOL, relative_tolerance=RTOL,
                    stages=stages)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rows',type=int,default=5000)
    parser.add_argument('--sweeps',type=int,default=5)
    parser.add_argument('--launch-pairs',type=int,default=5)
    parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    p=parser.parse_args()
    if p.worker:
        _python_worker()
    else:
        print(json.dumps(benchmark(p.rows,p.sweeps,p.launch_pairs),sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
