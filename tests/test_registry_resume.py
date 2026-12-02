"""Recovery must bind genuine successful source steps and omit partial files."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import restore_registry_stages as recovery


class StageRecovery(unittest.TestCase):
    def fixture(self, bad=None):
        digest='1'*64
        job={'steps':[]}
        data=io.BytesIO()
        with zipfile.ZipFile(data,'w') as archive:
            for i,(stage,title) in enumerate(recovery.STEPS.items()):
                success=stage in ('pip','conda-cpu')
                job['steps'].append(dict(name=title,number=i+1,status='completed',
                                         conclusion='success' if success else 'failure'))
                mode='conda' if stage in recovery.SOLVES else stage
                row=dict(mode=mode, route=mode, passed=success, python='3.11', platform='linux-x86_64',
                         manifest_sha256=digest, component='cpu' if stage=='conda-cpu' else 'both')
                if stage=='pip' and bad:
                    row.update(bad)
                archive.writestr(stage+'/acceptance.json',json.dumps(row))
                archive.writestr(stage+'/data.bin',stage.encode())
                if stage in recovery.SOLVES:
                    archive.writestr(recovery.SOLVES[stage],json.dumps(dict(success=success)))
        data.seek(0)
        return zipfile.ZipFile(data),job,digest

    def test_copy_only_successful_steps_and_their_solve_records(self):
        archive,job,digest=self.fixture()
        with archive,tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            stages,hashes=recovery.extract_passes(archive,job,'linux-x86_64','3.11',digest,root)
            self.assertEqual(set(stages),{'pip','conda-cpu'})
            self.assertEqual(set(hashes),{'pip/acceptance.json','pip/data.bin','conda-cpu/acceptance.json',
                                          'conda-cpu/data.bin','conda-cpu-solve.json'})
            self.assertFalse((root/'conda-addon-solve.json').exists())
            self.assertFalse((root/'sdist').exists())
            for name,checksum in hashes.items():
                self.assertEqual(recovery.sha((root/name).read_bytes()),checksum)

    def test_mismatched_passed_receipt_cannot_restore(self):
        for bad in ({'manifest_sha256':'2'*64},{'python':'3.10'},{'platform':'windows-x86_64'},
                    {'passed':False},{'route':'conda'}):
            archive,job,digest=self.fixture(bad)
            with self.subTest(bad=bad),archive,tempfile.TemporaryDirectory() as tmp:
                with self.assertRaisesRegex(ValueError,'Mismatched'):
                    recovery.extract_passes(archive,job,'linux-x86_64','3.11',digest,Path(tmp))

    def test_recreate_cpu_prefix_only_from_original_frozen_public_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'spec'
            record=dict(url='https://conda.anaconda.org/conda-forge/linux-64/python-3.11-conda.conda',md5='a'*32)
            for bad in (dict(record,url='file:///changed.conda'),dict(record,md5=None)):
                with self.assertRaises(ValueError):recovery.write_cpu_spec({'dependency_records':[bad]},path)
            recovery.write_cpu_spec({'dependency_records':[record]},path)
            self.assertEqual(path.read_text().splitlines(),['@EXPLICIT',record['url']+'#'+record['md5']])


if __name__=='__main__':
    unittest.main()
