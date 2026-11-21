"""Build and smoke-test candidate Windows wheels on a queued workstation.
在串行工作站任务中构建并冒烟验证 Windows 候选 wheel。
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zipfile


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',required=True,type=Path)
    parser.add_argument('--tools',required=True,type=Path)
    parser.add_argument('--micromamba',required=True,type=Path)
    parser.add_argument('--python-versions',nargs='+',choices=['3.10','3.11'],default=['3.10','3.11'])
    args=parser.parse_args()
    root=args.root.resolve();root.mkdir(parents=True,exist_ok=True)
    frozen_source=Path(__file__).resolve().parents[1]
    run=root/('candidate-'+time.strftime('%Y%m%dT%H%M%S',time.gmtime()));run.mkdir()
    # Place compiler intermediates with the F-drive candidate, not the queue cache.
    # 编译中间文件随 F 盘候选保存，不写入空间紧张的队列暂存盘。
    source=run/'source'
    shutil.copytree(str(frozen_source),str(source),ignore=shutil.ignore_patterns('.git','build','__pycache__','*.egg-info'))
    report=dict(status='running',runs=[],source=str(source),frozen_source=str(frozen_source),run=str(run))
    def save():
        (run/'results.json').write_text(json.dumps(report,indent=2)+'\n')
    def command(cmd,log,env=None):
        with (run/log).open('wb') as f:
            r=subprocess.run(list(map(str,cmd)),env=env,stdout=f,stderr=subprocess.STDOUT)
        if r.returncode:
            raise RuntimeError('Command failed (%s); see %s'%(r.returncode,run/log))
    try:
        for version in args.python_versions:
            tag='cp'+version.replace('.','');prefix=root/'envs'/tag
            if not (prefix/'python.exe').exists():
                command([args.micromamba,'create','-y','--root-prefix',root/'mamba','--prefix',prefix,
                         '-c','conda-forge','--override-channels','python='+version,'numpy=1.24','scipy=1.11',
                         'pandas=1.5','matplotlib-base=3.8.4','rasterio','fiona','imageio','pyshp','cmake=3.27',
                         'ninja','pybind11=2.10.4','setuptools','wheel','pip'],tag+'-environment.log')
            vc=args.tools/'msvc_14_44_sdk22621/VC/Tools/MSVC/14.44.35207'
            if not vc.exists():vc=args.tools/'msvc_14_44_sdk22621/MSVC'
            sdk=args.tools/'msvc_14_44_sdk22621/SDK';sdkver='10.0.22621.0';cuda=args.tools/'cuda_12_9_1_build'
            env=dict(os.environ)
            system_root=Path(os.environ['SystemRoot'])
            # Do not inherit DLL paths from the queue worker's older environment.
            # 不继承队列工作进程旧环境中的 DLL 路径。
            env['PATH']=';'.join(map(str,[prefix/'Library/bin',prefix,prefix/'Scripts',vc/'bin/Hostx64/x64',
                            args.tools/'msvc_14_44_sdk22621/runtime',sdk/'bin'/sdkver/'x64',cuda/'bin',
                            system_root/'System32',system_root]))
            env['INCLUDE']=';'.join(map(str,[vc/'include']+[sdk/'Include'/sdkver/x for x in ('ucrt','shared','um','winrt','cppwinrt')]))
            env['LIB']=';'.join(map(str,[vc/'lib/x64',sdk/'Lib'/sdkver/'um/x64',sdk/'Lib'/sdkver/'ucrt/x64',cuda/'lib/x64']))
            env.update(CMAKE_GENERATOR='Ninja',CMAKE_BUILD_PARALLEL_LEVEL='4',CUDA_PATH=str(cuda),
                       NVCC_PREPEND_FLAGS='--use-local-env',PYTHONNOUSERSITE='1',PYTHONUTF8='1',OPENBLAS_NUM_THREADS='1',
                       CONDA_PREFIX=str(prefix),GDAL_DATA=str(prefix/'Library/share/gdal'),
                       PROJ_LIB=str(prefix/'Library/share/proj'),MPLBACKEND='Agg')
            env.pop('GDAL_DRIVER_PATH',None)
            env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None)
            env['CMAKE_ARGS']='-DPYPIMS_ENABLE_OPENMP=ON -DCMAKE_CXX_COMPILER='+ (vc/'bin/Hostx64/x64/cl.exe').as_posix()
            env['PYPIMS_CUDA_ARCHITECTURES']='86-real;86-virtual;120-real;120-virtual'
            python=prefix/'python.exe'
            installed=run/(tag+'-installed')
            owned=set()
            for kind in ('cpu','cuda12'):
                out=run/(tag+'-'+kind);out.mkdir()
                env['PYPIMS_DISTRIBUTION']=kind
                command([python,'-m','pip','wheel',source,'--no-deps','--no-build-isolation','-w',out],tag+'-'+kind+'-build.log',env)
                wheels=list(out.glob('*.whl'));assert len(wheels)==1
                repaired=out/'repaired';repaired.mkdir()
                command([python,'-m','delvewheel','repair','--wheel-dir',repaired,wheels[0]],tag+'-'+kind+'-repair.log',env)
                ready=list(repaired.glob('*.whl'));assert len(ready)==1
                with zipfile.ZipFile(ready[0]) as archive:
                    names={name for name in archive.namelist() if not name.endswith('/')}
                unexpected=[name for name in names if name.startswith('pypims/' if kind=='cuda12' else 'pypims_subgrid_cuda/')]
                if unexpected or owned.intersection(names):
                    raise RuntimeError('Wheel ownership overlap: '+repr(unexpected+sorted(owned.intersection(names))))
                owned.update(names)
                command([python,'-m','pip','install','--no-index','--no-deps','--target',installed,ready[0]],tag+'-'+kind+'-install.log',env)
                report['runs'].append(dict(python=version,backend=kind,wheel=str(ready[0]),sha256=hashlib.sha256(ready[0].read_bytes()).hexdigest(),status='built'))
                save()
            # Child execution explicitly imports the installed candidate, not source.
            # 子进程显式导入已安装候选，不被源码目录遮蔽。
            bootstrap='import os,sys;cookie=os.add_dll_directory(os.path.join(sys.prefix,"Library","bin"));'
            child=bootstrap+"import runpy;sys.path.insert(0,"+repr(str(installed))+");runpy.run_module('pypims.cli',run_name='__main__')"
            command([python,'-I','-c',child,'info'],tag+'-info.json',env)
            tests=bootstrap+"import unittest;sys.path.insert(0,"+repr(str(installed))+");r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.discover("+repr(str(source/'tests'))+"));raise SystemExit(not r.wasSuccessful())"
            command([python,'-I','-c',tests],tag+'-unit.log',env)
            for kind in ('cpu','gpu','mgpu'):
                for ratio in (1,2):
                    case=run/(tag+'-smoke-'+kind+'-'+str(ratio))
                    flags=['--threads','16'] if kind=='cpu' else ['--devices','0']
                    command([python,'-I','-c',child,'smoke','--backend',kind,'--ratio',ratio,'--case',case]+flags,case.name+'.log',env)
            # Full events remain gated by separately verified regression reports.
            # 完整事件仍须单独验证回归报告后才启动。
        report['status']='initial_build_smoke_passed'
    except BaseException as error:
        report.update(status='failed',error=str(error));raise
    finally:
        save()
    print(json.dumps(report))


if __name__=='__main__':main()
