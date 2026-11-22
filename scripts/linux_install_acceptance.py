"""Check frozen wheel/conda installations on allocated real Linux CPU/GPU nodes.
在实际分配的 Linux CPU/GPU 节点核验冻结 wheel/conda 安装；不重跑完整事件。
"""
import argparse
import csv
import ctypes
from email.parser import Parser
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import posixpath
import re
import shutil
import subprocess
import sys
import tarfile
import time
import warnings
import zipfile


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for data in iter(lambda:f.read(8*1024*1024),b''):h.update(data)
    return h.hexdigest()


def save(path,data):
    Path(path).write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')


def isolated(prefix):
    env=dict(os.environ)
    for k in ('PYTHONPATH','PYTHONHOME','VIRTUAL_ENV','GDAL_DRIVER_PATH','PROJ_DATA'):env.pop(k,None)
    env.update(PATH=str(prefix/'bin')+':/usr/bin:/bin',CONDA_PREFIX=str(prefix),
        LD_LIBRARY_PATH=str(prefix/'lib'),PYTHONNOUSERSITE='1',PYTHONUTF8='1',
        OPENBLAS_NUM_THREADS='1',MPLBACKEND='Agg',GDAL_DATA=str(prefix/'share/gdal'),
        PROJ_LIB=str(prefix/'share/proj'))
    return env


def clean_dependency_prefix(prefix):
    """Check a restored prefix before installing either backend.
    安装任一后端前，核验恢复前缀只含依赖且没有 CUDA 包。
    """
    prefix=Path(prefix)
    if not (prefix/'conda-meta/history').is_file():raise ValueError('A standalone conda dependency prefix is required')
    banned=re.compile(r'^(pypims|cuda(?:$|[-_])|cudatoolkit|nvidia[-_]|libcu(?:blas|fft|rand|solver|sparse)|cudnn|cutensor|nccl|cupy)')
    records=[json.loads(p.read_text()) for p in (prefix/'conda-meta').glob('*.json')]
    bad=[r['name'] for r in records if banned.match(r['name'].lower())]
    python_names=[]
    for path in prefix.glob('lib/python*/site-packages/*.dist-info/METADATA'):
        name=Parser().parsestr(path.read_text(encoding='utf-8'),headersonly=True).get('Name','')
        python_names.append(name)
        if banned.match(name.lower()):bad.append(name)
    if bad:raise ValueError('Dependency pack unexpectedly contains pypims/CUDA packages: '+repr(bad))
    return dict(packages=len(records),python_distributions=len(python_names),contains_pypims=False,contains_cuda_packages=False)


def no_gpu_node(pci_root=Path('/sys/bus/pci/devices')):
    """Read physical PCI metadata without importing/initializing CUDA.
    不导入或初始化 CUDA，仅用物理 PCI 元数据核验无 NVIDIA GPU。
    """
    if not pci_root.is_dir():raise RuntimeError('Physical PCI inventory is unavailable')
    found=[]
    for device in pci_root.iterdir():
        vendor=device/'vendor';kind=device/'class'
        if vendor.is_file() and kind.is_file() and int(vendor.read_text().strip(),0)==0x10de:
            if int(kind.read_text().strip(),0)>>16==0x03:found.append(device.name)
    if found:raise RuntimeError('CPU-only acceptance requires a real no-GPU node: '+repr(found))
    return dict(physical_nvidia_display_devices=found,cuda_initialized=False)


def resource_threads(plan,mode,affinity,allocated,gpu_workers=0):
    """Keep CPU/OpenMP and GPU-stage limits independent and inside the allocation.
    CPU/OpenMP 与 GPU 阶段分别设置线程限制，并均受实际分配约束。
    """
    threads=plan['threads'] if mode=='cpu' else plan.get('gpu_threads',1) if mode=='gpu' else 1
    if isinstance(threads,bool) or not isinstance(threads,int) or threads<1 or threads>min(affinity,allocated):
        raise RuntimeError('Thread count exceeds the actual allocation')
    if mode=='gpu' and gpu_workers>min(affinity,allocated):
        raise RuntimeError('Allocate at least one host CPU per GPU worker')
    return threads


