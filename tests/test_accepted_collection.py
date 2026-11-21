"""Complete-matrix collection and provider failure controls without simulations.
完整矩阵汇总与来源失败路径控制，不运行洪水模拟或读取凭据。
"""
import copy
import hashlib
import importlib.util
import itertools
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import urllib.request
import warnings
import zipfile


spec = importlib.util.spec_from_file_location('collect_accepted', Path(__file__).resolve().parents[1] / 'scripts/collect_accepted.py')
collector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(collector)


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def fixture(root):
    files, entries = {}, []
    for backend, platform, py, fmt in itertools.product(('cpu', 'cuda12'), ('windows-x86_64', 'linux-x86_64'), ('3.10', '3.11'), ('wheel', 'conda')):
        name = '%s/py%s/%s.%s' % (platform, py.replace('.', ''), backend, 'whl' if fmt == 'wheel' else 'conda')
        payload = ('validated fixture ' + name).encode('ascii')
        files[name] = payload
        entries.append(dict(backend=backend, platform=platform, python=py, format=fmt,
                            file=name, sha256=checksum(payload), native_binary_sha256='a' * 64,
                            clean_install_passed=True, complete_events_passed=True, sources_unchanged=True,
                            exact_station_times=True, resolutions_m=[25, 50, 100, 200], duration_s=245700,
                            **{name:0. for name in collector.LIMITS}))
    source = 'source/pypims-subgrid-0.1.0.tar.gz'
    files[source] = b'validated source fixture'
    manifest = dict(version='0.1.0', passed=True, artifacts=entries,
                    source_sdist=dict(file=source, sha256=checksum(files[source]), build_verified=True, numeric_sources_verified=True))
    path = root / 'acceptance.json'
    path.write_text(json.dumps(manifest), encoding='utf-8')
    return path, manifest, files


def provider(root, files, name='provider.zip', extras=(), allowed=()):
    path = root / name
    with zipfile.ZipFile(path, 'w') as archive:
        for member, data in files.items():
            archive.writestr(member, data)
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            for member, data in extras:
                if isinstance(member,str) and '\\' in member:
                    # Preserve a malicious raw member; Windows ZipInfo otherwise normalizes it.
                    # 保留恶意原始成员名；Windows ZipInfo 默认会先规范化反斜线。
                    info=zipfile.ZipInfo('placeholder');info.filename=info.orig_filename=member
                    archive.writestr(info,data)
                else:
                    archive.writestr(member, data)
    return dict(kind='local', path=str(path), sha256=collector.digest(path),
                members={n:n for n in files}, allowed_extra=list(allowed))


