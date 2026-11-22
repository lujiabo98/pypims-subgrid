"""Conda recipes must preserve every original wheel notice without ambiguity.
Conda 配方必须无歧义地保留 wheel 中的全部原始声明。
"""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile


ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('conda_recipe_notices',ROOT/'scripts/conda_recipe.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class CondaRecipeLicenses(unittest.TestCase):
    def notices(self):
        return {'LICENSE.txt','authors.md','THIRD_PARTY.md'}|{p.name for p in (ROOT/'licenses').iterdir() if p.is_file()}

    def members(self,distribution='pypims_subgrid',layout='nested'):
        owner=distribution+'-0.1.0.dist-info/'
        result=[(owner+n,b'metadata') for n in ('METADATA','WHEEL','RECORD','top_level.txt')]
        for name in sorted(self.notices()):
            prefix='' if layout=='root' else 'licenses/'
            if layout=='setuptools' and name not in {'LICENSE.txt','authors.md','THIRD_PARTY.md'}:
                prefix+='licenses/'
            if layout=='mixed' and name in {'LICENSE.txt','authors.md','THIRD_PARTY.md','GCC-runtime-exception-3.1.txt'}:
                prefix=''
            result.append((owner+prefix+name,('notice '+name).encode()))
        result.append(('pypims/placeholder.py',b'# no solver is loaded'))
        return result

    def write(self,path,members):
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',UserWarning)
            with zipfile.ZipFile(path,'w') as archive:
                for name,body in members:
                    # Bypass ZipInfo's Windows normalization to test raw hostile paths.
                    # 绕过 ZipInfo 在 Windows 上的规范化，测试原始恶意路径。
                    if isinstance(name,str) and ('\\' in name or '\x00' in name):
                        raw=zipfile.ZipInfo('placeholder');raw.filename=name;raw.orig_filename=name;name=raw
                    archive.writestr(name,body)

    def test_root_nested_setuptools_and_mixed_layouts_for_cpu_and_cuda(self):
        for distribution in ('pypims_subgrid','pypims_subgrid_cuda12'):
            for layout in ('root','nested','setuptools','mixed'):
                with self.subTest(distribution=distribution,layout=layout),tempfile.TemporaryDirectory() as tmp:
                    wheel=Path(tmp)/'candidate.whl';members=self.members(distribution,layout)
                    self.write(wheel,members)
                    got=module.collect_license_files(wheel,distribution)
                    expected=sorted(n for n,_ in members if n.rsplit('/',1)[-1] in self.notices())
                    self.assertEqual(got,expected)
                    self.assertEqual(len(got),len(self.notices()))
                    self.assertTrue(any(n.endswith('.docx') for n in got))
                    self.assertTrue(any(n.endswith('.json') for n in got))
                    self.assertTrue(any('reading-copy.txt' in n for n in got))

    def test_cli_writes_sorted_explicit_yaml_list_and_keeps_gpl_identifier(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);wheel=root/'pypims_subgrid_cuda12-0.1.0-cp311-cp311-manylinux2014_x86_64.whl'
            self.write(wheel,self.members('pypims_subgrid_cuda12','mixed'));out=root/'recipe'
            args=['conda_recipe.py','--wheel',str(wheel),'--output',str(out),'--cuda-min','12.2']
            with patch.object(sys,'argv',args),contextlib.redirect_stdout(io.StringIO()):module.main()
            text=(out/'meta.yaml').read_text()
            self.assertIn('  license: GPL-3.0-only\n  license_file:\n',text)
            payload=text.split('  license_file:\n',1)[1].split('  summary:',1)[0]
            actual=[json.loads(line.strip()[2:]) for line in payload.splitlines()]
            self.assertEqual(actual,module.collect_license_files(wheel,'pypims_subgrid_cuda12'))
            self.assertIn('    - __cuda >=12.2\n',text)

    def test_missing_notice_rejects_before_recipe_directory_is_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);wheel=root/'pypims_subgrid-0.1.0-cp310-cp310-win_amd64.whl';out=root/'recipe'
            self.write(wheel,[(n,b) for n,b in self.members() if not n.endswith('runtime-notice-provenance.json')])
            with patch.object(sys,'argv',['recipe','--wheel',str(wheel),'--output',str(out)]):
                with self.assertRaisesRegex(ValueError,'Missing wheel notices'):module.main()
            self.assertFalse(out.exists())

    def test_unsafe_paths_duplicates_and_ambiguous_owners_are_rejected(self):
        owner='pypims_subgrid-0.1.0.dist-info/'
        attacks=[('../escape.txt','Unsafe'),('/absolute','Unsafe'),('C:/escape','Unsafe'),
                 ('pypims\\escape.txt','Unsafe'),('pypims/./escape','Unsafe'),('pypims//escape','Unsafe'),
                 ('pypims/escape\x00hidden','Unsafe'),('pypims/placeholder.py','Duplicate wheel path'),
                 ('PYPIMS/placeholder.py','Duplicate wheel path'),
                 (owner+'LICENSE.txt','Duplicate notice ownership'),
                 ('other-0.1.0.dist-info/LICENSE.txt','distribution owner'),
                 ('OTHER-0.1.0.DIST-INFO/LICENSE.txt','distribution owner'),
                 ('pypims/'+owner+'LICENSE.txt','distribution owner'),
                 (owner+'unreviewed.txt','Unknown wheel metadata'),
                 (owner+'licenses/unreviewed.txt','Unknown wheel metadata'),
                 (owner+'unexpected/LICENSE.txt','Unknown wheel metadata'),
                 (owner+'licenses/licenses/licenses/LICENSE.txt','Unknown wheel metadata')]
        for name,error in attacks:
            with self.subTest(name=name),tempfile.TemporaryDirectory() as tmp:
                wheel=Path(tmp)/'candidate.whl';self.write(wheel,self.members()+[(name,b'bad')])
                with self.assertRaisesRegex(ValueError,error):module.collect_license_files(wheel,'pypims_subgrid')

    def test_duplicate_raw_zip_member_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            wheel=Path(tmp)/'candidate.whl';members=self.members();self.write(wheel,members+[members[0]])
            with self.assertRaisesRegex(ValueError,'Duplicate wheel path'):module.collect_license_files(wheel,'pypims_subgrid')

    def test_symlink_empty_notice_and_file_directory_conflict_are_rejected(self):
        owner='pypims_subgrid-0.1.0.dist-info/'
        symlink=zipfile.ZipInfo('pypims/link');symlink.create_system=3;symlink.external_attr=(stat.S_IFLNK|0o777)<<16
        cases=[(self.members()+[(symlink,b'../../outside')],'Unsupported wheel member'),
               ([(n,b'' if n.endswith('authors.md') else body) for n,body in self.members()],'Empty notice'),
               (self.members()+[('pypims/placeholder.py/child',b'bad')],'file/directory conflict')]
        for members,error in cases:
            with self.subTest(error=error),tempfile.TemporaryDirectory() as tmp:
                wheel=Path(tmp)/'candidate.whl';self.write(wheel,members)
                with self.assertRaisesRegex(ValueError,error):module.collect_license_files(wheel,'pypims_subgrid')

    def test_missing_required_metadata_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            wheel=Path(tmp)/'candidate.whl';self.write(wheel,[(n,b) for n,b in self.members() if not n.endswith('/METADATA')])
            with self.assertRaisesRegex(ValueError,'Missing wheel metadata'):module.collect_license_files(wheel,'pypims_subgrid')


if __name__=='__main__':unittest.main()