def extract_dependencies(archive,prefix):
    """Restore a known dependency-only pack into a new, reusable route/ABI prefix.
    将已知仅含依赖的环境包恢复到新的、可复用的安装路线/ABI 前缀。
    """
    if prefix.exists() or prefix.is_symlink():raise FileExistsError(prefix)
    with tarfile.open(archive) as t:
        members=t.getmembers();seen=set()
        for m in members:
            n=posixpath.normpath(m.name)
            if '\\' in m.name or n.startswith('/') or n=='..' or n.startswith('../'):raise ValueError('Unsafe environment pack path')
            if n in seen:raise ValueError('Duplicate environment pack path')
            seen.add(n)
            if not (m.isfile() or m.isdir() or m.issym() or m.islnk()):raise ValueError('Unexpected pack member type')
            if m.issym() or m.islnk():
                if '\\' in m.linkname:raise ValueError('Nonportable environment pack link')
                target=posixpath.normpath(posixpath.join(posixpath.dirname(m.name) if m.issym() else '',m.linkname))
                if target.startswith('/') or target=='..' or target.startswith('../'):raise ValueError('External environment pack link')
        prefix.mkdir(parents=True,exist_ok=False)
        t.extractall(prefix)


def state_bytes_equal(first,second):
    with (first/'output/state_index.csv').open() as f:a=list(csv.DictReader(f))
    with (second/'output/state_index.csv').open() as f:b=list(csv.DictReader(f))
    if a!=b:raise AssertionError('Exact saved-state indices differ')
    if len(a)!=11 or [float(r['time_s']) for r in a]!=list(range(0,101,10)):
        raise AssertionError('Expected the eleven complete installation-smoke snapshots')
    for row in a:
        cells,components=int(row['cells']),int(row['components'])
        if cells<1 or components!=4 or (first/'output'/row['file']).stat().st_size!=cells*components*8:
            raise AssertionError('Invalid saved-state byte count')
        if sha(first/'output'/row['file'])!=sha(second/'output'/row['file']):raise AssertionError('CPU states differ by route or thread count')
    if (first/'output/timestep_log.txt').read_bytes()!=(second/'output/timestep_log.txt').read_bytes():
        raise AssertionError('CPU timestep sequence differs')
    for name in ('h_gauges.dat','eta_gauges.dat','hU_gauges.dat','maximum_depth.bin'):
        if (first/'output'/name).read_bytes()!=(second/'output'/name).read_bytes():
            raise AssertionError('CPU gauge or maximum output differs by route/threads')
    return dict(passed=True,bitwise_states=True,bitwise_timesteps=True,bitwise_gauges_and_maximum=True,frames=len(a))


def probe(plan,abi,route,component,output):
    """Run inside the tested prefix, never in a source checkout or system-site venv.
    在被测前缀内执行，禁止使用源码遮蔽或 system-site 虚拟环境。
    """
    from pypims import flood
    prefix=Path(sys.prefix).resolve()
    if prefix!=Path(plan['prefix_root']).resolve()/('py'+abi.replace('.','')+'-'+route):
        raise AssertionError('Unexpected interpreter prefix')
    if Path(sys.base_prefix).resolve()!=prefix:raise AssertionError('This is not a standalone restored environment')
    components=('cpu','cuda') if component=='cuda' else ('cpu',)
    if component=='cpu' and importlib.util.find_spec('pypims_subgrid_cuda') is not None:
        raise AssertionError('CPU-only prefix unexpectedly contains the CUDA add-on')
    result=dict(passed=False,python=sys.version,sys_prefix=str(prefix),component=component,backends={})
    for backend in components:
        info=flood.backend_info(backend)
        if not info['available'] or info['sha256']!=plan['native_sha256'][abi][backend]:
            raise AssertionError('Native binary differs from the final portable build')
        if prefix not in Path(info['path']).resolve().parents:raise AssertionError('Native module is outside the clean prefix')
        wheel=next(r for r in plan['_assets'] if r['python']==abi and r['route']=='pip' and r['backend']==backend)
        root=Path(info['path']).parent.parent;checked={}
        with zipfile.ZipFile(wheel['_path']) as z:
            for name in z.namelist():
                if name.endswith('/') or '.dist-info/' in name:continue
                expected=hashlib.sha256(z.read(name)).hexdigest()
                if sha(root/name)!=expected:raise AssertionError('Native or bundled runtime bytes changed: '+name)
                checked[name]=expected
        linked=subprocess.check_output(['ldd',info['path']],text=True)
        if 'not found' in linked:raise AssertionError('A runtime dependency is missing')
        if backend=='cpu' and any(x in linked.lower() for x in ('libcuda','libcudart','libnvrtc')):
            raise AssertionError('CPU module links a CUDA dependency')
        result['backends'][backend]=dict(native=info,installed_code_and_runtime_sha256=checked,ldd=linked)
    if component=='cpu' and any(n.startswith('pypims_subgrid_cuda') for n in sys.modules):
        raise AssertionError('CPU import loaded the CUDA package')
    result['passed']=True;save(output,result)


