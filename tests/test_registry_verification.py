"""Test registry metadata gates locally, without a solver, installer or network.
本地测试注册表元数据关卡，不运行求解器、安装器或网络。
"""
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
spec=importlib.util.spec_from_file_location('verify_registry_artifacts',ROOT/'scripts/verify_registry_artifacts.py')
module=importlib.util.module_from_spec(spec)
with mock.patch.object(sys,'path',[str(ROOT/'scripts')]+sys.path):spec.loader.exec_module(module)


def manifest():
    rows=[]
    for backend in ('cpu','cuda12'):
        for platform in ('windows-x86_64','linux-x86_64'):
            for abi in ('3.10','3.11'):
                for kind in ('wheel','conda'):
                    rows.append(dict(backend=backend,platform=platform,python=abi,format=kind,
                        file=backend+'-'+platform+'-'+abi+('.whl' if kind=='wheel' else '.tar.bz2'),sha256='a'*64,
                        native_binary_sha256='b'*64,clean_install_passed=True,complete_events_passed=True,
                        sources_unchanged=True,exact_station_times=True,depth_eta_max_m=0.,depth_rmse_m=0.,
                        momentum_tolerance_ratio=0.,actual_source_relative_difference=0.,mass_relative_residual=0.,
                        resolutions_m=[25,50,100,200],duration_s=245700))
    return dict(passed=True,version='0.1.0',artifacts=rows,source_sdist=dict(file='source.tar.gz',sha256='c'*64,
                build_verified=True,numeric_sources_verified=True))


