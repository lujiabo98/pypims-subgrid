"""Run candidate validation in an isolated Windows interpreter environment.
在隔离的 Windows Python 环境中执行候选包验收。
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('prefix','installed','tools','output','bundle'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--threads',type=int,default=16)
    p.add_argument('--initial-maximum-only',action='store_true')
    p.add_argument('--predecessor-report',type=Path,help='Require completed full-event acceptance / 要求前序完整事件验收通过')
    a,extra=p.parse_known_args()
    if a.predecessor_report:
        previous=json.loads(a.predecessor_report.read_text(encoding='utf-8'))
        if previous.get('passed') is not True or previous.get('status')!='full_events_passed':
            raise RuntimeError('Predecessor full-event acceptance is incomplete or failed')
    prefix=a.prefix.resolve();tools=a.tools.resolve()
    source=Path(__file__).resolve().parents[1]
    env=dict(os.environ);system=Path(os.environ['SystemRoot'])
    vc=tools/'msvc_14_44_sdk22621/VC/Tools/MSVC/14.44.35207'
    if not vc.exists():vc=tools/'msvc_14_44_sdk22621/MSVC'
    sdk=tools/'msvc_14_44_sdk22621/SDK';version='10.0.22621.0'
    env['PATH']=';'.join(map(str,[prefix/'Library/bin',prefix,prefix/'Scripts',vc/'bin/Hostx64/x64',
        tools/'msvc_14_44_sdk22621/runtime',sdk/'bin'/version/'x64',system/'System32',system]))
    env['INCLUDE']=';'.join(map(str,[vc/'include']+[sdk/'Include'/version/x for x in ('ucrt','shared','um','winrt','cppwinrt')]))
    env['LIB']=';'.join(map(str,[vc/'lib/x64',sdk/'Lib'/version/'um/x64',sdk/'Lib'/version/'ucrt/x64']))
    env.update(CONDA_PREFIX=str(prefix),GDAL_DATA=str(prefix/'Library/share/gdal'),
        PROJ_LIB=str(prefix/'Library/share/proj'),MPLBACKEND='Agg',OPENBLAS_NUM_THREADS='1',PYTHONNOUSERSITE='1',PYTHONUTF8='1')
    for key in ('PYTHONHOME','GDAL_DRIVER_PATH'):env.pop(key,None)
    boot=a.output.with_name(a.output.name+'-bootstrap');boot.mkdir(parents=True,exist_ok=False)
    # A test-scoped DLL directory is inherited by subprocesses through sitecustomize.
    # 子进程通过测试专用 sitecustomize 继承 DLL 目录，不改变全局环境。
    (boot/'sitecustomize.py').write_text("import os,sys\n_dll_cookie=os.add_dll_directory(os.path.join(sys.prefix,'Library','bin'))\n")
    env['PYTHONPATH']=';'.join(map(str,[boot,a.installed.resolve(),source/'validation']))
    if a.initial_maximum_only:
        subprocess.run([str(prefix/'python.exe'),str(source/'validation/check_initial_maximum.py'),'--output',str(a.output)],env=env,check=True)
        return
    command=[str(prefix/'python.exe'),str(source/'scripts/validate_installed.py'),'--output',str(a.output),
             '--bundle',str(a.bundle),'--threads',str(a.threads)]+extra
    subprocess.run(command,env=env,check=True)


if __name__=='__main__':main()
