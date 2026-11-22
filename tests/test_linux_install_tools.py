"""Offline metadata/negative controls for real-node Linux installation tooling.
Linux 实机安装工具的离线元数据与失败路径控制；不运行任何洪水模型。
"""
import copy
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import struct
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import zipfile


ROOT=Path(__file__).resolve().parents[1]


def module(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'scripts'/(name+'.py'))
    result=importlib.util.module_from_spec(spec);spec.loader.exec_module(result)
    return result


install=module('linux_install_acceptance')
requirements=module('check_conda_prefix_requirements')
prepare=module('prepare_linux_install_bundle')
HAS_CONDA=importlib.util.find_spec('conda') is not None


def tar(path,files):
    with tarfile.open(path,'w:bz2') as archive:
        for name,data in files.items():
            info=tarfile.TarInfo(name);info.size=len(data);archive.addfile(info,io.BytesIO(data))


def state_fixture(root):
    out=root/'output';out.mkdir(parents=True)
    lines=['index,time_s,cells,components,file']
    for i,t in enumerate(range(0,101,10)):
        name='state_%d.bin'%i;lines.append('%d,%d,2,4,%s'%(i,t,name))
        (out/name).write_bytes(struct.pack('<8d',t*1e-4,t*1e-4,0.,0.,t*1e-4,t*1e-4,0.,0.))
    (out/'state_index.csv').write_text('\n'.join(lines)+'\n')
    (out/'timestep_log.txt').write_text('0 0 0.1\n1 0.1 0.1\n')
    for field in ('h','eta','hU'):(out/(field+'_gauges.dat')).write_text('0 0\n100 .01\n')
    (out/'maximum_depth.bin').write_bytes(struct.pack('<2d',.01,.01))


class LinuxInstallMetadata(unittest.TestCase):
    def test_gpu_thread_budget_is_independent_of_cpu_twelve_thread_test(self):
        plan=dict(threads=12,gpu_threads=2)
        self.assertEqual(install.resource_threads(plan,'cpu',12,12),12)
        self.assertEqual(install.resource_threads(plan,'gpu',2,2,2),2)
        for mode,affinity,allocated,workers in [('cpu',2,2,0),('gpu',1,2,2),('gpu',2,2,3)]:
            with self.subTest(mode=mode,workers=workers),self.assertRaises(RuntimeError):
                install.resource_threads(plan,mode,affinity,allocated,workers)

    def test_physical_gpu_check_does_not_rely_on_visibility_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);device=root/'pci-device-0';device.mkdir()
            (device/'vendor').write_text('0x10de\n');(device/'class').write_text('0x040300\n')
            self.assertEqual(install.no_gpu_node(root)['physical_nvidia_display_devices'],[])
            (device/'class').write_text('0x030200\n')
            with mock.patch.dict(os.environ,{'CUDA_VISIBLE_DEVICES':''}):
                with self.assertRaisesRegex(RuntimeError,'real no-GPU node'):install.no_gpu_node(root)

    def test_external_environment_pack_links_are_rejected_before_prefix_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pack=root/'dependencies.tar.gz'
            with tarfile.open(pack,'w:gz') as archive:
                item=tarfile.TarInfo('bad');item.type=tarfile.SYMTYPE;item.linkname='../outside';archive.addfile(item)
            with self.assertRaisesRegex(ValueError,'External environment'):install.extract_dependencies(pack,root/'prefix')
            self.assertFalse((root/'prefix').exists())

    def test_dependency_prefix_rejects_conda_and_pip_cuda_records(self):
        for route in ('conda','pip'):
            with self.subTest(route=route),tempfile.TemporaryDirectory() as tmp:
                prefix=Path(tmp);meta=prefix/'conda-meta';meta.mkdir();(meta/'history').touch()
                (meta/'python.json').write_text('{"name":"python"}')
                if route=='conda':(meta/'cuda.json').write_text('{"name":"cuda-version"}')
                else:
                    path=prefix/'lib/python3.11/site-packages/nvidia_cuda_runtime_cu12.dist-info';path.mkdir(parents=True)
                    (path/'METADATA').write_text('Name: nvidia-cuda-runtime-cu12\nVersion: 12.2\n')
                with self.assertRaisesRegex(ValueError,'pypims/CUDA'):install.clean_dependency_prefix(prefix)

    def test_thread_and_route_checks_reject_changed_state_dt_and_incomplete_outputs(self):
        for target in ('state_4.bin','timestep_log.txt','maximum_depth.bin','state_index.csv'):
            with self.subTest(target=target),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);first=root/'first';state_fixture(first);second=root/'second';shutil.copytree(first,second)
                self.assertTrue(install.state_bytes_equal(first,second)['bitwise_states'])
                path=second/'output'/target
                if target=='state_index.csv':path.write_text('index,time_s,cells,components,file\n')
                else:path.write_bytes(path.read_bytes()+b'changed')
                with self.assertRaises(AssertionError):install.state_bytes_equal(first,second)

    def test_simulated_virtual_packages_are_rejected_before_conda_detection(self):
        with mock.patch.dict(os.environ,{'CONDA_OVERRIDE_CUDA':'99.0'}):
            with self.assertRaisesRegex(RuntimeError,'Simulated'):requirements.live_virtual_records()


