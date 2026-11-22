"""Freeze a small Linux package/install-tool transfer without dependency repacking.
冻结 Linux 安装包与工具的小型传输包，不重复打包大型依赖环境。
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import tarfile
import tempfile
import zipfile


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for data in iter(lambda:f.read(8*1024*1024),b''):h.update(data)
    return h.hexdigest()


def absolute_posix(value):
    path=PurePosixPath(value)
    if not path.is_absolute() or str(path)=='/' or '..' in path.parts or '\\' in value:
        raise ValueError('Use a specific absolute Linux path')
    return str(path)


def native_reference(path):
    data=json.loads(Path(path).read_text(encoding='utf-8'))
    if isinstance(data,list):
        result={}
        for row in data:
            abi='3.'+row['python'][1:] if row['python'] in ('310','311') else row['python']
            expected=row.get('sha256',row.get('native_sha256'))
            if abi in result and result[abi]!=expected:raise ValueError('Reference routes disagree on native bytes')
            result[abi]=expected
    else:result=data.get('native_sha256',data)
    if set(result)!={'3.10','3.11'}:raise ValueError('Both accepted native ABIs are required')
    for values in result.values():
        if set(values)!={'cpu','cuda'} or any(not re.fullmatch('[0-9a-f]{64}',v) for v in values.values()):
            raise ValueError('Explicit native SHA-256 values are required')
    return result


def conda_info(path):
    if path.name.endswith('.conda'):
        from conda_package_handling.api import extract
        with tempfile.TemporaryDirectory(prefix='pypims-transfer-conda-') as tmp:
            extract(str(path),dest_dir=tmp)
            root=Path(tmp);metadata=json.loads((root/'info/index.json').read_text())
            contents={p.relative_to(root).as_posix():sha(p) for p in root.rglob('*') if p.is_file()}
    else:
        with tarfile.open(path) as archive:
            metadata=json.load(archive.extractfile('info/index.json'))
            contents={m.name:hashlib.sha256(archive.extractfile(m).read()).hexdigest() for m in archive.getmembers() if m.isfile()}
    native={n:s for n,s in contents.items() if n.endswith('.so') and ('/_flood_cpu.' in n or '/_backend.' in n)}
    return metadata,native,contents


def package_rows(artifacts,natives,wheels=None):
    wheels=artifacts if wheels is None else wheels
    rows=[]
    for abi in ('3.10','3.11'):
        tag=abi.replace('.','')
        for backend,name in (('cpu','pypims_subgrid'),('cuda','pypims_subgrid_cuda12')):
            choices=list(wheels.glob(name+'-0.1.0-cp'+tag+'-cp'+tag+'-manylinux2014_x86_64*.whl'))
            if len(choices)!=1:raise ValueError('Expected exactly one final Linux wheel for '+abi+' '+backend)
            wheel=choices[0]
            with zipfile.ZipFile(wheel) as archive:
                binary=[n for n in archive.namelist() if n.endswith('.so') and ('/_flood_cpu.' in n or '/_backend.' in n)]
                if len(binary)!=1 or hashlib.sha256(archive.read(binary[0])).hexdigest()!=natives[abi][backend]:
                    raise ValueError('Final wheel native bytes differ from the accepted portable build')
                wheel_files={n:hashlib.sha256(archive.read(n)).hexdigest() for n in archive.namelist()
                             if not n.endswith('/') and '.dist-info/' not in n}
            rows.append(dict(path='wheels/'+wheel.name,local=str(wheel),route='pip',python=abi,backend=backend,
                             bytes=wheel.stat().st_size,sha256=sha(wheel)))
            base='pypims-subgrid'+('-cuda12' if backend=='cuda' else '')
            choices=[p for p in (artifacts/'linux-x86_64').glob(base+'-0.1.0-py'+tag+'_'+('cpu' if backend=='cpu' else 'cuda12')+'_0.*')
                     if p.name.endswith(('.conda','.tar.bz2'))]
            if len(choices)!=1:raise ValueError('Expected exactly one final Linux conda package for '+abi+' '+backend)
            package=choices[0];metadata,native,contents=conda_info(package)
            if metadata.get('subdir')!='linux-64' or metadata.get('name')!=base or metadata.get('version')!='0.1.0':
                raise ValueError('Conda name/version/platform differs')
            if len(native)!=1 or next(iter(native.values()))!=natives[abi][backend]:
                raise ValueError('Conda native bytes differ from the final wheel/portable build')
            site='lib/python'+abi+'/site-packages/'
            mismatched=[n for n,value in wheel_files.items() if contents.get(site+n)!=value]
            if mismatched:raise ValueError('Wheel/conda Python or runtime bytes differ: '+repr(mismatched[:5]))
            if backend=='cuda' and '__cuda >=12.2' not in metadata.get('depends',[]):
                raise ValueError('Use the Linux driver-capability declaration __cuda >=12.2')
            rows.append(dict(path='conda/'+package.name,local=str(package),route='conda',python=abi,backend=backend,
                             bytes=package.stat().st_size,sha256=sha(package)))
    return rows


def graphics_data(directory):
    """Use only files hash-linked by the actual accepted postprocessing protocol.
    只接收真实已验收后处理协议通过哈希关联的数组与过程线。
    """
    root=Path(directory);protocol_path=root/'evaluation_protocol.json'
    protocol=json.loads(protocol_path.read_text(encoding='utf-8'))
    if protocol.get('passed') is not True or protocol.get('common_shape')!=[600,920] or protocol.get('wet_threshold_m')!=.03:
        raise ValueError('A verified complete Carlisle postprocessing source is required')
    result=[]
    for name in ('maxima.npz','point_hydrographs.csv'):
        path=root/name
        if protocol['data_sha256'].get(name)!=sha(path):raise ValueError('Real plot-data source checksum differs')
        result.append(dict(path=name,bytes=path.stat().st_size,sha256=sha(path),local=str(path)))
    with (root/'point_hydrographs.csv').open(encoding='utf-8',newline='') as f:
        points=list(dict.fromkeys(row['point'] for row in csv.DictReader(f)))
    if len(points)!=18:raise ValueError('Expected the original eighteen point IDs')
    result.append(dict(path=protocol_path.name,bytes=protocol_path.stat().st_size,sha256=sha(protocol_path),local=str(protocol_path)))
    manifest=dict(source_kind='accepted_complete_carlisle_postprocess',points=points,
                  source_provenance=dict(evaluation_protocol_sha256=sha(protocol_path),
                    reference_manifest_sha256=protocol.get('reference_manifest_sha256'),runs_index_sha256=protocol.get('runs_index_sha256')),
                  files=[{k:v for k,v in row.items() if k!='local'} for row in result],
                  scope='Graphics-only inputs; a redraw does not certify the complete CLI')
    return result,manifest


def build(args):
    if args.output.exists():raise FileExistsError(args.output)
    remote=absolute_posix(args.remote_root);prefix=absolute_posix(args.prefix_root)
    if remote==prefix or prefix.startswith(remote+'/assets/'):raise ValueError('Keep runtime prefixes separate from package assets')
    natives=native_reference(args.native_reference);rows=package_rows(args.artifacts.resolve(),natives,
        args.wheels.resolve() if getattr(args,'wheels',None) else None)
    sources={};files={}
    for row in rows:
        sources['assets/'+row['path']]=Path(row['local'])
    assets=dict(files=[{k:v for k,v in row.items() if k!='local'} for row in rows],scope='Eight frozen Linux installation artifacts, not full-event evidence')
    files['assets/manifest.json']=(json.dumps(assets,indent=2)+'\n').encode('utf-8')
    if not re.fullmatch('[0-9a-f]{64}',args.dependency310_sha256):raise ValueError('Freeze the existing Python 3.10 dependency pack checksum')
    packs={'3.10':dict(path=absolute_posix(args.dependency310),sha256=args.dependency310_sha256),
           '3.11':dict(path=absolute_posix(args.dependency311_root)+'/python311-linux-glibc217.tar.gz',sha256=None)}
    graphics=dict(enabled=False,pending='Provide hash-linked real maxima/series before a graphics-only run')
    external=[];ready=False
    if args.dependency311_manifest:
        dependency=json.loads(args.dependency311_manifest.read_text(encoding='utf-8'))
        if dependency.get('python')!='3.11' or dependency.get('contains_pypims') is not False or dependency.get('contains_cuda_packages') is not False:
            raise ValueError('Require the dependency-only Python 3.11 preparation manifest')
        if dependency.get('solver_virtual_targets')!={'__glibc':'2.17','__archspec':'x86_64'}:
            raise ValueError('Require generic x86_64/glibc 2.17 dependency solving')
        byname={r['path']:r for r in dependency['files']}
        for name in ('python311-linux-glibc217.tar.gz','font/NotoSansCJKsc-Regular.otf','font/OFL.txt'):
            if name not in byname or not re.fullmatch('[0-9a-f]{64}',byname[name]['sha256']):raise ValueError('Missing frozen dependency/font file')
            external.append(dict(remote=absolute_posix(args.dependency311_root)+'/'+name,**byname[name]))
        packs['3.11']['sha256']=byname['python311-linux-glibc217.tar.gz']['sha256'];ready=True
        if args.plot_data:
            plot_files,plot_manifest=graphics_data(args.plot_data)
            for row in plot_files:sources['plot-data/'+row['path']]=Path(row['local'])
            data=(json.dumps(plot_manifest,indent=2)+'\n').encode('utf-8');files['plot-data/manifest.json']=data
            graphics=dict(enabled=True,font=dict(path=absolute_posix(args.dependency311_root)+'/font/NotoSansCJKsc-Regular.otf',sha256=byname['font/NotoSansCJKsc-Regular.otf']['sha256']),
                license=dict(path=absolute_posix(args.dependency311_root)+'/font/OFL.txt',sha256=byname['font/OFL.txt']['sha256']),
                data_manifest=dict(path=remote+'/plot-data/manifest.json',sha256=hashlib.sha256(data).hexdigest()))
    elif not args.allow_pending_dependencies:
        raise ValueError('Supply the frozen Python 3.11 dependency manifest or explicitly request a pending review bundle')
    plan=dict(status='ready' if ready else 'dependency_pack_pending',assets_root=remote+'/assets',
              assets_manifest_sha256=hashlib.sha256(files['assets/manifest.json']).hexdigest(),prefix_root=prefix,
              dependency_packs=packs,native_sha256=natives,threads=12,gpu_threads=2,required_glibc='2.17',
              cuda_driver_floor='12.2',graphics=graphics,
              scope='Real no-GPU CPU install first; real allocated GPU add-on stage second; full numerical events are separate')
    files['plan.json']=(json.dumps(plan,indent=2)+'\n').encode('utf-8')
    source=Path(__file__).resolve().parent
    for name in ('linux_install_acceptance.py','check_conda_prefix_requirements.py','linux_clean_install_cpu.slurm','linux_clean_install_gpu.slurm'):
        sources['scripts/'+name]=source/name
    for name,path in sources.items():files[name]=path.read_bytes()
    manifest=dict(status=plan['status'],scope='Transfer verification only; no installation or numerical acceptance',
                  files=[dict(path=n,bytes=len(data),sha256=hashlib.sha256(data).hexdigest()) for n,data in sorted(files.items())],
                  external_dependency_files=external,
                  external_existing_py310_pack=packs['3.10'])
    files['transfer-manifest.json']=(json.dumps(manifest,indent=2)+'\n').encode('utf-8')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(args.output,'x',zipfile.ZIP_DEFLATED,compresslevel=1) as archive:
        for name,data in sorted(files.items()):archive.writestr(name,data)
    args.output.with_suffix('.plan.json').write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8')
    result=dict(path=str(args.output),bytes=args.output.stat().st_size,sha256=sha(args.output),status=plan['status'],artifacts=len(rows),
                dependency_packs_included=False,graphics_inputs_included=bool(args.plot_data and graphics.get('enabled')))
    args.output.with_suffix('.transfer.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('artifacts','native-reference','output'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--wheels',type=Path,help='Explicit final wheel directory / 显式指定最终 wheel 目录')
    for name in ('remote-root','prefix-root','dependency310','dependency310-sha256','dependency311-root'):
        p.add_argument('--'+name,required=True)
    p.add_argument('--dependency311-manifest',type=Path)
    p.add_argument('--allow-pending-dependencies',action='store_true')
    p.add_argument('--plot-data',type=Path)
    print(json.dumps(build(p.parse_args())))


if __name__=='__main__':main()
