"""Production receipt checks use fake archive metadata only, with no network/solver.
正式发布收据检查只使用模拟归档元数据，不调用网络或求解器。
"""
import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest import mock
import zipfile


ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('check_test_registry_receipts',ROOT/'scripts/check_test_registry_receipts.py')
module=importlib.util.module_from_spec(spec)
with mock.patch.object(sys,'path',[str(ROOT/'scripts')]+sys.path):spec.loader.exec_module(module)


def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value)+'\n',encoding='utf-8')


def index_file(folder,path,project):
    digest=module.sha(path)
    url='https://test-files.pythonhosted.org/packages/aa/bb/'+'c'*60+'/'+path.name
    row=dict(filename=path.name,url=url,size=path.stat().st_size,hashes=dict(sha256=digest))
    save(folder/(project+'.simple.json'),dict(name=project,files=[row]))
    return dict(file=path.name,url=url,index_url=module.TEST_INDEX+project+'/',project=project,
                bytes=path.stat().st_size,sha256=digest)


def pypi_report(name='numpy'):
    url='https://files.pythonhosted.org/packages/aa/bb/'+'c'*60+'/'+name+'.whl'
    return dict(version='1',install=[dict(metadata=dict(name=name),download_info=dict(url=url,archive_info=dict(hashes=dict(sha256='a'*64))))])


