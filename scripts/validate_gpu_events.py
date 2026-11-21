"""Run complete installed single/N-GPU events only after their window gates pass.
仅在窗口关卡通过后运行已安装单卡/N 卡完整事件，不改变验收门槛。
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('output','bundle','gate-report','frozen-references'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--devices',nargs='+',type=int,required=True)
    a=p.parse_args()
    if not os.environ.get('SLURM_JOB_ID'):raise RuntimeError('An allocated Slurm job is required')
    gate=json.loads(a.gate_report.read_text(encoding='utf-8'))
    if gate.get('passed') is not True or gate.get('status')!='initial_gates_passed':
        raise RuntimeError('Synthetic, window and multi-GPU gates must complete first')
    if len(a.devices)<2 or len(set(a.devices))!=len(a.devices):raise ValueError('Distinct allocated N GPU devices are required')
    from pypims import flood
    native=flood.backend_info('cuda')
    if native['sha256']!=gate['native']['gpu']['sha256']:raise RuntimeError('The gated GPU binary changed')
    source=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(source/'validation'))
    from run_carlisle_ngpu import evaluate
    frozen=json.loads(a.frozen_references.read_text(encoding='utf-8'))
    a.output.mkdir(parents=True,exist_ok=False)
    report=dict(passed=False,status='running',native=native,devices=a.devices,job=os.environ['SLURM_JOB_ID'],runs=[])
    def save(): (a.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n')
    try:
        for dx in (200,100,50,25):
            cases={}
            for backend in ('gpu','mgpu'):
                case=a.output/backend/('Coarse_%dm'%dx);cases[backend]=case
                args=[sys.executable,'-m','pypims.cli','carlisle','run','--bundle',str(a.bundle),
                      '--manifest',str(a.bundle/'manifest.json'),'--resolution',str(dx),'--case',str(case),
                      '--backend',backend,'--duration','245700','--devices']
                args+=list(map(str,a.devices if backend=='mgpu' else a.devices[:1]))
                start=time.monotonic()
                log=a.output/('%s-%d.log'%(backend,dx))
                with log.open('wb') as stream:
                    subprocess.run(args,stdout=stream,stderr=subprocess.STDOUT,timeout=86400,check=True)
                comparison=evaluate(Path(frozen[backend][str(dx)]),case,1e-4)
                (case/'frozen-comparison.json').write_text(json.dumps(comparison,indent=2)+'\n')
                row=dict(resolution_m=dx,backend=backend,case=str(case),wall_seconds=time.monotonic()-start,comparison=comparison)
                report['runs'].append(row);save()
                if not comparison['passed']:raise RuntimeError('Frozen GPU event comparison failed: '+str(case))
            comparison=evaluate(cases['gpu'],cases['mgpu'],1e-4)
            (cases['mgpu']/'single-multi-comparison.json').write_text(json.dumps(comparison,indent=2)+'\n')
            if not comparison['passed']:raise RuntimeError('Single/N GPU event comparison failed: '+str(dx))
        if len(report['runs'])!=8:raise RuntimeError('Incomplete GPU event matrix')
        report.update(passed=True,status='full_events_passed')
    except BaseException as error:
        report.update(status='failed',error=repr(error));raise
    finally:save()
    print(json.dumps(report))


if __name__=='__main__':main()
