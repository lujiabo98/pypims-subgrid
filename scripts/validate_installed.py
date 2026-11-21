"""Gate installed backends before complete frozen Carlisle events.
先验收已安装后端，再运行冻结 Carlisle 完整事件；不改变物理参数或容差。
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
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--bundle',type=Path,required=True)
    p.add_argument('--threads',type=int,required=True)
    p.add_argument('--backends',nargs='+',choices=['cpu','gpu'],default=['cpu','gpu'])
    p.add_argument('--devices',nargs='+',type=int,default=[0])
    p.add_argument('--full',action='store_true')
    p.add_argument('--frozen-references',type=Path,help='JSON: backend -> resolution -> absolute case path / 冻结参照路径清单')
    p.add_argument('--window-inputs',type=Path)
    p.add_argument('--fine-window-inputs',type=Path)
    p.add_argument('--frozen-window-references',type=Path)
    a=p.parse_args()
    frozen={}
    if a.full:
        if a.frozen_references is None:raise ValueError('Full events require --frozen-references')
        if a.window_inputs is None or a.fine_window_inputs is None:
            raise ValueError('Full events require both coarse and ordinary-grid frozen window gates')
        frozen=json.loads(a.frozen_references.read_text())
        for backend in a.backends:
            for dx in (25,50,100,200):
                ref=Path(frozen[backend][str(dx)])
                if not ref.is_absolute() or not (ref/'output/state_index.csv').is_file():
                    raise ValueError('Invalid frozen reference: '+str(ref))
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    source=Path(__file__).resolve().parents[1];validation=source/'validation'
    sys.path.insert(0,str(validation))
    from pypims import flood
    from run_carlisle_ngpu import evaluate
    report=dict(passed=False,status='running',native={b:flood.backend_info(b) for b in a.backends},steps=[])
    def save(): (out/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n')
    def command(args,name,timeout=7200):
        start=time.monotonic()
        with (out/(name+'.log')).open('wb') as log:
            r=subprocess.run([sys.executable]+list(map(str,args)),stdout=log,stderr=subprocess.STDOUT,timeout=timeout)
        report['steps'].append(dict(name=name,exit_code=r.returncode,seconds=time.monotonic()-start))
        save()
        if r.returncode:raise RuntimeError('Failed gate: '+name)
    try:
        command([source/'scripts/check_numerics.py'],'numerical-sources')
        command([source/'scripts/check_docs.py'],'bilingual-documents')
        command([validation/'check_cpu_friction.py','--source',source,'--output',out/'friction'],'friction')
        command([validation/'check_partitions.py','--output',out/'partitions'],'partition-logic')
        initial_backends=a.backends+(['mgpu'] if 'gpu' in a.backends else [])
        command([validation/'check_initial_maximum.py','--output',out/'initial-maximum','--backends']+initial_backends,'initial-maximum')
        for backend in a.backends:
            for ordinary in (False,True):
                name=backend+('-ordinary' if ordinary else '-synthetic')
                args=[validation/'check_cpu.py','--backend',backend,'--threads',1,2,3,'--output',out/name]
                if ordinary:args+=['--ordinary']
                if backend=='gpu' and 'cpu' in a.backends:args+=['--reference',out/('cpu-ordinary' if ordinary else 'cpu-synthetic')]
                command(args,name)
        if 'gpu' in a.backends:
            command([validation/'check_multigpu.py','--output',out/'multi-physical','--devices']+a.devices,'multi-physical')
            command([validation/'check_diagnostics.py','--fixtures',out/'multi-physical','--output',out/'diagnostic-switch','--devices']+a.devices,'diagnostic-switch')
        if a.window_inputs is not None or a.fine_window_inputs is not None:
            args=[validation/'check_windows.py','--output',out/'frozen-windows','--threads',a.threads]
            if a.window_inputs is not None:args+=['--coarse',a.window_inputs]
            if a.fine_window_inputs is not None:args+=['--fine',a.fine_window_inputs]
            if a.frozen_window_references is not None:args+=['--frozen-references',a.frozen_window_references]
            args+=['--backends']+(['gpu','cpu'] if set(a.backends)=={'cpu','gpu'} else a.backends)
            command(args,'frozen-windows',timeout=43200)
        for duration in ([900,245700] if a.full else [900]):
            pairs={}
            for backend in a.backends:
                runroot=out/(backend+'-'+str(duration));pairs[backend]={}
                for dx in (200,100,50,25):
                    case=runroot/('Coarse_%dm'%dx)
                    args=['-m','pypims.cli','carlisle','run','--bundle',a.bundle,'--manifest',a.bundle/'manifest.json',
                          '--resolution',dx,'--case',case,'--backend',backend,'--duration',duration]
                    args+=['--threads',a.threads] if backend=='cpu' else ['--devices',a.devices[0]]
                    command(args,backend+'-'+str(duration)+'-'+str(dx),timeout=86400)
                    pairs[backend][dx]=case
                    if duration==245700:
                        ref=Path(frozen[backend][str(dx)])
                        comparison=evaluate(ref,case,1e-4)
                        (case/'frozen-comparison.json').write_text(json.dumps(comparison,indent=2)+'\n')
                        if not comparison['passed']:raise RuntimeError('Frozen full-event comparison failed: '+str(case))
            if set(pairs)=={'cpu','gpu'}:
                for dx in (200,100,50,25):
                    comparison=evaluate(pairs['gpu'][dx],pairs['cpu'][dx],1e-4)
                    (pairs['cpu'][dx]/'cpu-gpu-comparison.json').write_text(json.dumps(comparison,indent=2)+'\n')
                    if not comparison['passed']:raise RuntimeError('CPU/GPU event comparison failed: '+str(dx))
        report.update(passed=True,status='full_events_passed' if a.full else 'initial_gates_passed')
    except BaseException as error:
        report.update(status='failed',error=repr(error));raise
    finally:save()
    print(json.dumps(report))


if __name__=='__main__':main()