class AcceptedCollection(unittest.TestCase):
    def test_multiple_providers_preserve_paths_and_exclude_only_declared_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); manifest, _, files = fixture(root)
            first = {n:b for n,b in files.items() if n.endswith('.whl')}
            second = {n:b for n,b in files.items() if n not in first}
            sources = [provider(root, first, 'wheels.zip', [('provenance.json', b'{}')], ['provenance.json']),
                       provider(root, second, 'conda-source.zip')]
            result = collector.collect(manifest, sources, root/'accepted', root/'cache', receipt=root/'receipt.json')
            self.assertTrue(result['passed'])
            self.assertEqual({p.relative_to(root/'accepted').as_posix() for p in (root/'accepted').rglob('*') if p.is_file()}, set(files))
            for name, data in files.items():
                self.assertEqual((root/'accepted'/name).read_bytes(), data)
            self.assertTrue((root/'receipt.json').is_file())
            self.assertFalse((root/'accepted/provenance.json').exists())
            self.assertFalse((root/'cache').exists())

    def test_raw_source_archive_and_zip_packages_are_combined(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); manifest, data, files = fixture(root)
            source = data['source_sdist']['file']; raw = root/'source.tar.gz'; raw.write_bytes(files[source])
            packages = provider(root, {n:b for n,b in files.items() if n != source})
            config = dict(kind='local', mode='file', path=str(raw), sha256=checksum(raw.read_bytes()), members={source:raw.name})
            result = collector.collect(manifest, [packages, config], root/'accepted', root/'cache')
            self.assertEqual(len(result['files']), 17)

    def test_pending_incomplete_or_out_of_tolerance_stops_before_io(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); path, base, files = fixture(root)
            changes = [('pending', lambda d:d.update(passed=False)),
                       ('incomplete', lambda d:d['artifacts'].pop()),
                       ('unverified-source', lambda d:d['source_sdist'].update(build_verified=False)),
                       ('numerical-failure', lambda d:d['artifacts'][0].update(depth_eta_max_m=1.01e-6)),
                       ('missing-native', lambda d:d['artifacts'][0].update(native_binary_sha256='not-a-hash'))]
            for name, change in changes:
                with self.subTest(name=name):
                    data = copy.deepcopy(base); change(data); path.write_text(json.dumps(data))
                    source = dict(kind='actions', artifact_id=1, sha256='b'*64, members={n:n for n in files})
                    with mock.patch.object(collector, 'github_source', side_effect=AssertionError('Unexpected network call')) as fetch:
                        with self.assertRaises(ValueError):
                            collector.collect(path, [source], root/'output', root/'cache', 'owner/repo', 'FAKE_TEST_TOKEN')
                        fetch.assert_not_called()
                    self.assertFalse((root/'output').exists()); self.assertFalse((root/'cache').exists())

    def test_unlisted_extra_file_and_duplicate_zip_member_are_rejected(self):
        for extra, pattern in [('unexpected.whl', 'extra provider ZIP'), ('linux-x86_64/py310/cpu.whl', 'Duplicate ZIP')]:
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); manifest, _, files = fixture(root)
                source = provider(root, files, extras=[(extra, b'unaccepted')])
                with self.assertRaisesRegex(ValueError, pattern):
                    collector.collect(manifest, [source], root/'output', root/'cache')
                self.assertFalse((root/'output').exists())

    def test_path_traversal_absolute_drive_and_backslash_members_are_rejected(self):
        for name in ('../outside.whl', '/outside.whl', 'C:/outside.whl', 'folder\\outside.whl'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); manifest, _, files = fixture(root)
                source = provider(root, files, extras=[(name, b'unaccepted')])
                with self.assertRaisesRegex(ValueError, 'artifact path'):
                    collector.collect(manifest, [source], root/'output', root/'cache')
                self.assertFalse((root/'output').exists()); self.assertFalse((root/'outside.whl').exists())

    def test_symlink_member_is_rejected_before_output_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); manifest, _, files = fixture(root); source = provider(root, files)
            link = zipfile.ZipInfo('symlink'); link.create_system=3; link.external_attr=(stat.S_IFLNK|0o777)<<16
            with zipfile.ZipFile(source['path'], 'a') as archive:
                archive.writestr(link, '../outside')
            source['sha256'] = collector.digest(source['path'])
            with self.assertRaisesRegex(ValueError, 'Linked'):
                collector.collect(manifest, [source], root/'output', root/'cache')
            self.assertFalse((root/'output').exists())

    def test_bad_outer_or_inner_checksum_is_rejected(self):
        for outer in (True, False):
            with self.subTest(outer=outer), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); manifest, _, files = fixture(root)
                if not outer:files[next(iter(files))] = b'changed package'
                source = provider(root, files)
                if outer:source['sha256'] = '0'*64
                with self.assertRaisesRegex(ValueError, 'checksum differs'):
                    collector.collect(manifest, [source], root/'output', root/'cache')
                self.assertFalse((root/'output').exists())

    def test_missing_or_duplicate_mapping_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); manifest, _, files = fixture(root); source = provider(root, files)
            incomplete = copy.deepcopy(source); incomplete['members'].pop(next(iter(files)))
            for providers in ([incomplete], [source, source]):
                with self.subTest(count=len(providers)), self.assertRaises(ValueError):
                    collector.collect(manifest, providers, root/'output', root/'cache')
                self.assertFalse((root/'output').exists())

    def test_manifest_path_traversal_and_case_collisions_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); _, base, _=fixture(root)
            for name in ('../escape.whl', base['artifacts'][1]['file'].upper()):
                data=copy.deepcopy(base);data['artifacts'][0]['file']=name
                with self.subTest(name=name), self.assertRaises(ValueError):collector.accepted_entries(data)

    def test_nonportable_windows_names_are_rejected_on_every_platform(self):
        for name in ('CON.whl','folder/file?.whl','folder/file*.whl','bad\nname.whl','folder/end.','folder/end '):
            with self.subTest(name=name),self.assertRaises(ValueError):collector.safe_name(name)

    def test_redirect_drops_cross_host_authorization_and_retains_same_host(self):
        request=urllib.request.Request('https://api.github.com/repository',headers={'Authorization':'Bearer FAKE_TEST_TOKEN'})
        cross=collector.SafeRedirect().redirect_request(request,None,302,'Found',{},'https://storage.example/file')
        same=collector.SafeRedirect().redirect_request(request,None,302,'Found',{},'https://api.github.com/other')
        self.assertIsNone(cross.get_header('Authorization'))
        self.assertEqual(same.get_header('Authorization'),'Bearer FAKE_TEST_TOKEN')
        self.assertEqual(request.get_header('Authorization'),'Bearer FAKE_TEST_TOKEN')

    def test_strict_bundle_cli_checks_the_same_complete_matrix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);manifest,_,files=fixture(root);source=provider(root,files)
            command=[sys.executable,str(Path(collector.__file__)),'verify-bundle','--manifest',str(manifest),
                     '--bundle',source['path'],'--sha256',source['sha256'],'--output',str(root/'accepted')]
            run=subprocess.run(command,capture_output=True,text=True,check=True)
            self.assertEqual(json.loads(run.stdout.splitlines()[-1])['files'],17)
            self.assertFalse((root/'provider-cache').exists())


if __name__ == '__main__':
    unittest.main()
