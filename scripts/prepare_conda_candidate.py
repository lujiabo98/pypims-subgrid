"""Verify a private wheel bundle and select one ABI/platform without recompiling.
核验私有 wheel 包并选择平台与 ABI，不重新编译原生求解器。
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import zipfile


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bundle',type=Path,required=True);p.add_argument('--sha256',required=True)
    p.add_argument('--python',choices=['3.10','3.11'],required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if hashlib.sha256(a.bundle.read_bytes()).hexdigest()!=a.sha256:raise ValueError('Private candidate bundle checksum differs')
    a.output.mkdir(parents=True,exist_ok=False)
    with zipfile.ZipFile(a.bundle) as z:
        data=json.loads(z.read('manifest.json'));names={r['file'] for r in data['wheels']}
        if len(names)!=8 or names|{'manifest.json'}!=set(z.namelist()):raise ValueError('Unexpected private candidate files')
        for row in data['wheels']:
            if Path(row['file']).name!=row['file']:raise ValueError('Unsafe wheel path')
            content=z.read(row['file'])
            if hashlib.sha256(content).hexdigest()!=row['sha256']:raise ValueError('Wheel checksum differs')
            if '-cp'+a.python.replace('.','')+'-' not in row['file']:continue
            platform='win_amd64' if sys.platform=='win32' else 'manylinux2014_x86_64'
            if platform not in row['file']:continue
            (a.output/row['file']).write_bytes(content)
    if len(list(a.output.glob('*.whl')))!=2:raise ValueError('Expected one CPU and one CUDA wheel')


if __name__=='__main__':main()
