"""Replay immutable ordinary/SGS windows through installed prediction APIs.
通过已安装的预测接口复跑不可变普通网格及 SGS 窗口，不使用审计状态覆盖。
"""
import argparse
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
import numpy as np
from pypims import flood
from pypims.carlisle import digest
from check_cpu import compare,budget
from check_multigpu import first_operator


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--coarse',type=Path)
    p.add_argument('--fine',type=Path)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--threads',type=int,required=True)
    p.add_argument('--backends',nargs='+',choices=['cpu','gpu'],default=['gpu','cpu'])
    p.add_argument('--frozen-references',type=Path,help='JSON: grid -> time -> frozen GPU case / 冻结 GPU 窗口路径清单')
    a=p.parse_args()
    frozen=json.loads(a.frozen_references.read_text(encoding='utf-8')) if a.frozen_references else {}
    if a.coarse is None and a.fine is None:raise ValueError('Explicit frozen window inputs are required')
    a.output.mkdir(parents=True,exist_ok=False);records=[]
    specs=[]
    if a.coarse:
        specs += [(f'Coarse_{dx}m',t,a.coarse/f'Coarse_{dx}m'/str(t)/'t1/input',True)
                  for dx in (25,50,100,200) for t in (51300,104400,136800,186300)]
    if a.fine:
        specs += [('Fine_5m',t,a.fine/str(t)/'t1/input',False) for t in (0,51300,104400,136800,186300)]
    expected=len(specs)*sum(len(set([1,a.threads])) if b=='cpu' else 1 for b in a.backends)
    for grid,t,source,sgs in specs:
        hashes={q.relative_to(source).as_posix():digest(q) for q in source.rglob('*') if q.is_file()}
        if not hashes:raise FileNotFoundError(source)
        if any(name in hashes for name in ('audit_state.bin','audit_cuda_math.dat','audit_one_step.enabled','audit_inflow_cumulative.dat')):
            raise ValueError('Counterfactual input is not a normal prediction window')
        setup=list(map(float,(source/'times_setup.dat').read_text().split()))
        if setup[:3]!=[float(t),float(t+900),900.]:raise ValueError('Frozen window time contract differs')
        first={}
        for backend in a.backends:
            for threads in (sorted(set([1,a.threads])) if backend=='cpu' else [1]):
                case=a.output/backend/grid/str(t)/('t'+str(threads))
                shutil.copytree(source,case/'input');(case/'output').mkdir()
                start=time.monotonic()
                with (case/'solver.log').open('wb') as log:
                    result=subprocess.run([sys.executable,str(Path(__file__).with_name('check_cpu.py')),'--run-case',str(case),
                        '--backend',backend,'--threads',str(threads)],stdout=log,stderr=subprocess.STDOUT,timeout=7200)
                row=dict(grid=grid,physical_start=t,backend=backend,threads=threads,case=str(case),
                    native=flood.backend_info(backend),input_sha256=hashes,wall_seconds=time.monotonic()-start,exit_code=result.returncode,passed=False)
                try:
                    if result.returncode:raise RuntimeError('Window solver failed')
                    row['budget']=budget(case);row['passed']=row['budget']['passed']
                    reference=first.get(backend) or first.get('gpu')
                    if reference is None and frozen:
                        reference=Path(frozen[grid][str(t)])
                        if not reference.is_absolute() or not (reference/'output/state_index.csv').is_file():
                            raise ValueError('Missing absolute frozen window reference: '+str(reference))
                        for name,value in hashes.items():
                            if digest(reference/'input'/name)!=value:
                                raise ValueError('Frozen window reference input differs: '+name)
                        row['frozen_reference']=str(reference)
                    if reference:
                        row['comparison']=compare(reference,case,backend in first)
                        row['passed'] &= row['comparison']['passed']
                        sources=budget(reference)['actual_sources'];got=row['budget']['actual_sources']
                        row['source_relative_difference']=max(abs(got[k]-v)/max(abs(v),1.) for k,v in sources.items())
                        row['passed'] &= row['source_relative_difference']<=1e-8
                        if sgs:
                            u,x=first_operator(reference);v,y=first_operator(case);np.testing.assert_array_equal(u,v)
                            row['operator_normalized_difference']=float(np.max(np.abs(x-y)/(1+np.abs(x))))
                            row['passed'] &= row['operator_normalized_difference']<=1e-11
                        for field,width in (('h',1),('eta',1),('hU',2)):
                            x=np.loadtxt(reference/'output'/(field+'_gauges.dat'),ndmin=2)
                            y=np.loadtxt(case/'output'/(field+'_gauges.dat'),ndmin=2)
                            if x.shape!=y.shape or x.shape[1]!=1+18*width or not np.array_equal(x[:,0],y[:,0]):
                                raise AssertionError('Station count or timestamps differ')
                            tol=1e-6+(1e-8*np.abs(x[:,1:]) if width==2 else 0.)
                            if not np.isfinite(y).all() or np.any(np.abs(x[:,1:]-y[:,1:])>tol):
                                raise AssertionError('Station values exceed frozen tolerances')
                    first.setdefault(backend,case)
                except Exception as error:row.update(passed=False,error=repr(error))
                records.append(row)
                (a.output/'results.json').write_text(json.dumps(dict(passed=False,status='running' if row['passed'] else 'failed',expected_records=expected,completed_records=len(records),runs=records),indent=2)+'\n')
                if not row['passed']:raise RuntimeError('Frozen window gate failed: '+str(case))
        if any(digest(source/name)!=value for name,value in hashes.items()):raise RuntimeError('Frozen source input changed')
    if len(records)!=expected or not all(r['passed'] for r in records):raise RuntimeError('Incomplete frozen window matrix')
    (a.output/'results.json').write_text(json.dumps(dict(passed=True,status='passed',expected_records=expected,completed_records=len(records),runs=records),indent=2)+'\n')
    print('PASS: frozen prediction windows',len(records))


if __name__=='__main__':main()
