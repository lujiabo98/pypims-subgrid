"""Restore a hash-verified conda-pack environment without network access.
无需网络，恢复经过哈希核验的 conda-pack 环境。
"""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import zipfile


def main():
    p=argparse.ArgumentParser();p.add_argument('--archive',type=Path,required=True)
    p.add_argument('--sha256',required=True);p.add_argument('--prefix',type=Path,required=True);a=p.parse_args()
    h=hashlib.sha256()
    with a.archive.open('rb') as stream:
        for block in iter(lambda:stream.read(8*1024*1024),b''):h.update(block)
    if h.hexdigest()!=a.sha256:raise ValueError('Environment archive checksum mismatch')
    prefix=a.prefix.resolve();prefix.mkdir(parents=True,exist_ok=False)
    with zipfile.ZipFile(a.archive) as archive:
        for name in archive.namelist():
            target=(prefix/name).resolve()
            if target!=prefix and prefix not in target.parents:raise ValueError('Unsafe archive path')
        archive.extractall(prefix)
    env=dict(os.environ);env['PATH']=';'.join(map(str,[prefix,prefix/'Library/bin',prefix/'Scripts']))+';'+env['PATH']
    env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None)
    subprocess.run([str(prefix/'python.exe'),'-I',str(prefix/'Scripts/conda-unpack-script.py')],env=env,check=True)
    subprocess.run([str(prefix/'python.exe'),'-I','-c','import sys,numpy,pandas,scipy,matplotlib,rasterio,fiona; print(sys.version,numpy.__version__,matplotlib.__version__)'],env=env,check=True)
    print('OFFLINE_ENVIRONMENT_VERIFIED',prefix)


if __name__=='__main__':main()