@unittest.skipUnless(HAS_CONDA,'Run MatchSpec controls in the conda-build/base interpreter')
class PrefixRequirements(unittest.TestCase):
    def virtual(self,cuda='12.2'):
        from conda.models.records import PackageRecord
        rows=[('__glibc','2.17','0'),('__archspec','1','x86_64')]
        if cuda is not None:rows.append(('__cuda',cuda,'0'))
        records=[PackageRecord(name=n,version=v,build=b,build_number=0,channel='@',subdir='linux-64') for n,v,b in rows]
        return records,dict(virtual_pkgs=rows,platform='linux-64')

    def prefix(self,root,numpy_python='python >=3.11,<3.12'):
        prefix=root/'prefix';meta=prefix/'conda-meta';meta.mkdir(parents=True);(meta/'history').touch()
        for name,version,depends in [('python','3.11.9',[]),('numpy','1.24.4',[numpy_python])]:
            (meta/(name+'-'+version+'-test_0.json')).write_text(json.dumps(dict(name=name,version=version,build='test_0',
                build_number=0,channel='conda-forge',subdir='linux-64',files=[],depends=depends)))
        return prefix

    def package(self,root):
        path=root/'package.tar.bz2';tar(path,{'info/index.json':json.dumps(dict(name='pypims-subgrid-cuda12',version='0.1.0',
            build='py311_cuda12_0',build_number=0,subdir='linux-64',depends=['python >=3.11,<3.12','numpy <2','__cuda >=12.2'])).encode()})
        return path

    def test_direct_and_transitive_matchspecs_use_actual_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);prefix=self.prefix(root);package=self.package(root);virtual,info=self.virtual()
            with mock.patch.object(requirements,'live_virtual_records',return_value=(virtual,'linux-64')):
                result=requirements.check(prefix,package,info)
            self.assertTrue(result['passed']);self.assertTrue(result['live_virtual_packages_verified'])
            self.assertFalse(result['solver_solve_verified']);self.assertTrue(result['prefix_requirements'])

    def test_low_real_cuda_and_unsatisfied_transitive_requirements_fail(self):
        for bad_cuda,bad_transitive in [(True,False),(False,True)]:
            with self.subTest(cuda=bad_cuda),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);prefix=self.prefix(root,'python >=3.12' if bad_transitive else 'python >=3.11,<3.12')
                package=self.package(root);virtual,info=self.virtual('12.1' if bad_cuda else '12.2')
                with mock.patch.object(requirements,'live_virtual_records',return_value=(virtual,'linux-64')):
                    result=requirements.check(prefix,package,info)
                self.assertFalse(result['passed'])

    def test_recorded_fake_cuda_cannot_replace_live_virtual_packages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);prefix=self.prefix(root);package=self.package(root)
            virtual,_=self.virtual(None);_,fabricated=self.virtual('12.2')
            with mock.patch.object(requirements,'live_virtual_records',return_value=(virtual,'linux-64')):
                with self.assertRaisesRegex(RuntimeError,'differ from the live'):requirements.check(prefix,package,fabricated)

    def test_conda_archive_metadata_is_supported(self):
        from conda_package_handling.api import create
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'source';(source/'info').mkdir(parents=True)
            data=dict(name='example',version='0.1.0',build='0',build_number=0,subdir='linux-64',depends=['python >=3.11'])
            (source/'info/index.json').write_text(json.dumps(data))
            package=create(str(source),['info/index.json'],'example-0.1.0-0.conda',out_folder=str(root))
            self.assertEqual(requirements.package_metadata(Path(package)),data)