class RegistryMetadata(unittest.TestCase):
    def test_testpypi_simple_download_binds_normalized_project_url_and_bytes(self):
        api=module.testpypi_files
        class Response(io.BytesIO):
            def __init__(self,data,url):super().__init__(data);self.url=url
            def geturl(self):return self.url
        project='pypims-subgrid-cuda12';body=b'actual fixture bytes'
        row=dict(file='pypims_subgrid_cuda12-0.1.0-cp311-cp311-win_amd64.whl',bytes=len(body),
                 sha256=hashlib.sha256(body).hexdigest())
        base=api.TEST_INDEX+project+'/'
        storage='https://test-files.pythonhosted.org/packages/aa/bb/'+'c'*60+'/'+row['file']
        for failure in (None,'project','wrong-file','host','redirect','body','yanked'):
            with self.subTest(failure=failure),tempfile.TemporaryDirectory() as tmp:
                folder=Path(tmp);(folder/'downloads').mkdir()
                item=dict(filename=row['file'],size=len(body),hashes={'sha256':row['sha256']},url=storage)
                listing=dict(name='PyPIMS_Subgrid_CUDA12',files=[item])
                if failure=='project':listing['name']='pypims-subgrid'
                if failure=='wrong-file':item['url']=storage.replace(row['file'],'other.whl')
                if failure=='host':item['url']=storage.replace('test-files.','files.')
                if failure=='yanked':item['yanked']='withdrawn'
                responses=[Response(json.dumps(listing).encode(),base),
                           Response(b'changed' if failure=='body' else body,'https://other/' if failure=='redirect' else storage)]
                with mock.patch.object(api,'urlopen',side_effect=responses):
                    if failure:
                        with self.assertRaises(ValueError):api.download(folder,project,row)
                    else:
                        result=api.download(folder,project,row)
                        self.assertEqual(result['index_url'],base)
                        self.assertEqual(result['url'],storage)
                        self.assertEqual((folder/'downloads'/row['file']).read_bytes(),body)

    def test_pending_and_incomplete_acceptance_cannot_select_downloads(self):
        for change in (lambda m:m.update(passed=False),lambda m:m['artifacts'].pop(),
                       lambda m:m['artifacts'][0].update(depth_rmse_m=float('nan'))):
            data=manifest();change(data)
            with mock.patch.object(module.urllib.request,'urlopen',side_effect=AssertionError('No network')) as network:
                with self.assertRaises(ValueError):module.selected_rows(data,'linux-x86_64','3.11','wheel')
                network.assert_not_called()

    def test_selects_only_exact_platform_abi_route_pair(self):
        rows=module.selected_rows(manifest(),'windows-x86_64','3.10','conda')
        self.assertEqual(set(rows),{'cpu','cuda12'})
        self.assertTrue(all(r['platform']=='windows-x86_64' and r['python']=='3.10' and r['format']=='conda' for r in rows.values()))

    def test_download_set_must_match_both_names_and_full_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);rows={}
            for backend in ('cpu','cuda12'):
                file=root/(backend+'.whl');file.write_bytes(backend.encode())
                rows[backend]=dict(file=file.name,sha256=module.sha(file))
            self.assertEqual(set(module.verified_wheels(root,rows)),{'cpu','cuda12'})
            (root/'extra.whl').write_bytes(b'extra')
            with self.assertRaisesRegex(ValueError,'set differs'):module.verified_wheels(root,rows)
            (root/'extra.whl').unlink();(root/'cpu.whl').write_bytes(b'tampered')
            with self.assertRaisesRegex(ValueError,'checksum'):module.verified_wheels(root,rows)

    def test_scientific_dependencies_use_active_metadata_without_cuda_extra(self):
        with tempfile.TemporaryDirectory() as tmp:
            wheel=Path(tmp)/'cpu.whl'
            with zipfile.ZipFile(wheel,'w') as z:
                z.writestr('pypims_subgrid-0.1.0.dist-info/METADATA',
                    'Name: pypims-subgrid\nVersion: 0.1.0\nRequires-Dist: numpy>=1.18,<2\n'
                    'Requires-Dist: pandas<2; python_version >= "3.7"\n'
                    'Requires-Dist: pypims-subgrid-cuda12==0.1.0; extra == "cuda12"\n')
            got=module.scientific_requirements(wheel)
            self.assertEqual(len(got),2);self.assertTrue(any(s.startswith('numpy') for s in got))
            self.assertFalse(any('cuda' in s for s in got))

    def test_base_metadata_rejects_url_or_active_backend_dependency(self):
        for dependency in ('evil @ https://example.com/code.whl','pypims-subgrid-cuda12==0.1.0'):
            with self.subTest(dependency=dependency),tempfile.TemporaryDirectory() as tmp:
                wheel=Path(tmp)/'cpu.whl'
                with zipfile.ZipFile(wheel,'w') as z:
                    z.writestr('pypims_subgrid-0.1.0.dist-info/METADATA',
                        'Name: pypims-subgrid\nVersion: 0.1.0\nRequires-Dist: '+dependency+'\n')
                with self.assertRaisesRegex(ValueError,'Unexpected direct or backend'):module.scientific_requirements(wheel)

    def test_conda_record_requires_exact_public_test_label_and_sha(self):
        row=dict(file='linux-x86_64/pypims-subgrid-0.1.0-py310_cpu_0.tar.bz2',sha256='a'*64)
        url=module.expected_conda_url(row,'linux-x86_64')
        self.assertEqual(module.validate_conda_record(dict(url=url,sha256='a'*64),row,'linux-x86_64'),url)
        for bad in (url.replace('/label/test',''),url.replace('/lujiabo98/','/other/'),url+'?token=unexpected'):
            with self.subTest(url=bad),self.assertRaisesRegex(ValueError,'exact test label'):
                module.validate_conda_record(dict(url=bad),row,'linux-x86_64')
        with self.assertRaisesRegex(ValueError,'different archive checksum'):
            module.validate_conda_record(dict(url=url,sha256='b'*64),row,'linux-x86_64')

    def test_actual_registry_download_hash_and_size_are_checked_without_network(self):
        for body,expected,error in [(b'good',hashlib.sha256(b'good').hexdigest(),None),
                                     (b'bad','a'*64,'checksum differs'),(b'oversize','a'*64,'accepted size')]:
            with self.subTest(body=body),tempfile.TemporaryDirectory() as tmp:
                row=dict(sha256=expected,bytes=4);path=Path(tmp)/'package.tar.bz2'
                with mock.patch.object(module.urllib.request,'urlopen',return_value=io.BytesIO(body)):
                    if error:
                        with self.assertRaisesRegex(ValueError,error):module.download_conda('https://example.com',path,row)
                    else:
                        module.download_conda('https://example.com',path,row);self.assertEqual(path.read_bytes(),body)

    def test_conda_licenses_check_both_installed_and_standard_inventories(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);wheel=root/'cpu.whl';owner='pypims_subgrid-0.1.0.dist-info/'
            with zipfile.ZipFile(wheel,'w') as z:
                for n in ('METADATA','WHEEL','RECORD'):z.writestr(owner+n,b'metadata')
                for path in [ROOT/'LICENSE.txt',ROOT/'authors.md',ROOT/'THIRD_PARTY.md',*sorted((ROOT/'licenses').iterdir())]:
                    if path.is_file():z.writestr(owner+'licenses/'+path.name,path.read_bytes())
            payload,notices=module.wheel_payload(wheel,'cpu')
            for bad in (False,True):
                package=root/('bad.tar.bz2' if bad else 'good.tar.bz2')
                with tarfile.open(package,'w:bz2') as t:
                    for name in notices:
                        for prefix in ('Lib/site-packages/','info/licenses/'):
                            body=b'wrong' if bad and prefix.startswith('info/') and name==notices[0] else payload[name]
                            info=tarfile.TarInfo(prefix+name);info.size=len(body);t.addfile(info,io.BytesIO(body))
                if bad:
                    with self.assertRaisesRegex(ValueError,'license bytes differ'):
                        module.conda_license_inventory(package,wheel,'cpu','windows-x86_64')
                else:self.assertEqual(module.conda_license_inventory(package,wheel,'cpu','windows-x86_64')['notices'],len(notices))

    def test_pip_env_discards_ambient_registry_configuration(self):
        with mock.patch.dict(module.os.environ,{'PIP_INDEX_URL':'https://wrong','PIP_EXTRA_INDEX_URL':'https://extra'},clear=True):
            env=module.clean_pip_env()
        self.assertNotIn('PIP_INDEX_URL',env);self.assertNotIn('PIP_EXTRA_INDEX_URL',env)
        self.assertEqual(env['PIP_CONFIG_FILE'],module.os.devnull)


    def test_console_resolves_exact_prefix_paths_without_path_fallback(self):
        for platform,relative in [('win32','Scripts/pypims-subgrid.exe'),('linux','bin/pypims-subgrid')]:
            with self.subTest(platform=platform),tempfile.TemporaryDirectory() as tmp:
                prefix=Path(tmp);path=prefix/relative
                with mock.patch.object(module.shutil,'which',side_effect=AssertionError('No PATH fallback')):
                    with self.assertRaisesRegex(RuntimeError,'Missing or external'):module.console_command(prefix,platform)
                    path.parent.mkdir();path.write_bytes(b'fixture wrapper');path.chmod(0o755)
                    self.assertEqual(module.console_command(prefix,platform),path.resolve())
        with self.assertRaisesRegex(RuntimeError,'Unsupported'):module.console_command(Path('.'),'darwin')

    def test_linux_console_requires_executable_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix=Path(tmp);path=prefix/'bin/pypims-subgrid';path.parent.mkdir();path.write_bytes(b'fixture')
            with mock.patch.object(module.os,'access',return_value=False):
                with self.assertRaisesRegex(RuntimeError,'not executable'):module.console_command(prefix,'linux')

    def test_smoke_uses_wrapper_with_unchanged_controls_and_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp);console=output/'prefix/Scripts/pypims-subgrid.exe';commands=[]
            def run(command,directory,name,env=None):
                commands.append((command,directory,name))
                case=Path(command[-1]);case.mkdir()
                (case/'smoke.json').write_text(json.dumps(dict(passed=True,ratio=int(command[-3]))),encoding='utf-8')
            with mock.patch.object(module,'console_command',return_value=console):
                with mock.patch.object(module,'run',side_effect=run):controls=module.smoke(output)
            self.assertEqual(controls,[dict(ratio=r,receipt=dict(passed=True,ratio=r)) for r in (1,2)])
            self.assertEqual(commands,[(
                [console,'smoke','--backend','cpu','--threads','2','--ratio',str(r),'--case',output/('ordinary' if r==1 else 'subgrid')],
                output,'cpu-smoke-'+str(r)) for r in (1,2)])


if __name__=='__main__':unittest.main()