def compare_gpu(first,second,output):
    import numpy as np
    from pypims.carlisle import mass_budget
    with (first/'output/state_index.csv').open() as f:a=list(csv.DictReader(f))
    with (second/'output/state_index.csv').open() as f:b=list(csv.DictReader(f))
    if a!=b:raise AssertionError('CPU/GPU smoke output indices differ')
    if len(a)!=11 or [float(r['time_s']) for r in a]!=list(range(0,101,10)):
        raise AssertionError('Incomplete CPU/GPU installation smoke')
    maximum=np.zeros(4);squared=count=0;momentum=0.
    for row in a:
        x=np.fromfile(first/'output'/row['file'],dtype='<f8').reshape(-1,4)
        y=np.fromfile(second/'output'/row['file'],dtype='<f8').reshape(-1,4)
        if x.shape!=y.shape or not np.isfinite(x).all() or not np.isfinite(y).all():raise AssertionError('Invalid smoke state')
        d=np.abs(x-y);maximum=np.maximum(maximum,d.max(0));squared+=float((d[:,0]**2).sum());count+=len(x)
        momentum=max(momentum,float(np.max(d[:,2:]/(1e-6+1e-8*np.abs(x[:,2:])))))
    x,y=mass_budget(first,100),mass_budget(second,100)
    sources=max(abs(x['actual_sources'][k]-y['actual_sources'][k])/max(abs(x['actual_sources'][k]),1.) for k in x['actual_sources'])
    maximum_map=float(np.max(np.abs(np.fromfile(first/'output/maximum_depth.bin',dtype='<f8')-np.fromfile(second/'output/maximum_depth.bin',dtype='<f8'))))
    rmse=float(np.sqrt(squared/count))
    result=dict(passed=bool(maximum[:2].max()<=1e-6 and rmse<=1e-7 and momentum<=1 and sources<=1e-8
        and maximum_map<=1e-6 and x['relative_mass_residual']<=1e-6 and y['relative_mass_residual']<=1e-6),
        max_field_difference=maximum.tolist(),depth_rmse_m=rmse,momentum_tolerance_ratio=momentum,
        actual_source_relative_difference=sources,max_depth_map_difference_m=maximum_map,budgets=[x,y],
        scope='Installation smoke only, not complete-event acceptance')
    save(output,result)
    if not result['passed']:raise AssertionError('CPU/GPU installation smoke differs')


