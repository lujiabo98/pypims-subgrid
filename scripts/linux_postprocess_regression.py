"""Regress the installed Linux saved-snapshot CLI using a private verified bundle.
使用私有、已核验的数据包，核验已安装的 Linux 保存时刻后处理 CLI；不运行求解器。
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import time
import zipfile


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(8*1024*1024),b''):h.update(chunk)
    return h.hexdigest()


def save(path,value):
    Path(path).write_text(json.dumps(value,indent=2,ensure_ascii=True)+'\n',encoding='utf-8')


def relative_member(name):
    """Require portable literal paths, without normalization hiding aliases.
    要求可移植的字面路径，不使用会隐藏别名的路径规范化。
    """
    if not isinstance(name,str) or not name or '\\' in name or ':' in name or '\x00' in name:
        raise ValueError('Unsafe bundle member name')
    p=PurePosixPath(name)
    if p.is_absolute() or any(part in ('','.','..') for part in name.split('/')):
        raise ValueError('Unsafe bundle member path: '+name)
    return p


def extract_verified(bundle,expected_sha256,target):
    """Validate the complete allowlist before extracting ordinary files only.
    先验证完整白名单，再仅解压普通文件，禁止链接和额外成员。
    """
    if digest(bundle)!=expected_sha256.lower():raise ValueError('Private bundle checksum mismatch')
    if target.exists() or target.is_symlink():raise FileExistsError(target)
    with zipfile.ZipFile(bundle) as archive:
        infos=archive.infolist();seen={};components={};files={};dirs=set()
        for item in infos:
            raw=item.filename[:-1] if item.is_dir() else item.filename
            p=relative_member(raw);fold=str(p).casefold()
            if fold in seen:raise ValueError('Duplicate or case-colliding bundle member')
            seen[fold]=raw
            for component in [p]+list(p.parents)[:-1]:
                name=str(component);key=name.casefold()
                if key in components and components[key]!=name:raise ValueError('Case-colliding directory spelling')
                components[key]=name
            kind=stat.S_IFMT(item.external_attr>>16)
            if item.flag_bits&1:raise ValueError('Encrypted bundle members are unsupported')
            if item.is_dir():
                if kind not in (0,stat.S_IFDIR):raise ValueError('Non-directory member type')
                dirs.add(str(p))
            else:
                if kind not in (0,stat.S_IFREG):raise ValueError('Links or special members are forbidden')
                files[str(p)]=item
        if 'bundle-manifest.json' not in files:raise ValueError('Missing bundle manifest')
        if files['bundle-manifest.json'].file_size>16*1024*1024:raise ValueError('Oversized bundle manifest')
        manifest=json.loads(archive.read('bundle-manifest.json'))
        if manifest.get('schema')!='pypims-postprocess-reference-bundle-v1':
            raise ValueError('Unsupported private bundle schema')
        allowed={};case_names=set()
        for row in manifest['files']:
            name=str(relative_member(row['path']));fold=name.casefold()
            if name=='bundle-manifest.json' or fold in case_names:raise ValueError('Duplicate manifest path')
            if not name.startswith('payload/'):raise ValueError('Payload file outside the allowed root')
            if not re.fullmatch('[0-9a-fA-F]{64}',row['sha256']):raise ValueError('Invalid member SHA-256')
            if isinstance(row['bytes'],bool) or not isinstance(row['bytes'],int) or row['bytes']<0:
                raise ValueError('Invalid member byte count')
            allowed[name]=row;case_names.add(fold)
        if set(files)!=(set(allowed)|{'bundle-manifest.json'}):raise ValueError('Unlisted or missing bundle files')
        parents={str(p) for name in allowed for p in PurePosixPath(name).parents if str(p)!='.'}
        if dirs-parents:raise ValueError('Unlisted empty directory in bundle')
        if any(parent.casefold() in case_names for parent in parents):raise ValueError('File/directory collision')
        for name,row in allowed.items():
            if files[name].file_size!=row['bytes']:raise ValueError('Member byte count differs: '+name)
        for required in ('reference.json','observations.json','runs-index.json'):
            if 'payload/'+required not in allowed:raise ValueError('Missing portable manifest: '+required)
        target.mkdir(parents=True,exist_ok=False)
        for name,row in allowed.items():
            destination=target.joinpath(*PurePosixPath(name).parts)
            destination.parent.mkdir(parents=True,exist_ok=True)
            with archive.open(files[name]) as source,destination.open('xb') as stream:
                shutil.copyfileobj(source,stream,8*1024*1024)
            if digest(destination)!=row['sha256'].lower():raise ValueError('Extracted checksum mismatch: '+name)
        (target/'bundle-manifest.json').write_bytes(archive.read('bundle-manifest.json'))
    return manifest


def no_gpu_node():
    """Read PCI metadata without importing or initializing any CUDA runtime.
    只读取 PCI 元数据，不导入或初始化任何 CUDA 运行库。
    """
    root=Path('/sys/bus/pci/devices')
    if sys.platform!='linux' or not root.is_dir():raise RuntimeError('Real Linux PCI inventory is required')
    found=[]
    for device in root.iterdir():
        vendor=device/'vendor';kind=device/'class'
        if vendor.is_file() and kind.is_file() and int(vendor.read_text().strip(),0)==0x10de:
            if int(kind.read_text().strip(),0)>>16==0x03:found.append(device.name)
    if found:raise RuntimeError('Actual no-GPU CPU allocation required: '+repr(found))
    return dict(physical_nvidia_display_devices=found,cuda_initialized=False)


def assert_no_cuda():
    """Inspect Python/native mappings; do not request a CUDA device probe.
    检查 Python 与原生映射，不执行 CUDA 设备探测。
    """
    modules=[n for n in sys.modules if n.startswith(('pypims_subgrid_cuda','pycuda','cupy','numba.cuda'))]
    maps=Path('/proc/self/maps')
    libraries=[] if not maps.is_file() else sorted({line.split()[-1] for line in maps.read_text().splitlines()
        if re.search(r'/(?:libcuda|libcudart|libcublas)[^/]*\.so',line)})
    if modules or libraries:raise AssertionError('Unexpected CUDA module/runtime load')
    return dict(imported_cuda_modules=modules,mapped_cuda_libraries=libraries)


TABLES={
    'maximum_metrics.json':['dx'],
    'dynamic_metrics.csv':['dx','time_s'],
    'point_hydrographs.csv':['dx','point','time_s'],
    'point_peaks.csv':['dx','point'],
    'summary.csv':['dx'],
    'observation_metrics.json':['station','dx'],
    'observation_hydrographs.csv':['station','dx','time_s'],
}
EXACT={'n','cells','coarsening','peak_time_s','time_s','dx'}


def compare_table(reference,candidate,keys):
    """Compare independently aligned complete tables at the frozen arithmetic gate.
    独立按完整键对齐表格，并使用冻结的同数据算术门槛。
    """
    import numpy as np
    import pandas as pd
    def load(path):
        return pd.DataFrame(json.loads(path.read_text())) if path.suffix=='.json' else pd.read_csv(path)
    a,b=load(reference),load(candidate)
    if set(a.columns)!=set(b.columns):raise AssertionError('Table schema differs: '+candidate.name)
    if a.duplicated(keys).any() or b.duplicated(keys).any():raise AssertionError('Duplicate table keys')
    a=a.set_index(keys).sort_index();b=b.set_index(keys).sort_index()
    if not a.index.equals(b.index):raise AssertionError('Table key coverage differs: '+candidate.name)
    result=dict(kind='table',name=candidate.name,rows=len(a),fields={})
    for field in a.columns:
        if pd.api.types.is_numeric_dtype(a[field]):
            x=a[field].to_numpy(dtype=float);y=pd.to_numeric(b[field],errors='raise').to_numpy(dtype=float)
            if not np.isfinite(x).all() or not np.isfinite(y).all():raise AssertionError('Nonfinite table values')
            difference=np.abs(x-y);allowed=0. if field in EXACT else 1e-12+1e-12*np.abs(x)
            passed=bool(np.all(difference<=allowed))
            result['fields'][field]=dict(passed=passed,exact_required=field in EXACT,
                max_absolute_error=float(np.max(difference,initial=0.)))
        else:
            passed=bool(np.array_equal(a[field].to_numpy(),b[field].to_numpy()))
            result['fields'][field]=dict(passed=passed,exact_required=True)
    result['passed']=all(v['passed'] for v in result['fields'].values())
    if not result['passed']:raise AssertionError('Same-input table regression failed: '+candidate.name+' '+json.dumps(result))
    return result


def compare_maxima(reference,candidate):
    """Keep coverage masks and all six arrays, including DEM, explicit.
    显式检查覆盖掩膜以及包含 DEM 在内的全部六个数组。
    """
    import numpy as np
    result=dict(kind='maximum-arrays',arrays={},passed=True)
    with np.load(reference,allow_pickle=False) as a,np.load(candidate,allow_pickle=False) as b:
        expected={'DEM','HF','SG_25','SG_50','SG_100','SG_200'}
        if set(a.files)!=expected or set(b.files)!=expected:raise AssertionError('Maximum array coverage differs')
        for name in sorted(expected):
            x,y=a[name],b[name]
            if x.shape!=(600,920) or x.shape!=y.shape:raise AssertionError('Maximum shape differs')
            if np.isinf(x).any() or np.isinf(y).any() or not np.array_equal(np.isnan(x),np.isnan(y)):
                raise AssertionError('Maximum finite/NoData coverage differs')
            keep=np.isfinite(x);d=np.abs(x[keep]-y[keep]);passed=bool(np.all(d<=1e-12+1e-12*np.abs(x[keep])))
            result['arrays'][name]=dict(passed=passed,cells=int(keep.sum()),max_absolute_error=float(np.max(d,initial=0.)))
            if not passed:raise AssertionError('Maximum array changed: '+name)
    return result


def check_coverage(folder,observations):
    """Check fixed event, 18-point and inclusive observation support separately.
    分别核对固定事件、18 点及包含两端的观测覆盖。
    """
    import pandas as pd
    series=pd.read_csv(folder/'point_hydrographs.csv');times=list(range(0,245701,900))
    if len(series)!=5*18*274 or series.point.nunique()!=18:raise AssertionError('18-point coverage differs')
    if set(series.dx)!={5,25,50,100,200}:raise AssertionError('Point resolutions differ')
    for _,group in series.groupby(['dx','point']):
        if sorted(group.time_s)!=times:raise AssertionError('Point snapshot support differs')
    dynamic=pd.read_csv(folder/'dynamic_metrics.csv')
    if len(dynamic)!=4*274 or set(dynamic.dx)!={25,50,100,200}:raise AssertionError('Dynamic coverage differs')
    for _,group in dynamic.groupby('dx'):
        if sorted(group.time_s)!=times:raise AssertionError('Dynamic time support differs')
    if observations:
        metrics=pd.DataFrame(json.loads((folder/'observation_metrics.json').read_text()))
        hydro=pd.read_csv(folder/'observation_hydrographs.csv')
        if len(metrics)!=15 or set(metrics.n)!={273} or metrics.station.nunique()!=3:
            raise AssertionError('Expected 273 observations in each of 15 station/grid groups')
        if len(hydro)!=15*273 or hydro.groupby(['station','dx']).ngroups!=15:
            raise AssertionError('Observation hydrograph coverage differs')
        for _,group in hydro.groupby(['station','dx']):
            if sorted(group.time_s)!=list(range(900,245701,900)):
                raise AssertionError('Observation endpoint/time support differs')


def check_figures(folder,protocol):
    """Verify signatures, provenance, decoding and nonblank bilingual figures.
    检查双语图的签名、来源、解码和非空内容。
    """
    import numpy as np
    from PIL import Image
    expected={family+'.'+lang+'.png' for family in ('maximum_depth','depth_error','wet_extent','hydrographs')
              for lang in ('en','zh-CN')}
    if expected!={p.name for p in folder.glob('*.png')}:raise AssertionError('Missing/extra bilingual PNG')
    results={}
    for name in sorted(expected):
        path=folder/name
        with path.open('rb') as stream:
            if stream.read(8)!=b'\x89PNG\r\n\x1a\n':raise AssertionError('Invalid PNG signature')
        if digest(path)!=protocol['figure_sha256'][name]:raise AssertionError('Figure provenance mismatch')
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            width,height=image.size;pixels=np.asarray(image.convert('RGB'))
            if width<1000 or height<300 or not np.ptp(pixels):raise AssertionError('Blank or truncated PNG')
        results[name]=dict(sha256=digest(path),bytes=path.stat().st_size,width=width,height=height)
    return results


def run(args):
    """Run from an installed CPU prefix; never execute the flood solver.
    从已安装 CPU 前缀运行；不执行洪水求解器。
    """
    if args.output.exists() or args.output.is_symlink():raise FileExistsError(args.output)
    out=args.output.resolve()
    bundle=args.bundle.resolve();font=args.font_zh.resolve();license_file=args.font_license.resolve()
    out.mkdir(parents=True,exist_ok=False)
    report=dict(passed=False,status='running',scope='Linux installed saved-snapshot postprocess only; no solver run',
        python=sys.version,prefix=sys.prefix,bundle_sha256=args.bundle_sha256,steps=[],comparisons=[])
    def checkpoint():save(out/'linux-postprocess-regression.json',report)
    checkpoint()
    try:
        report['cpu_node']=no_gpu_node()
        report['cuda_before_import']=assert_no_cuda()
        import numpy as np
        import pandas as pd
        from pypims import flood,postprocess
        prefix=Path(sys.prefix).resolve();module=Path(postprocess.__file__).resolve()
        if prefix not in module.parents:raise RuntimeError('Use the standalone installed prefix, not a source checkout/target')
        if importlib.util.find_spec('pypims_subgrid_cuda') is not None:raise RuntimeError('CPU-only prefix unexpectedly contains CUDA addon')
        info=flood.backend_info('cpu')
        if not info.get('available') or info.get('cuda') is not False:raise RuntimeError('A CPU-only native installation is required')
        native=Path(info['path']).resolve()
        if prefix not in native.parents or digest(native)!=info['sha256']:raise AssertionError('Actual CPU native provenance differs')
        if args.expected_cpu_sha256 and info['sha256']!=args.expected_cpu_sha256.lower():
            raise AssertionError('CPU native differs from the accepted binary')
        report.update(numpy=np.__version__,pandas=pd.__version__,postprocess_path=str(module),postprocess_sha256=digest(module),native=info)
        manifest=extract_verified(bundle,args.bundle_sha256,out/'extracted');payload=out/'extracted/payload'
        expected=args.expected_postprocess_sha256 or manifest.get('expected_postprocess_sha256')
        if not expected or digest(module)!=expected:raise RuntimeError('Installed postprocessor differs from frozen bundle')
        report['bundle_manifest_sha256']=digest(out/'extracted/bundle-manifest.json')
        for path,expected in ((font,args.font_sha256),(license_file,args.font_license_sha256)):
            if not path.is_file() or (expected and digest(path)!=expected.lower()):raise ValueError('Frozen font/license checksum differs')
        if 'SIL OPEN FONT LICENSE' not in license_file.read_text(encoding='utf-8'):
            raise ValueError('The retained Noto OFL license is required')
        os.environ['MPLCONFIGDIR']=str(out/'matplotlib')
        from matplotlib import font_manager
        if font_manager.FontProperties(fname=str(font)).get_name()!='Noto Sans CJK SC':
            raise ValueError('Use the frozen Noto Sans CJK SC font')
        report['font']=dict(path=str(font),sha256=digest(font),license_path=str(license_file),license_sha256=digest(license_file))
        env=dict(os.environ)
        for key in ('PYTHONPATH','PYTHONHOME'):env.pop(key,None)
        env.update(PYTHONNOUSERSITE='1',PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',MPLBACKEND='Agg',
                   MPLCONFIGDIR=str(out/'matplotlib'),OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1')
        for mode in ('without-observations','with-observations'):
            command=[sys.executable,'-I','-B','-m','pypims.cli','carlisle','postprocess',
                '--runs-index',str(payload/'runs-index.json'),'--reference-manifest',str(payload/'reference.json'),
                '--output',str(out/mode),'--language','both','--font-zh',str(font)]
            if mode=='with-observations':command+=['--observations-manifest',str(payload/'observations.json')]
            started=time.monotonic();log=out/(mode+'.log')
            with log.open('xb') as stream:
                completed=subprocess.run(command,cwd=payload,env=env,stdout=stream,stderr=subprocess.STDOUT,timeout=args.timeout)
            text=log.read_text(encoding='utf-8',errors='replace')
            report['steps'].append(dict(mode=mode,command=command,exit_code=completed.returncode,
                wall_seconds=time.monotonic()-started,log_sha256=digest(log)))
            checkpoint()
            if completed.returncode:raise RuntimeError('Installed CLI failed: '+mode)
            if re.search(r'Glyph\s+\d+[^\n]*missing',text,re.IGNORECASE):raise AssertionError('Missing CJK glyph in CLI output')
            folder=out/mode;protocol=json.loads((folder/'evaluation_protocol.json').read_text())
            if not protocol.get('passed') or protocol.get('wet_threshold_m')!=.03 or protocol.get('common_shape')!=[600,920]:
                raise AssertionError('Frozen evaluation protocol differs')
            with_obs=mode=='with-observations'
            if not with_obs and (not protocol['observations'].startswith('skipped') or list(folder.glob('observation*'))):
                raise AssertionError('Observation-free mode did not skip explicitly')
            check_coverage(folder,with_obs)
            report.setdefault('figures',{})[mode]=check_figures(folder,protocol)
            baseline=payload/'baseline'/mode
            for name,keys in TABLES.items():
                if not with_obs and name.startswith('observation'):continue
                report['comparisons'].append(dict(mode=mode,**compare_table(baseline/name,folder/name,keys)))
            report['comparisons'].append(dict(mode=mode,**compare_maxima(baseline/'maxima.npz',folder/'maxima.npz')))
            checkpoint()
        for name in TABLES:
            if name.startswith('observation'):continue
            if (out/'without-observations'/name).read_bytes()!=(out/'with-observations'/name).read_bytes():
                raise AssertionError('Observation option changed HF-reference tables')
        compare_maxima(out/'without-observations/maxima.npz',out/'with-observations/maxima.npz')
        for row in manifest['files']:
            if digest(out/'extracted'/row['path'])!=row['sha256'].lower():raise AssertionError('Immutable payload changed')
        report['cuda_after_evaluation']=assert_no_cuda()
        report.update(passed=True,status='linux_postprocess_passed',table_tolerance=dict(absolute=1e-12,relative=1e-12),
            observation_samples_per_group=273,observation_groups=15,input_files_rehashed=len(manifest['files']))
    except BaseException as error:
        report.update(passed=False,status='failed',error=repr(error));raise
    finally:checkpoint()
    print(json.dumps(dict(passed=True,status=report['status'],output=str(out)),ensure_ascii=True))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bundle',type=Path,required=True);p.add_argument('--bundle-sha256',required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--font-zh',type=Path,required=True)
    p.add_argument('--font-license',type=Path,required=True)
    p.add_argument('--font-sha256');p.add_argument('--font-license-sha256')
    p.add_argument('--expected-postprocess-sha256');p.add_argument('--expected-cpu-sha256')
    p.add_argument('--timeout',type=int,default=14400)
    args=p.parse_args()
    if args.timeout<=0:raise ValueError('Positive CLI timeout required')
    if not re.fullmatch('[0-9a-fA-F]{64}',args.bundle_sha256):raise ValueError('A frozen bundle SHA-256 is required')
    run(args)


if __name__=='__main__':main()
