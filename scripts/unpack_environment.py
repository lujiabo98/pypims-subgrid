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
    p.add_argument('--sha256',required=True);p.add_argument('--prefix',type=Path,required=True)
    p.add_argument('--relocate-existing',action='store_true',help='Retry relocation after a pre-execution failure / 在执行前失败后重试重定位')
    a=p.parse_args()
    h=hashlib.sha256()
    with a.archive.open('rb') as stream:
        for block in iter(lambda:stream.read(8*1024*1024),b''):h.update(block)
    if h.hexdigest()!=a.sha256:raise ValueError('Environment archive checksum mismatch')
    prefix=a.prefix.resolve()
    if not a.relocate_existing:prefix.mkdir(parents=True,exist_ok=False)
    with zipfile.ZipFile(a.archive) as archive:
        for name in archive.namelist():
            target=(prefix/name).resolve()
            if target!=prefix and prefix not in target.parents:raise ValueError('Unsafe archive path')
        if a.relocate_existing:
            # Only retry an intact interpreter and relocation entrypoints.
            # 只重试仍与原归档一致的解释器和重定位入口。
            for name in ['python.exe','Scripts/conda-unpack-script.py','Scripts/conda_unpack_progress.py']:
                if hashlib.sha256((prefix/name).read_bytes()).digest()!=hashlib.sha256(archive.read(name)).digest():
                    raise ValueError('Existing relocation entrypoint changed: '+name)
        else:archive.extractall(prefix)
    env=dict(os.environ)
    system_root=Path(os.environ['SystemRoot'])
    env['PATH']=';'.join(map(str,[prefix/'Library/bin',prefix,prefix/'Scripts',system_root/'System32',system_root]))
    env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None)
    env.update(CONDA_PREFIX=str(prefix),GDAL_DATA=str(prefix/'Library/share/gdal'),PROJ_LIB=str(prefix/'Library/share/proj'))
    env.pop('GDAL_DRIVER_PATH',None)
    code='import sys,runpy;sys.path.insert(0,'+repr(str(prefix/'Scripts'))+');runpy.run_path('+repr(str(prefix/'Scripts/conda-unpack-script.py'))+',run_name="__main__")'
    subprocess.run([str(prefix/'python.exe'),'-I','-c',code],env=env,check=True)
    code='import os,sys;cookie=os.add_dll_directory(os.path.join(sys.prefix,"Library","bin"));import numpy,pandas,scipy,matplotlib,rasterio,fiona; print(sys.version,numpy.__version__,matplotlib.__version__)'
    subprocess.run([str(prefix/'python.exe'),'-I','-c',code],env=env,check=True)
    print('OFFLINE_ENVIRONMENT_VERIFIED',prefix)


if __name__=='__main__':main()