class TransferBundle(unittest.TestCase):
    def files(self,root):
        artifacts=root/'artifacts';conda=artifacts/'linux-x86_64';conda.mkdir(parents=True);natives={}
        for abi in ('3.10','3.11'):
            tag=abi.replace('.','');natives[abi]={}
            for backend in ('cpu','cuda'):
                name='pypims_subgrid' if backend=='cpu' else 'pypims_subgrid_cuda12'
                binary=('pypims/_flood_cpu' if backend=='cpu' else 'pypims_subgrid_cuda/_backend')+'.cpython-'+tag+'-x86_64-linux-gnu.so'
                data=(abi+' '+backend+' metadata fixture only').encode();natives[abi][backend]=hashlib.sha256(data).hexdigest()
                wheel=artifacts/(name+'-0.1.0-cp'+tag+'-cp'+tag+'-manylinux2014_x86_64.whl')
                with zipfile.ZipFile(wheel,'w') as archive:archive.writestr(binary,data)
                base='pypims-subgrid'+('-cuda12' if backend=='cuda' else '')
                name=base+'-0.1.0-py'+tag+'_'+('cpu' if backend=='cpu' else 'cuda12')+'_0.tar.bz2'
                metadata=dict(name=base,version='0.1.0',build='test_0',build_number=0,subdir='linux-64',
                              depends=['python >='+abi]+(['__cuda >=12.2'] if backend=='cuda' else []))
                tar(conda/name,{'info/index.json':json.dumps(metadata).encode(),'lib/python'+abi+'/site-packages/'+binary:data})
        reference=root/'native.json';reference.write_text(json.dumps(natives))
        return artifacts,reference

    def args(self,root):
        artifacts,reference=self.files(root)
        return SimpleNamespace(artifacts=artifacts,native_reference=reference,output=root/'transfer.zip',remote_root='/research/install',
            prefix_root='/research/runtimes',dependency310='/research/python310.tar.gz',dependency310_sha256='1'*64,
            dependency311_root='/research/dependencies311',dependency311_manifest=None,allow_pending_dependencies=True,plot_data=None)

    def test_pending_review_bundle_contains_packages_tools_and_hashes_not_dependency_packs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);args=self.args(root);result=prepare.build(args)
            self.assertFalse(result['dependency_packs_included']);self.assertEqual(result['artifacts'],8)
            with zipfile.ZipFile(args.output) as archive:
                plan=json.loads(archive.read('plan.json'));self.assertEqual(plan['status'],'dependency_pack_pending')
                self.assertEqual(plan['gpu_threads'],2);self.assertEqual(plan['threads'],12)
                manifest=json.loads(archive.read('transfer-manifest.json'))
                for row in manifest['files']:
                    self.assertEqual(hashlib.sha256(archive.read(row['path'])).hexdigest(),row['sha256'])
                self.assertEqual(len(json.loads(archive.read('assets/manifest.json'))['files']),8)
                self.assertNotIn('python311-linux-glibc217.tar.gz',archive.namelist())

    def test_unfrozen_dependencies_or_wrong_native_bytes_cannot_make_a_ready_bundle(self):
        for mode in ('dependency','native'):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);args=self.args(root)
                if mode=='dependency':args.allow_pending_dependencies=False
                else:
                    reference=json.loads(args.native_reference.read_text());reference['3.10']['cpu']='0'*64
                    args.native_reference.write_text(json.dumps(reference))
                with self.assertRaises(ValueError):prepare.build(args)
                self.assertFalse(args.output.exists())


if __name__=='__main__':unittest.main()
