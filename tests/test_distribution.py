"""Publication staging must exclude unaccepted files and preserve ownership.
发布暂存须排除未验收文件，并保持发行包所有权边界。
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('stage_release',Path(__file__).resolve().parents[1]/'scripts/stage_release.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class DistributionStaging(unittest.TestCase):
    def test_cpu_stages_only_accepted_cpu_and_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);art=root/'artifacts';art.mkdir()
            entries=[]
            for backend in ('cpu','cuda12'):
                path=art/(backend+'.whl');path.write_bytes(backend.encode())
                entries.append(dict(file=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),format='wheel',backend=backend))
            (art/'unaccepted.whl').write_bytes(b'not reviewed')
            source=art/'source.tar.gz';source.write_bytes(b'frozen source')
            manifest=root/'accepted.json';manifest.write_text(json.dumps(dict(passed=True,artifacts=entries,source_sdist=dict(file=source.name,sha256=hashlib.sha256(source.read_bytes()).hexdigest()))))
            files=module.stage(manifest,art,root/'registry','cpu')
            self.assertEqual(set(files),{'cpu.whl','source.tar.gz'})
            (art/'cpu.whl').write_bytes(b'tampered')
            with self.assertRaisesRegex(ValueError,'checksum'):
                module.stage(manifest,art,root/'tampered','cpu')

    def test_pending_manifest_stops_before_output_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);manifest=root/'accepted.json';manifest.write_text('{"passed":false}')
            with self.assertRaisesRegex(ValueError,'not passed'):
                module.stage(manifest,root,root/'registry','cuda12')
            self.assertFalse((root/'registry').exists())


if __name__=='__main__':unittest.main()
