"""Refresh Python/docs while preserving every repaired native/dependency byte.
更新 Python 与文档，逐字节保留已修复的原生模块及依赖；仍须安装验收。
"""
import argparse
import base64
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import zipfile


def sha(data):return hashlib.sha256(data).hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--wheel',type=Path,required=True)
    p.add_argument('--expected-sha256',required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();source=Path(__file__).resolve().parents[1]
    original=a.wheel.read_bytes()
    if sha(original)!=a.expected_sha256:raise ValueError('Original candidate wheel checksum differs')
    subprocess.run([sys.executable,str(source/'scripts/check_numerics.py')],check=True)
    with zipfile.ZipFile(io.BytesIO(original)) as archive:
        data={n:archive.read(n) for n in archive.namelist() if not n.endswith('/')}
    info=[n for n in data if n.endswith('.dist-info/METADATA')]
    if len(info)!=1:raise ValueError('Expected one wheel distribution')
    dist=info[0].rsplit('/',1)[0]
    package='pypims_subgrid_cuda' if a.wheel.name.startswith('pypims_subgrid_cuda12-') else 'pypims'
    changed=[]
    for f in sorted((source/package).rglob('*.py')):
        n=f.relative_to(source).as_posix()
        # delvewheel patches the root initializer to locate its bundled DLLs.
        # delvewheel 修改包入口以定位捆绑 DLL，保留该入口的原始字节。
        if n==package+'/__init__.py':continue
        content=f.read_bytes()
        if data.get(n)!=content:changed.append(n);data[n]=content
    for n in list(data):
        if n.startswith(package+'/') and n.endswith('.py') and not (source/n).is_file():
            raise ValueError('Python removal needs an explicit migration: '+n)
    for f in [source/'LICENSE.txt',source/'authors.md',source/'THIRD_PARTY.md',*sorted((source/'licenses').glob('*.txt'))]:
        candidates=[n for n in data if n.startswith(dist+'/') and n.endswith('/'+f.name)]
        if len(candidates)>1:raise ValueError('Duplicate license ownership: '+f.name)
        n=candidates[0] if candidates else dist+'/licenses/'+f.name
        data[n]=f.read_bytes()
    body=(source/'README.md').read_text(encoding='utf-8')
    def link(m):
        target=m.group(2)
        if '://' in target or target.startswith('#'):return m.group(0)
        base='https://raw.githubusercontent.com/lujiabo98/pypims-subgrid/main/' if m.group(1).startswith('!') else 'https://github.com/lujiabo98/pypims-subgrid/blob/main/'
        return m.group(1)+'('+base+target+')'
    body=re.sub(r'(!?\[[^\]]*\])\(([^)]+)\)',link,body)
    metadata=data[info[0]].decode('utf-8').replace('\r\n','\n')
    headers=metadata.split('\n\n',1)[0]
    data[info[0]]=(headers+'\n\n'+body+'\n').encode('utf-8')
    record=dist+'/RECORD';data.pop(record,None)
    log=io.StringIO(newline='');writer=csv.writer(log,lineterminator='\n')
    for n,content in sorted(data.items()):
        checksum=base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b'=').decode('ascii')
        writer.writerow([n,'sha256='+checksum,len(content)])
    writer.writerow([record,'','']);data[record]=log.getvalue().encode('utf-8')
    with zipfile.ZipFile(io.BytesIO(original)) as archive:
        # All non-Python runtime files, including DLLs and texture/math data, stay fixed.
        # 所有非 Python 运行文件（包括 DLL 和查表/算术数据）保持不变。
        protected={n:sha(archive.read(n)) for n in archive.namelist()
                   if not n.endswith('/') and '.dist-info/' not in n and not n.endswith('.py')}
        if any(sha(data[n])!=value for n,value in protected.items()):raise RuntimeError('Native or runtime data changed')
    a.output.mkdir(parents=True,exist_ok=True);target=a.output/a.wheel.name
    if target.exists():raise FileExistsError(target)
    with zipfile.ZipFile(target,'x',zipfile.ZIP_DEFLATED) as archive:
        for n,content in sorted(data.items()):archive.writestr(n,content)
    receipt=dict(source_wheel_sha256=a.expected_sha256,wheel_sha256=sha(target.read_bytes()),
                 numerical_sources_verified=True,changed_python=changed,protected_runtime_sha256=protected,
                 clean_install_passed=False,numerical_acceptance='pending; inherit only matching native-hash evidence')
    target.with_suffix('.refresh.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps(dict(file=str(target),**receipt)))


if __name__=='__main__':main()
