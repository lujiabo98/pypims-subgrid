"""Install repaired candidates into new Windows targets and verify native bytes.
将修复后的候选包安装到新 Windows 目录，并核对原生文件字节。
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--plan',type=Path,required=True)
    a=p.parse_args();plan=json.loads(a.plan.read_text(encoding='utf-8'))
    report=Path(plan['report']);report.parent.mkdir(parents=True,exist_ok=True)
    if report.exists():raise FileExistsError(report)
    source=Path(__file__).resolve().parents[1];results=[]
    for row in plan['environments']:
        prefix=Path(row['prefix']);installed=Path(row['installed']);out=Path(row['output'])
        if installed.exists() or out.exists():raise FileExistsError('Use new installation and receipt directories')
        out.mkdir(parents=True);wheels=[]
        for item in row['wheels']:
            wheel=Path(item['path'])
            if hashlib.sha256(wheel.read_bytes()).hexdigest()!=item['sha256']:raise ValueError('Wheel checksum differs')
            wheels.append(wheel)
        env=dict(os.environ);system=Path(os.environ['SystemRoot'])
        env['PATH']=';'.join(map(str,[prefix/'Library/bin',prefix,prefix/'Scripts',system/'System32',system]))
        env.update(PYTHONUTF8='1',PYTHONNOUSERSITE='1',OPENBLAS_NUM_THREADS='1',MPLBACKEND='Agg',
                   GDAL_DATA=str(prefix/'Library/share/gdal'),PROJ_LIB=str(prefix/'Library/share/proj'))
        for key in ('PYTHONPATH','PYTHONHOME','GDAL_DRIVER_PATH'):env.pop(key,None)
        python=prefix/'python.exe'
        with (out/'install.log').open('wb') as stream:
            subprocess.run([str(python),'-m','pip','install','--no-deps','--no-index','--target',str(installed)]+list(map(str,wheels)),
                           env=env,cwd=str(out),stdout=stream,stderr=subprocess.STDOUT,check=True)
        boot=out/'bootstrap';boot.mkdir()
        (boot/'sitecustomize.py').write_text("import os,sys\n_dll_cookie=os.add_dll_directory(os.path.join(sys.prefix,'Library','bin'))\n")
        env['PYTHONPATH']=';'.join(map(str,[boot,installed]))
        # Select this ABI's wheel directory; never mix 3.10 and 3.11 in one check.
        # 每次只核查当前 ABI 的 wheel，避免混用 3.10 与 3.11。
        selected=out/'wheels';selected.mkdir()
        for wheel in wheels:
            import shutil
            shutil.copyfile(wheel,selected/wheel.name)
        commands=[([python,source/'scripts/verify_installed_wheels.py','--wheels',selected,'--output',out/'native-bytes.json'],'verify.log'),
                  ([python,'-m','pypims.cli','info'],'backend-info.json')]
        for command,name in commands:
            with (out/name).open('wb') as stream:
                subprocess.run(list(map(str,command)),env=env,cwd=str(out),stdout=stream,stderr=subprocess.STDOUT,check=True)
        info=json.loads((out/'backend-info.json').read_text(encoding='utf-8'))
        for backend,expected in row['expected_native_sha256'].items():
            if not info[backend]['available'] or info[backend]['sha256']!=expected:raise RuntimeError('Accepted native bytes changed')
        results.append(dict(python=row['python'],installed=str(installed),native=info,native_bytes_verified=True))
    report.write_text(json.dumps(dict(passed=True,scope='Installed packaging and native bytes; numerical evidence separate',environments=results),indent=2)+'\n')
    print(json.dumps(dict(passed=True,report=str(report))))


if __name__=='__main__':main()