def graphics(plan,abi,route,output):
    """Redraw genuine frozen arrays only; this is not a full-event CLI regression.
    只重画真实冻结数组；此项不是完整事件 CLI 后处理回归。
    """
    import numpy as np
    import pandas as pd
    from matplotlib.ft2font import FT2Font
    import pypims.postprocess as post
    prefix=Path(sys.prefix).resolve()
    expected=Path(plan['prefix_root']).resolve()/('py'+abi.replace('.','')+'-'+route)
    if prefix!=expected or Path(sys.base_prefix).resolve()!=prefix:raise AssertionError('Unexpected graphics interpreter prefix')
    if prefix not in Path(post.__file__).resolve().parents:raise AssertionError('Plotting imported a source checkout')
    cpu=json.loads((prefix/'pypims-clean-cpu-receipt.json').read_text())
    if cpu.get('passed') is not True:raise RuntimeError('Require the clean CPU installation first')
    config=plan.get('graphics')
    if not config or not config.get('enabled'):raise RuntimeError('A real frozen graphics-data package is required')
    for field in ('font','license'):
        item=config[field];path=Path(item['path'])
        if sha(path)!=item['sha256']:raise ValueError('Font/license checksum differs')
    font_path=Path(config['font']['path']);font=FT2Font(str(font_path))
    if not all(font.get_char_index(ord(c)) for c in '相对东向北距水深洪模亚网格共同时间仅最大差'):
        raise RuntimeError('The CJK font lacks required plot glyphs')
    manifest=Path(config['data_manifest']['path'])
    if sha(manifest)!=config['data_manifest']['sha256']:raise ValueError('Plot-data manifest checksum differs')
    data=json.loads(manifest.read_text());root=manifest.parent
    if data.get('source_kind')!='accepted_complete_carlisle_postprocess':
        raise RuntimeError('Synthetic/unknown arrays cannot certify real-data graphics')
    for item in data['files']:
        path=(root/item['path']).resolve()
        if root.resolve() not in path.parents or path.stat().st_size!=item['bytes'] or sha(path)!=item['sha256']:
            raise ValueError('Plot-data checksum/path differs')
    with np.load(root/'maxima.npz',allow_pickle=False) as arrays:
        if set(arrays.files)!={'DEM','HF','SG_25','SG_50','SG_100','SG_200'}:raise ValueError('Unexpected maximum-array keys')
        maxima={dx:arrays['HF' if dx==5 else 'SG_'+str(dx)].copy() for dx in (5,25,50,100,200)}
        if any(x.shape!=(600,920) for x in list(maxima.values())+[arrays['DEM']]):
            raise ValueError('The genuine Carlisle common domain must be retained')
    series=pd.read_csv(root/'point_hydrographs.csv');names=data['points']
    if len(names)!=18 or len(set(names))!=18 or set(series.point)!=set(names) or sorted(series.dx.unique())!=[5,25,50,100,200]:
        raise ValueError('Expected the original 18 points and five grids')
    if series.duplicated(['dx','point','time_s']).any() or not np.isfinite(series.depth_m).all():raise ValueError('Invalid frozen point data')
    for _,group in series.groupby(['dx','point']):
        if group.time_s.tolist()!=list(range(0,245701,900)):raise ValueError('Expected 274 frozen samples per grid/point')
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        post._figures(maxima,series,names[:3],output,'both',str(font_path))
    glyph=[str(w.message) for w in caught if 'Glyph' in str(w.message) and 'missing' in str(w.message)]
    if glyph:raise RuntimeError('Missing CJK glyphs: '+repr(glyph[:5]))
    files={p.name:sha(p) for p in output.glob('*.png')}
    expected={name+'.'+lang+'.png' for name in ('maximum_depth','depth_error','wet_extent','hydrographs') for lang in ('en','zh-CN')}
    if set(files)!=expected or any((output/n).read_bytes()[:8]!=b'\x89PNG\r\n\x1a\n' for n in files):raise RuntimeError('Missing or invalid bilingual PNGs')
    save(output/'graphics-receipt.json',dict(passed=True,scope='Graphics-only redraw of frozen real-data arrays and series',
        source_kind=data['source_kind'],source_provenance=data.get('source_provenance'),
        data_manifest_sha256=sha(manifest),font_sha256=config['font']['sha256'],font_license_sha256=config['license']['sha256'],
        python=sys.version,sys_prefix=str(prefix),figures_sha256=files,points=18,series_frames_per_point=274,
        full_event_cli_verified=False,model_run_performed=False,missing_glyphs=glyph))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--plan',type=Path,required=True)
    p.add_argument('--mode',choices=['cpu','gpu','probe','compare','graphics','graphics-probe'],required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--abi',choices=['3.10','3.11']);p.add_argument('--route',choices=['pip','conda'])
    p.add_argument('--component',choices=['cpu','cuda']);p.add_argument('--first',type=Path);p.add_argument('--second',type=Path)
    p.add_argument('--devices',nargs='+',type=int,default=[0])
    a=p.parse_args();plan=json.loads(a.plan.read_text(encoding='utf-8'))
    if plan.get('status')!='ready':raise ValueError('Freeze real dependency hashes before running this installation plan')
    root=Path(plan['assets_root']).resolve();manifest=root/'manifest.json'
    if sha(manifest)!=plan['assets_manifest_sha256']:raise ValueError('Installation assets manifest checksum differs')
    assets=json.loads(manifest.read_text(encoding='utf-8'))['files']
    expected={(abi,route,backend) for abi in ('3.10','3.11') for route in ('pip','conda') for backend in ('cpu','cuda')}
    if len(assets)!=8 or {(r.get('python'),r.get('route'),r.get('backend')) for r in assets}!=expected:
        raise ValueError('Require exactly the eight Linux ABI/route/backend artifacts')
    for row in assets:
        target=(root/row['path']).resolve()
        if root not in target.parents or target.stat().st_size!=row['bytes'] or sha(target)!=row['sha256']:
            raise ValueError('Installation artifact checksum/path differs')
        row['_path']=str(target)
    plan['_assets']=assets
    if sys.platform!='linux' or not os.environ.get('SLURM_JOB_ID'):raise RuntimeError('Use a real allocated Linux Slurm node')
    if a.mode=='probe':return probe(plan,a.abi,a.route,a.component,a.output)
    if a.mode=='compare':return compare_gpu(a.first,a.second,a.output)
    if a.mode=='graphics-probe':return graphics(plan,a.abi,a.route,a.output)
    if any(k.startswith('CONDA_OVERRIDE_') and v for k,v in os.environ.items()):raise RuntimeError('Simulated conda virtual packages are forbidden here')
    actual_glibc=os.confstr('CS_GNU_LIBC_VERSION')
    if actual_glibc!='glibc '+plan['required_glibc']:raise RuntimeError('This node does not have the required real glibc version')
    visible=[v for v in os.environ.get('CUDA_VISIBLE_DEVICES','').split(',') if v and v not in ('NoDevFiles','-1')]
    if a.mode in ('cpu','graphics') and (visible or os.environ.get('SLURM_JOB_GPUS')):raise RuntimeError('CPU-only acceptance must use an allocation without GPUs')
    if a.mode=='gpu' and (not visible or len(set(a.devices))!=len(a.devices) or any(d<0 or d>=len(visible) for d in a.devices)):
        raise RuntimeError('Select only actual allocated logical GPU devices')
    no_gpu=no_gpu_node() if a.mode in ('cpu','graphics') else None
    affinity=len(os.sched_getaffinity(0))
    threads=resource_threads(plan,a.mode,affinity,int(os.environ['SLURM_CPUS_PER_TASK']),len(a.devices) if a.mode=='gpu' else 0)
    if a.output.exists() or a.output.is_symlink():raise FileExistsError(a.output)
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    conda=shutil.which('conda')
    if not conda:raise RuntimeError('Load a real conda installation for offline dependency validation')
    info=json.loads(subprocess.check_output([conda,'info','--json'],text=True))
    save(out/'actual-conda-info.json',info)
    base_python=Path(info['root_prefix'])/'bin/python'
    if not base_python.is_file():raise FileNotFoundError(base_python)
    script=Path(__file__).resolve();report=dict(passed=False,status='running',mode=a.mode,node=platform.node(),
        job=os.environ['SLURM_JOB_ID'],glibc=actual_glibc,affinity_cpus=affinity,threads=threads,
        visible_devices=visible,scope='Real-node clean installation and short smoke; no full event',runs=[])
    report['no_gpu_node']=no_gpu
    report['allocated_cpus']=int(os.environ['SLURM_CPUS_PER_TASK'])
    report['gpu_worker_threads']=len(a.devices) if a.mode=='gpu' else 0
    report['physical_memory_bytes']=os.sysconf('SC_PHYS_PAGES')*os.sysconf('SC_PAGE_SIZE')
    report['filesystem_free_bytes']=shutil.disk_usage(Path(plan['prefix_root']).parent).free
    report['cgroup_memory_limits']={str(p):p.read_text().strip() for p in
        (Path('/sys/fs/cgroup/memory.max'),Path('/sys/fs/cgroup/memory/memory.limit_in_bytes')) if p.is_file()}
    def checkpoint():save(out/'acceptance.json',report)
    def run(args,name,env=None):
        started=time.monotonic()
        with (out/(name+'.log')).open('wb') as log:
            subprocess.run(list(map(str,args)),env=env,cwd=out,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=7200)
        report['runs'].append(dict(name=name,wall_seconds=time.monotonic()-started));checkpoint()
    checkpoint()
    try:
        if a.mode=='graphics':
            abi,route=a.abi or '3.11',a.route or 'pip'
            prefix=Path(plan['prefix_root']).resolve()/('py'+abi.replace('.','')+'-'+route)
            env=isolated(prefix);env['MPLCONFIGDIR']=str(out/'matplotlib-cache')
            run([prefix/'bin/python',script,'--plan',a.plan,'--mode','graphics-probe','--abi',abi,'--route',route,'--output',out],
                'graphics-only-redraw',env)
            report.update(passed=True,status='graphics_only_passed',full_event_cli_verified=False,model_run_performed=False)
            return
        if a.mode=='gpu':
            driver=ctypes.CDLL('libcuda.so.1');version=ctypes.c_int();count=ctypes.c_int()
            if driver.cuInit(0) or driver.cuDriverGetVersion(ctypes.byref(version)) or driver.cuDeviceGetCount(ctypes.byref(count)):
                raise RuntimeError('Actual CUDA driver/device probe failed')
            floor=plan['cuda_driver_floor'];minimum=int(floor.split('.')[0])*1000+int(floor.split('.')[1])*10
            if version.value<minimum or count.value!=len(visible):raise RuntimeError('Real driver capability or logical allocation differs')
            actual_cuda=next((r[1] for r in info['virtual_pkgs'] if r[0]=='__cuda'),None)
            if actual_cuda is None or tuple(map(int,actual_cuda.split('.')[:2]))<tuple(map(int,floor.split('.'))):
                raise RuntimeError('Actual conda CUDA virtual package does not meet the declared requirement')
            report['actual_cuda']=dict(driver_api_version=version.value,devices=count.value,conda_virtual=actual_cuda)
            report['nvidia_smi']=subprocess.check_output(['nvidia-smi','--query-gpu=name,driver_version','--format=csv,noheader'],text=True)
        for abi in ('3.10','3.11'):
            for route in ('pip','conda'):
                prefix=Path(plan['prefix_root']).resolve()/('py'+abi.replace('.','')+'-'+route)
                cpu_receipt=prefix/'pypims-clean-cpu-receipt.json'
                if a.mode=='cpu':
                    pack=plan['dependency_packs'][abi];path=Path(pack['path'])
                    if len(pack['sha256'])!=64 or sha(path)!=pack['sha256']:raise ValueError('Dependency-only pack checksum missing or wrong')
                    extract_dependencies(path,prefix)
                    clean=clean_dependency_prefix(prefix)
                    env=isolated(prefix);python=prefix/'bin/python'
                    env['OMP_NUM_THREADS']=str(threads)
                    env['MPLCONFIGDIR']=str(out/('matplotlib-cache-'+abi+'-'+route))
                    run([python,prefix/'bin/conda-unpack'],abi+'-'+route+'-unpack',env)
                    run([python,'-c','import importlib.util; assert importlib.util.find_spec("pypims") is None; assert importlib.util.find_spec("pypims_subgrid_cuda") is None'],abi+'-'+route+'-clean-prefix',env)
                    component='cpu'
                else:
                    receipt=json.loads(cpu_receipt.read_text())
                    if receipt.get('passed') is not True or receipt['python']!=abi or receipt['route']!=route:
                        raise RuntimeError('Require this route/ABI clean CPU installation first')
                    env=isolated(prefix);python=prefix/'bin/python';component='cuda'
                    env['OMP_NUM_THREADS']=str(threads)
                    env['MPLCONFIGDIR']=str(out/('matplotlib-cache-'+abi+'-'+route))
                    cpu_asset=next(r for r in assets if r['python']==abi and r['route']==route and r['backend']=='cpu')
                    if receipt['artifact_sha256']!=cpu_asset['sha256'] or receipt['dependency_pack_sha256']!=plan['dependency_packs'][abi]['sha256']:
                        raise RuntimeError('The clean CPU receipt does not identify this frozen installation')
                    run([python,'-c','import importlib.util; assert importlib.util.find_spec("pypims_subgrid_cuda") is None'],abi+'-'+route+'-addon-not-installed',env)
                artifact=next(r for r in assets if r['python']==abi and r['route']==route and r['backend']==component)
                if route=='pip':
                    run([python,'-m','pip','install','--no-index','--no-deps',artifact['_path']],abi+'-'+route+'-install',env)
                    run([python,'-m','pip','check'],abi+'-'+route+'-dependency-check',env)
                else:
                    run([base_python,script.with_name('check_conda_prefix_requirements.py'),'--prefix',prefix,
                        '--package',artifact['_path'],'--virtual-info',out/'actual-conda-info.json',
                        '--output',out/(abi+'-'+route+'-requirements.json')],abi+'-'+route+'-dependency-check')
                    # Explicit archive installation is audited against independently checked dependencies.
                    # 显式离线归档安装的依赖由独立检查记录核验，不冒称在线求解器验收。
                    run([conda,'install','--yes','--offline','--no-deps','--prefix',prefix,artifact['_path']],abi+'-'+route+'-install')
                    run([base_python,script.with_name('check_conda_prefix_requirements.py'),'--prefix',prefix,
                        '--package',artifact['_path'],'--virtual-info',out/'actual-conda-info.json',
                        '--output',out/(abi+'-'+route+'-postinstall-requirements.json')],abi+'-'+route+'-postinstall-dependency-check')
                probe_path=out/(abi+'-'+route+'-native.json')
                run([python,script,'--plan',a.plan,'--mode','probe','--abi',abi,'--route',route,
                     '--component',component,'--output',probe_path],abi+'-'+route+'-native',env)
                run([prefix/'bin/pypims-subgrid','info'],abi+'-'+route+'-console',env)
                if a.mode=='cpu':
                    smoke={};thread_controls={}
                    for ratio in (1,2):
                        for n in sorted(set([1,threads])):
                            case=out/('py'+abi.replace('.','')+'-'+route+'-ratio%d-t%d'%(ratio,n));smoke[(ratio,n)]=case
                            run([prefix/'bin/pypims-subgrid','smoke','--backend','cpu','--threads',n,'--ratio',ratio,'--case',case],abi+'-'+route+'-smoke-%d-%d'%(ratio,n),env)
                        thread_controls[str(ratio)]=state_bytes_equal(smoke[(ratio,1)],smoke[(ratio,threads)])
                    save(cpu_receipt,dict(passed=True,python=abi,route=route,job=os.environ['SLURM_JOB_ID'],
                        dependency_pack_sha256=pack['sha256'],artifact_sha256=artifact['sha256'],
                        assets_manifest_sha256=plan['assets_manifest_sha256'],dependency_prefix=clean,thread_controls=thread_controls,
                        native_probe=str(probe_path),smoke_cases={str(r):str(smoke[(r,1)]) for r in (1,2)},
                        scope='Fresh dependency-only prefix, no GPU allocation or CUDA add-on'))
                else:
                    for ratio in (1,2):
                        for backend in (['gpu','mgpu'] if len(a.devices)>1 else ['gpu']):
                            case=out/('py'+abi.replace('.','')+'-'+route+'-'+backend+'-ratio'+str(ratio))
                            devices=a.devices if backend=='mgpu' else a.devices[:1]
                            run([prefix/'bin/pypims-subgrid','smoke','--backend',backend,'--devices',*devices,'--ratio',ratio,'--case',case],abi+'-'+route+'-'+backend+'-'+str(ratio),env)
                            run([python,script,'--plan',a.plan,'--mode','compare','--first',receipt['smoke_cases'][str(ratio)],
                                '--second',case,'--output',out/(abi+'-'+route+'-'+backend+'-ratio'+str(ratio)+'-comparison.json')],abi+'-'+route+'-compare-'+backend+'-'+str(ratio),env)
                    save(prefix/'pypims-clean-gpu-receipt.json',dict(passed=True,python=abi,route=route,
                        job=os.environ['SLURM_JOB_ID'],artifact_sha256=artifact['sha256'],actual_cuda=report['actual_cuda'],native_probe=str(probe_path)))
            if a.mode=='cpu':
                for ratio in (1,2):
                    first=out/('py'+abi.replace('.','')+'-pip-ratio%d-t1'%ratio)
                    second=out/('py'+abi.replace('.','')+'-conda-ratio%d-t1'%ratio)
                    report.setdefault('route_comparisons',[]).append(dict(python=abi,ratio=ratio,**state_bytes_equal(first,second)))
        report.update(passed=True,status='clean_install_and_smoke_passed')
    except BaseException as error:
        report.update(passed=False,status='failed',error=repr(error));raise
    finally:checkpoint()


if __name__=='__main__':main()