class RegistryReceiptGate(unittest.TestCase):
    def fixture(self,root):
        artifacts=root/'receipts';artifacts.mkdir();entries=[];matrices=[]
        for os,platform in module.PLATFORMS.items():
            for abi in ('3.10','3.11'):
                directory=artifacts/('test-registry-%s-py%s'%(os,abi));wheels={};packages={};rows={};installed={}
                for backend in ('cpu','cuda12'):
                    distribution='pypims_subgrid' if backend=='cpu' else 'pypims_subgrid_cuda12'
                    owner=distribution+'-0.1.0.dist-info/'
                    name=distribution+'-0.1.0-cp'+abi.replace('.','')+'-'+('win_amd64' if platform=='windows-x86_64' else 'manylinux2014_x86_64')+'.whl'
                    native_body=(backend+platform+abi).encode();native_sha=hashlib.sha256(native_body).hexdigest()
                    data=io.BytesIO()
                    with zipfile.ZipFile(data,'w') as z:
                        for n in ('METADATA','WHEEL','RECORD'):z.writestr(owner+n,b'metadata')
                        notices={'LICENSE.txt','authors.md','THIRD_PARTY.md'}|{p.name for p in (ROOT/'licenses').iterdir() if p.is_file()}
                        for n in sorted(notices):z.writestr(owner+'licenses/'+n,('notice '+n).encode())
                        z.writestr(('pypims' if backend=='cpu' else 'pypims_subgrid_cuda')+'/sample.py',b'# fixture')
                        z.writestr(('pypims' if backend=='cpu' else 'pypims_subgrid_cuda')+'/native.test',native_body)
                    body=data.getvalue();path=directory/'pip/downloads'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(body)
                    wheel_row=dict(file=name,sha256=module.sha(path),backend=backend,platform=platform,python=abi,format='wheel',native_binary_sha256=native_sha,
                        clean_install_passed=True,complete_events_passed=True,sources_unchanged=True,exact_station_times=True,
                        depth_eta_max_m=0.,depth_rmse_m=0.,momentum_tolerance_ratio=0.,actual_source_relative_difference=0.,mass_relative_residual=0.,duration_s=245700,resolutions_m=[25,50,100,200])
                    wheel_row['bytes']=len(body);entries.append(wheel_row);wheels[backend]=path
                    payload,notice_paths=module.wheel_payload(path,backend)
                    native=dict(available=True,sha256=native_sha,version='0.1.0')
                    installed[backend]=dict(native=native,installed_python_native_runtime_and_notices_verified=True,verified_files=len(payload),python_files=1,
                        notice_files=[dict(path=n,sha256=hashlib.sha256(payload[n]).hexdigest()) for n in notice_paths])
                    package_name=distribution.replace('_','-')+'-0.1.0-py'+abi.replace('.','')+'_'+backend+'_0.tar.bz2'
                    data=io.BytesIO();site='Lib/site-packages/' if platform=='windows-x86_64' else 'lib/python'+abi+'/site-packages/'
                    with tarfile.open(fileobj=data,mode='w:bz2') as t:
                        for n,b in list((site+n,b) for n,b in payload.items())+list(('info/licenses/'+n,payload[n]) for n in notice_paths):
                            member=tarfile.TarInfo(n);member.size=len(b);t.addfile(member,io.BytesIO(b))
                    package_bytes=data.getvalue();packages[backend]=(package_name,package_bytes)
                    row=copy.deepcopy(wheel_row);row.update(file=platform+'/'+package_name,sha256=hashlib.sha256(package_bytes).hexdigest(),format='conda')
                    rows[backend]=row;entries.append(row)
                matrices.append((directory,platform,abi,wheels,packages,rows,installed))
        source_bytes=b'fixture source'
        src=dict(file=module.testpypi_files.SDIST_NAME,bytes=len(source_bytes),sha256=hashlib.sha256(source_bytes).hexdigest(),
                 build_verified=True,numeric_sources_verified=True)
        manifest=root/'accepted.json';save(manifest,dict(version='0.1.0',passed=True,artifacts=entries,source_sdist=src))
        digest=module.sha(manifest)
        for directory,platform,abi,wheels,packages,rows,installed in matrices:
            def controls(folder,native=None):
                result=[]
                for ratio in (1,2):
                    value=dict(passed=True,ratio=ratio,backend='cpu',depth_max_error_m=0.,native=native or installed['cpu']['native'],
                        budget=dict(passed=True,time_s=100,relative_mass_residual=0.,minimum_depth_m=0.,actual_sources=dict(clipping_m3=0)))
                    save(folder/('ordinary' if ratio==1 else 'subgrid')/'smoke.json',value);result.append(dict(ratio=ratio,receipt=value))
                return result
            base=dict(passed=True,manifest_sha256=digest,platform=platform,python=abi,hardware_validation=False,gpu_execution_performed=False,complete_events_verified=False)
            folder=directory/'pip';value=dict(base,mode='pip',route='pip',registry_index=module.TEST_INDEX,scientific_dependency_index=module.PYPI_INDEX,
                downloaded_artifacts=[index_file(folder,p,module.testpypi_files.PROJECTS[b]) for b,p in wheels.items()],
                sys_prefix='/envs/registry-pip',cpu_only={'cpu':installed['cpu']},paired=installed,
                cpu_controls=controls(folder),scientific_requirements=['numpy<2'],dependency_distributions=[dict(name='numpy',version='1.26')])
            save(folder/'acceptance.json',value)
            for name,backend in [('cpu-install-report.json','cpu'),('cuda-install-report.json','cuda12')]:
                item=dict(metadata=dict(name='pypims-subgrid' if backend=='cpu' else 'pypims-subgrid-cuda12',version='0.1.0'),
                    download_info=dict(archive_info=dict(hashes=dict(sha256=module.sha(wheels[backend])))))
                save(folder/name,dict(version='1',install=[item]))
            save(folder/'scientific-install-report.json',pypi_report())
            if platform=='linux-x86_64' and abi=='3.11':
                source_dir=directory/'sdist'
                archive=source_dir/'downloads'/src['file'];archive.parent.mkdir(parents=True);archive.write_bytes(source_bytes)
                item=index_file(source_dir,archive,'pypims-subgrid')
                origin=dict(url='file:///tmp/sdist/downloads/'+archive.name,archive_info=dict(hashes=dict(sha256=src['sha256'])))
                native_file=source_dir/'_flood_cpu.cpython-311-x86_64-linux-gnu.so';native_file.write_bytes(b'build fixture')
                prefix='/envs/registry-sdist'
                native=dict(available=True,cuda=False,openmp=True,version='0.1.0',sha256=module.sha(native_file),
                            path=prefix+'/lib/python3.11/site-packages/pypims/'+native_file.name)
                save(source_dir/'acceptance.json',dict(base,route='sdist',mode='sdist',registry_index=module.TEST_INDEX,
                    scientific_dependency_index=module.PYPI_INDEX,sys_prefix=prefix,native_copy=native_file.name,
                    downloaded_artifacts=[item],installed_from=origin,native=native,cpu_controls=controls(source_dir,native),
                    scientific_requirements=['numpy<2']))
                save(source_dir/'source-dependencies.json',pypi_report())
                save(source_dir/'source-install.json',dict(version='1',install=[dict(download_info=origin,
                    metadata=dict(name='pypims-subgrid',version='0.1.0'))]))
            for stage in ('conda-cpu','conda-paired'):
                selected=['cpu'] if stage=='conda-cpu' else ['cpu','cuda12'];folder=directory/stage;downloaded=[];records=[dict(name='python',version=abi)]
                for backend in selected:
                    name,body=packages[backend];path=folder/'downloads'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(body)
                    url=module.expected_conda_url(rows[backend],platform)
                    downloaded.append(dict(file=name,sha256=module.sha(path),url=url,licenses=dict(notices=len(installed[backend]['notice_files']),installed_tree_and_info_licenses_same_bytes=True)))
                    records.append(dict(name='pypims-subgrid' if backend=='cpu' else 'pypims-subgrid-cuda12',version='0.1.0',url=url,sha256=module.sha(path)))
                value=dict(base,mode='conda',route='conda',component='cpu' if stage=='conda-cpu' else 'both',channel=module.TEST_CHANNEL,
                    solver_install_from_test_channel=True,downloaded_artifacts=downloaded,installed={b:installed[b] for b in selected},dependency_records=records,
                    cpu_controls=controls(folder) if stage=='conda-cpu' else [],ci_solver_virtual_overrides={},
                    actual_virtual_packages_without_overrides=[['__win','0','0']],effective_solver_virtual_packages=[['__win','0','0']])
                save(folder/'acceptance.json',value)
            save(directory/'conda-cpu-solve.json',dict(success=True));save(directory/'conda-addon-solve.json',dict(success=True))
        metadata=root/'run.json';save(metadata,dict(id=1234,repository='owner/repo',path='.github/workflows/verify-test-registries.yml',status='completed',conclusion='success',
            jobs=[dict(name='install (%s, %s)'%(os,abi),status='completed',conclusion='success') for os in module.PLATFORMS for abi in ('3.10','3.11')]))
        return manifest,artifacts,metadata

    def check(self,paths):return module.check(*paths,1234,'owner/repo')

    def test_complete_exact_thirteen_receipts_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths=self.fixture(Path(tmp));result=self.check(paths)
            self.assertTrue(result['passed']);self.assertEqual(result['receipt_count'],13);self.assertEqual(result['cpu_controls'],18)
            self.assertEqual(result['unique_release_files'],17)
            self.assertFalse(result['hardware_acceptance_inferred'])

    def test_missing_receipt_or_extra_artifact_fails(self):
        for extra in (False,True):
            with self.subTest(extra=extra),tempfile.TemporaryDirectory() as tmp:
                paths=self.fixture(Path(tmp));root=paths[1]
                if extra:(root/'unexpected').mkdir()
                else:next(root.rglob('acceptance.json')).unlink()
                with self.assertRaisesRegex(ValueError,'artifacts|thirteen'):self.check(paths)

    def test_source_must_be_from_testpypi_and_built_in_its_own_prefix(self):
        for failure in ('missing','project','url','wheel','prefix','native','dependency'):
            with self.subTest(failure=failure),tempfile.TemporaryDirectory() as tmp:
                paths=self.fixture(Path(tmp));folder=paths[1]/'test-registry-ubuntu-22.04-py3.11/sdist'
                file=folder/'acceptance.json';data=module.read(file)
                if failure=='missing':file.unlink()
                elif failure=='native':(folder/data['native_copy']).write_bytes(b'other')
                elif failure in ('project','url'):
                    listing=folder/'pypims-subgrid.simple.json';obj=module.read(listing)
                    if failure=='project':obj['name']='pypims-subgrid-cuda12'
                    else:obj['files'][0]['url']=obj['files'][0]['url'].replace('test-files.','files.')
                    save(listing,obj)
                elif failure=='wheel':
                    file=folder/'source-install.json';obj=module.read(file)
                    obj['install'][0]['download_info']['url']='file:///tmp/base.whl';save(file,obj)
                elif failure=='prefix':data['sys_prefix']='/envs/registry-pip';save(file,data)
                else:
                    file=folder/'source-dependencies.json';obj=module.read(file)
                    obj['install'][0]['download_info']['url']='https://example.org/numpy.whl';save(file,obj)
                with self.assertRaises(ValueError):self.check(paths)

    def test_wrong_manifest_or_artifact_sha_fails(self):
        for field in ('manifest','receipt-sha','file-bytes','install-report'):
            with self.subTest(field=field),tempfile.TemporaryDirectory() as tmp:
                paths=self.fixture(Path(tmp));folder=paths[1]/'test-registry-ubuntu-22.04-py3.10/pip';path=folder/'acceptance.json';data=module.read(path)
                if field=='manifest':data['manifest_sha256']='0'*64;save(path,data)
                elif field=='receipt-sha':data['downloaded_artifacts'][0]['sha256']='0'*64;save(path,data)
                elif field=='file-bytes':next((folder/'downloads').iterdir()).write_bytes(b'wrong')
                else:
                    path=folder/'cpu-install-report.json';data=module.read(path);data['install'][0]['download_info']['archive_info']['hashes']['sha256']='0'*64;save(path,data)
                with self.assertRaisesRegex(ValueError,'SHA'):self.check(paths)

    def test_failed_receipt_and_failed_or_nan_cpu_control_fail(self):
        for failure in ('failed','depth','nan','mass','control-file'):
            with self.subTest(failure=failure),tempfile.TemporaryDirectory() as tmp:
                paths=self.fixture(Path(tmp));folder=paths[1]/'test-registry-ubuntu-22.04-py3.10/pip';path=folder/'acceptance.json';data=module.read(path)
                if failure=='failed':data['passed']=False
                elif failure=='depth':data['cpu_controls'][0]['receipt']['depth_max_error_m']=2e-6
                elif failure=='nan':data['cpu_controls'][0]['receipt']['depth_max_error_m']=float('nan')
                elif failure=='mass':data['cpu_controls'][0]['receipt']['budget']['relative_mass_residual']=2e-6
                else:save(folder/'ordinary/smoke.json',dict(passed=False))
                save(path,data)
                with self.assertRaises(ValueError):self.check(paths)

    def test_failed_workflow_matrix_and_wrong_repository_fail(self):
        for failure in ('run','job','repository','workflow'):
            with self.subTest(failure=failure),tempfile.TemporaryDirectory() as tmp:
                paths=self.fixture(Path(tmp));data=module.read(paths[2])
                if failure=='run':data['conclusion']='failure'
                elif failure=='job':data['jobs'][0]['conclusion']='failure'
                elif failure=='repository':data['repository']='wrong/repo'
                else:data['path']='.github/workflows/other.yml'
                save(paths[2],data)
                with self.assertRaises(ValueError):self.check(paths)

    def test_legacy_or_pending_manifest_stops_before_receipt_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);manifest=root/'pending.json';save(manifest,dict(passed=False))
            with self.assertRaisesRegex(ValueError,'pending'):
                module.check(manifest,root/'missing',root/'missing-run.json',1234,'owner/repo')


if __name__=='__main__':unittest.main()
