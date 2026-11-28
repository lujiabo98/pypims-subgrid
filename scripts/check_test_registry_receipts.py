"""Gate production uploads on the exact complete test-registry receipt matrix.
正式上传前，只读核验完整、精确的测试注册表收据矩阵；不替代硬件验收。
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import tarfile
from urllib.parse import urlsplit

from collect_accepted import accepted_entries
from verify_registry_artifacts import TEST_CHANNEL, TEST_INDEX, PYPI_INDEX, expected_conda_url, wheel_payload
import testpypi_files


PLATFORMS={'ubuntu-22.04':'linux-x86_64','windows-2022':'windows-x86_64'}


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(8*1024*1024),b''):h.update(block)
    return h.hexdigest()


def read(path):
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('Duplicate JSON key: '+key)
            result[key]=value
        return result
    return json.loads(Path(path).read_text(encoding='utf-8'),object_pairs_hook=unique)


def require(condition,message):
    if not condition:raise ValueError(message)


def number(value,lower,upper):
    return not isinstance(value,bool) and isinstance(value,(int,float)) and math.isfinite(value) and lower<=value<=upper


def project_name(value):
    return re.sub(r'[-_.]+','-',str(value).lower())


def run_metadata(data,identifier,repository):
    """Bind artifacts to four successful jobs of the intended workflow.
    将附件绑定到指定工作流中全部成功的四个矩阵任务。
    """
    require(isinstance(identifier,int) and not isinstance(identifier,bool) and identifier>0,'Invalid workflow run ID')
    require(re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repository) is not None,'Invalid repository')
    require(data.get('id')==identifier and data.get('repository')==repository,'Workflow run/repository differs')
    require(data.get('path')=='.github/workflows/verify-test-registries.yml','Unexpected test-registry workflow')
    require(data.get('status')=='completed' and data.get('conclusion')=='success','Test-registry workflow did not succeed')
    jobs=data.get('jobs',[])
    expected={'install (%s, %s)'%(os,abi) for os in PLATFORMS for abi in ('3.10','3.11')}
    require(len(jobs)==4 and {j.get('name') for j in jobs}==expected,'Incomplete workflow job matrix')
    require(all(j.get('status')=='completed' and j.get('conclusion')=='success' for j in jobs),'A test-registry matrix job failed')


def download_evidence(stage,receipt,rows,kind,platform):
    wanted={Path(row['file']).name:(backend,row) for backend,row in rows.items()}
    items=receipt.get('downloaded_artifacts',[])
    require(len(items)==len(wanted) and {r.get('file') for r in items}==set(wanted),'Incomplete registry download evidence')
    folder=stage/'downloads'
    require(folder.is_dir() and {p.name for p in folder.iterdir()}==set(wanted),'Downloaded files differ from receipt matrix')
    for item in items:
        backend,row=wanted[item['file']];path=folder/item['file']
        require(path.is_file() and not path.is_symlink() and item.get('sha256')==row['sha256'] and sha(path)==row['sha256'],
                'Registry artifact SHA differs: '+item['file'])
        if kind=='conda':
            require(item.get('url')==expected_conda_url(row,platform),'Conda download is outside the exact test label')
            evidence=item.get('licenses',{})
            require(evidence.get('installed_tree_and_info_licenses_same_bytes') is True,'Missing conda license evidence')
        else:
            project=testpypi_files.PROJECTS[backend]
            listing=read(stage/(project+'.simple.json'))
            require(item==testpypi_files.listing_record(listing,project,row) and path.stat().st_size==row['bytes'],
                    'TestPyPI index, host, path or byte count differs')
    return {backend:folder/Path(row['file']).name for backend,row in rows.items()}


def installed_evidence(evidence,rows,payloads):
    require(set(evidence)==set(rows),'Installed backend matrix differs')
    for backend,row in rows.items():
        item=evidence[backend];native=item.get('native',{});payload,notices=payloads[backend]
        require(native.get('available') is True and native.get('sha256')==row['native_binary_sha256'] and native.get('version')=='0.1.0',
                'Installed native SHA/version evidence differs')
        require(item.get('installed_python_native_runtime_and_notices_verified') is True,'Missing installed-file verification')
        require(type(item.get('verified_files')) is int and item['verified_files']==len(payload),'Installed-file count differs')
        require(type(item.get('python_files')) is int and item['python_files']==sum(n.endswith('.py') for n in payload),'Python-file count differs')
        found=item.get('notice_files',[])
        require(len(found)==len(notices) and {r.get('path') for r in found}==set(notices),'Installed notice inventory differs')
        require(all(r.get('sha256')==hashlib.sha256(payload[r['path']]).hexdigest() for r in found),'Installed notice SHA differs')


def cpu_controls(stage,receipt,native_sha):
    controls=receipt.get('cpu_controls',[])
    require(len(controls)==2 and {r.get('ratio') for r in controls}=={1,2},'Missing ordinary/SGS CPU controls')
    for control in controls:
        ratio=control['ratio'];item=control.get('receipt',{});budget=item.get('budget',{})
        require(type(ratio) is int and item.get('ratio')==ratio and item.get('backend')=='cpu' and item.get('passed') is True,'CPU control failed')
        require(item.get('native',{}).get('sha256')==native_sha,'CPU control native SHA differs')
        require(number(item.get('depth_max_error_m'),0,1e-6),'CPU control depth threshold failed')
        require(budget.get('passed') is True and number(budget.get('relative_mass_residual'),0,1e-6),'CPU control mass threshold failed')
        require(number(budget.get('minimum_depth_m'),-1e-12,math.inf) and budget.get('time_s')==100 and budget.get('actual_sources',{}).get('clipping_m3')==0,
                'CPU control duration/positivity/clipping evidence failed')
        separate=stage/('ordinary' if ratio==1 else 'subgrid')/'smoke.json'
        require(separate.is_file() and read(separate)==item,'CPU control file differs from embedded receipt')


def conda_archives(paths,wheels,platform,abi):
    """Recheck downloaded archives against wheels without importing their solvers.
    不导入求解器，直接将下载的 conda 归档与 wheel 再次逐字节核对。
    """
    site='Lib/site-packages/' if platform=='windows-x86_64' else 'lib/python'+abi+'/site-packages/'
    for backend,path in paths.items():
        payload,notices=wheel_payload(wheels[backend],backend)
        with tarfile.open(path) as archive:
            files=[m.name for m in archive.getmembers() if m.isfile()]
            require(len(files)==len(set(files)),'Duplicate conda archive member')
            require({n for n in files if n.startswith('info/licenses/')}=={'info/licenses/'+n for n in notices},'Conda standard license inventory differs')
            for name,body in payload.items():
                member=archive.extractfile(site+name)
                require(member is not None and member.read()==body,'Conda archive Python/native/runtime bytes differ')
            for name in notices:
                require(archive.extractfile('info/licenses/'+name).read()==payload[name],'Conda archive notice bytes differ')


def dependency_evidence(receipt,rows,platform):
    records=receipt.get('dependency_records',[])
    require(isinstance(records,list) and bool(records),'Missing conda dependency records')
    names=[r.get('name') for r in records]
    require(all(isinstance(n,str) and n for n in names) and len(names)==len(set(names)) and 'python' in names,'Invalid dependency record inventory')
    for backend,row in rows.items():
        name='pypims-subgrid' if backend=='cpu' else 'pypims-subgrid-cuda12'
        matches=[r for r in records if r.get('name')==name]
        require(len(matches)==1 and matches[0].get('url')==expected_conda_url(row,platform),'Conda dependency source differs')
        require(matches[0].get('version')=='0.1.0' and matches[0].get('sha256') in (None,row['sha256']),'Conda dependency version/hash differs')
    if set(rows)=={'cpu'}:require('pypims-subgrid-cuda12' not in names,'CPU-only conda receipt contains the add-on')
    for field in ('actual_virtual_packages_without_overrides','effective_solver_virtual_packages'):
        value=receipt.get(field)
        require(isinstance(value,list) and bool(value) and all(isinstance(r,list) and len(r)==3 for r in value),'Missing real/effective virtual package evidence')
    overrides=receipt.get('ci_solver_virtual_overrides')
    require(isinstance(overrides,dict) and set(overrides)<={'CONDA_OVERRIDE_CUDA','CONDA_OVERRIDE_GLIBC'},'Unexpected virtual override evidence')


def source_evidence(folder, manifest, manifest_sha, pip_receipt):
    source=manifest['source_sdist']
    require(source['file']==testpypi_files.SDIST_NAME,'Unexpected source filename')
    path=folder/'acceptance.json'
    data=read(path)
    require(data.get('passed') is True and data.get('manifest_sha256')==manifest_sha
            and data.get('platform')=='linux-x86_64' and data.get('python')=='3.11'
            and data.get('mode')==data.get('route')=='sdist'
            and data.get('registry_index')==TEST_INDEX and data.get('scientific_dependency_index')==PYPI_INDEX,
            'Source registry receipt differs')
    require(all(data.get(k) is False for k in ('hardware_validation','gpu_execution_performed','complete_events_verified')),
            'Source receipt misstates hardware coverage')
    download_evidence(folder,data,{'cpu':source},'sdist','linux-x86_64')
    testpypi_files.pypi_dependency_report(read(folder/'source-dependencies.json'))
    require(data['scientific_requirements']==pip_receipt['scientific_requirements'], 'Source scientific requirements differ')
    report=read(folder/'source-install.json')
    items=report.get('install',[])
    require(report.get('version')=='1' and len(items)==1
            and project_name(items[0]['metadata']['name'])=='pypims-subgrid'
            and items[0]['metadata']['version']=='0.1.0','Source pip install report differs')
    origin=items[0]['download_info']
    location=urlsplit(origin['url'])
    require(origin==data['installed_from'] and origin['archive_info']['hashes']['sha256']==source['sha256']
            and location.scheme=='file' and not location.netloc and not location.query and not location.fragment
            and location.path.endswith('/sdist/downloads/'+source['file']), 'Source pip installation archive SHA or path differs')
    native=data['native']
    basename=data['native_copy']
    prefix=data['sys_prefix']
    require(prefix.startswith('/') and prefix!=pip_receipt['sys_prefix']
            and re.fullmatch(r'_flood_cpu(?:\.[A-Za-z0-9_-]+)*\.so',basename) is not None
            and native['path'].startswith(prefix+'/') and native['path'].endswith('/pypims/'+basename)
            and native.get('available') is True and native.get('cuda') is False and native.get('openmp') is True
            and native.get('version')=='0.1.0' and sha(folder/basename)==native.get('sha256'),
            'Source-built CPU native or fresh prefix differs')
    cpu_controls(folder,data,native['sha256'])
    return dict(file=folder.parent.name+'/sdist/acceptance.json',sha256=sha(path),stage='sdist',
                platform='linux-x86_64',python='3.11',downloaded_artifacts=data['downloaded_artifacts'])


def check(manifest_path,root,metadata_path,identifier,repository):
    manifest=read(manifest_path);expected_files=accepted_entries(manifest);manifest_sha=sha(manifest_path)
    root=Path(root).resolve();require(root.is_dir(),'Missing downloaded registry artifacts')
    require(not any(p.is_symlink() for p in root.rglob('*')),'Linked registry artifact content is forbidden')
    metadata=read(metadata_path);run_metadata(metadata,identifier,repository)
    artifacts={'test-registry-%s-py%s'%(os,abi):(platform,abi) for os,platform in PLATFORMS.items() for abi in ('3.10','3.11')}
    require({p.name for p in root.iterdir()}==set(artifacts),'Missing or extra registry workflow artifacts')
    expected_receipts={name+'/'+stage+'/acceptance.json' for name in artifacts for stage in ('pip','conda-cpu','conda-paired')}
    source_directory='test-registry-ubuntu-22.04-py3.11'
    expected_receipts.add(source_directory+'/sdist/acceptance.json')
    actual_receipts={p.relative_to(root).as_posix() for p in root.rglob('acceptance.json')}
    require(actual_receipts==expected_receipts,'Require exactly thirteen registry receipts')
    results=[]
    for name,(platform,abi) in artifacts.items():
        directory=root/name
        selected=lambda kind:{r['backend']:r for r in manifest['artifacts'] if r['platform']==platform and r['python']==abi and r['format']==kind}
        wheel_rows=selected('wheel');conda_rows=selected('conda');wheels=None;payloads=None
        for stage in ('pip','conda-cpu','conda-paired'):
            folder=directory/stage;receipt_path=folder/'acceptance.json';receipt=read(receipt_path)
            require(receipt.get('passed') is True and receipt.get('manifest_sha256')==manifest_sha,'Failed receipt or accepted-manifest SHA differs')
            require(receipt.get('platform')==platform and receipt.get('python')==abi,'Receipt platform/ABI differs')
            require(all(receipt.get(k) is False for k in ('hardware_validation','gpu_execution_performed','complete_events_verified')),'Registry receipt misstates hardware/full-event scope')
            if stage=='pip':
                require(receipt.get('mode')=='pip' and receipt.get('route')=='pip' and receipt.get('registry_index')==TEST_INDEX and receipt.get('scientific_dependency_index')==PYPI_INDEX,'Unexpected pip registry evidence')
                wheels=download_evidence(folder,receipt,wheel_rows,'wheel',platform)
                payloads={b:wheel_payload(p,b) for b,p in wheels.items()}
                installed_evidence(receipt.get('cpu_only',{}),{'cpu':wheel_rows['cpu']},payloads)
                installed_evidence(receipt.get('paired',{}),wheel_rows,payloads)
                require(bool(receipt.get('scientific_requirements')) and bool(receipt.get('dependency_distributions')),'Missing pip dependency evidence')
                for report in ('scientific-install-report.json','cpu-install-report.json','cuda-install-report.json'):
                    value=read(folder/report)
                    require(value.get('version')=='1' and isinstance(value.get('install'),list) and bool(value['install']),'Missing pip install report')
                    if report=='scientific-install-report.json':
                        testpypi_files.pypi_dependency_report(value)
                    else:
                        backend='cpu' if report=='cpu-install-report.json' else 'cuda12'
                        expected_name='pypims-subgrid' if backend=='cpu' else 'pypims-subgrid-cuda12'
                        matches=[r for r in value['install'] if project_name(r.get('metadata',{}).get('name'))==expected_name]
                        require(len(matches)==1 and matches[0]['metadata'].get('version')=='0.1.0','Pip install report project differs')
                        require(matches[0].get('download_info',{}).get('archive_info',{}).get('hashes',{}).get('sha256')==wheel_rows[backend]['sha256'],
                                'Pip install report archive SHA differs')
            else:
                cpu=stage=='conda-cpu';rows={'cpu':conda_rows['cpu']} if cpu else conda_rows
                require(receipt.get('mode')=='conda' and receipt.get('route')=='conda' and receipt.get('component')==('cpu' if cpu else 'both') and receipt.get('channel')==TEST_CHANNEL,'Unexpected conda registry evidence')
                require(receipt.get('solver_install_from_test_channel') is True,'Missing actual test-channel solve evidence')
                paths=download_evidence(folder,receipt,rows,'conda',platform)
                conda_archives(paths,wheels,platform,abi)
                installed_evidence(receipt.get('installed',{}),{'cpu':wheel_rows['cpu']} if cpu else wheel_rows,payloads)
                dependency_evidence(receipt,rows,platform)
                solver=read(directory/('conda-cpu-solve.json' if cpu else 'conda-addon-solve.json'))
                require(solver.get('success') is True,'Conda registry solver did not succeed')
                if not cpu:require(receipt.get('cpu_controls')==[],'Paired conda receipt has unexpected controls')
            if stage!='conda-paired':cpu_controls(folder,receipt,wheel_rows['cpu']['native_binary_sha256'])
            results.append(dict(file=receipt_path.relative_to(root).as_posix(),sha256=sha(receipt_path),
                platform=platform,python=abi,stage=stage,downloaded_artifacts=receipt['downloaded_artifacts']))
    directory=root/source_directory
    results.append(source_evidence(directory/'sdist',manifest,manifest_sha,read(directory/'pip/acceptance.json')))
    covered={}
    for result in results:
        for item in result['downloaded_artifacts']:
            name=item['file']
            if result['stage'].startswith('conda-'):
                name=result['platform']+'/'+name
            covered[name]=item['sha256']
    require(covered==expected_files,'Registry downloads must cover every accepted file with its exact SHA')
    return dict(passed=True,version='0.1.0',scope='Production registry prerequisite only; independent hardware/numerical acceptance remains required',
        repository=repository,test_registry_run_id=identifier,workflow_metadata_sha256=sha(metadata_path),
        accepted_manifest_sha256=manifest_sha,receipt_count=len(results),matrix_jobs=4,cpu_controls=18,
        unique_release_files=len(covered),
        receipts=results,hardware_acceptance_inferred=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('manifest','receipts','run-metadata','output'):p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--workflow-run-id',type=int,required=True)
    p.add_argument('--repository',required=True)
    a=p.parse_args()
    require(not a.output.exists() and not a.output.is_symlink(),'Use a new evidence output file')
    require(a.receipts.resolve() not in a.output.resolve().parents,'Keep evidence outside downloaded artifacts')
    result=check(a.manifest,a.receipts,a.run_metadata,a.workflow_run_id,a.repository)
    with a.output.open('x',encoding='utf-8') as stream:stream.write(json.dumps(result,indent=2)+'\n')
    print('PASS: 17 distributions covered by 13 exact test-registry receipts / 13 份收据已覆盖全部 17 件发行包')


if __name__=='__main__':main()
