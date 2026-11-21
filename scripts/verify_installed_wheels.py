"""Check installed native code and bundled runtime data against source wheels.
将已安装的原生代码及捆绑运行数据与来源 wheel 逐字节核对。
"""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--wheels',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    from pypims import flood
    result=dict(passed=False,scope='Native modules and non-Python runtime bytes; not full-event acceptance',backends={})
    for wheel in sorted(a.wheels.glob('*.whl')):
        backend='cuda' if wheel.name.startswith('pypims_subgrid_cuda12-') else 'cpu'
        info=flood.backend_info(backend)
        if not info['available']:raise RuntimeError('Installed native module unavailable')
        root=Path(info['path']).parent.parent;checked={}
        with zipfile.ZipFile(wheel) as z:
            for name in z.namelist():
                if name.endswith('/') or name.endswith('.py') or '.dist-info/' in name:continue
                expected=hashlib.sha256(z.read(name)).hexdigest();path=root/name
                if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
                    raise RuntimeError('Installed native/runtime bytes changed: '+name)
                checked[name]=expected
        result['backends'][backend]=dict(native=info,verified_runtime_sha256=checked)
    if set(result['backends'])!={'cpu','cuda'}:raise RuntimeError('Expected both paired backend wheels')
    result['passed']=True;a.output.write_text(json.dumps(result,indent=2)+'\n')
    print('PASS: installed native and bundled runtime bytes match the wheels')


if __name__=='__main__':main()
