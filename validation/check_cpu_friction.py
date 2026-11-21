"""Validate the shared host friction formula against 70-digit algebra.
使用 70 位代数参照核验共用主机摩阻公式。
"""
import argparse,hashlib,io,json,os,subprocess
from decimal import Decimal,localcontext
from pathlib import Path
import numpy as np

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',required=True);p.add_argument('--output',required=True);p.add_argument('--cxx',default='cl' if os.name=='nt' else 'g++');a=p.parse_args()
 src=Path(a.source).resolve();out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=False)
 fixture=src/'examples/validation/friction_v9.json';cases=json.loads(fixture.read_text());assert len(cases)==7
 exe=out/('friction.exe' if os.name=='nt' else 'friction');cpp=src/'validation/cpu_friction_probe.cc'
 includes=sorted(set(p.parent for p in (src/'pypims/lib/include').rglob('*.h')))
 if os.name=='nt':cmd=[a.cxx,'/nologo','/EHsc','/std:c++14','/O2','/fp:strict','/utf-8',str(cpp),'/Fe:'+str(exe)]+['/I'+str(p) for p in includes]
 else:cmd=[a.cxx,'-std=c++14','-O2','-ffp-contract=off',str(cpp),'-o',str(exe)]+['-I'+str(p) for p in includes]
 with (out/'compile.log').open('wb') as f:subprocess.run(cmd,cwd=str(out),stdout=f,stderr=subprocess.STDOUT,check=True)
 payload=str(len(cases))+'\n'+'\n'.join(' '.join(format(v,'.17g') for v in [c['Cf'],c['dt']]+c['U']+c['acc']) for c in cases)+'\n'
 r=subprocess.run([str(exe)],input=payload.encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True);got=np.loadtxt(io.StringIO(r.stdout.decode())).reshape(-1,2);results=[]
 for c,u in zip(cases,got):
  with localcontext() as context:
   context.prec=70;cf=Decimal.from_float(c['Cf']);dt=Decimal.from_float(c['dt']);b=[Decimal.from_float(v)+dt*Decimal.from_float(x) for v,x in zip(c['U'],c['acc'])];norm=(b[0]**2+b[1]**2).sqrt();den=1+(1+4*dt*cf*norm).sqrt();exact=np.array([float(2*x/den) for x in b])
  rhs=np.array(c['U'])+c['dt']*np.array(c['acc']);residual=u+c['dt']*c['Cf']*np.linalg.norm(u)*u-rhs
  error=float(np.linalg.norm(u-exact)/max(np.linalg.norm(exact),1e-12));res=float(np.linalg.norm(residual)/max(np.linalg.norm(rhs),1e-12))
  results.append(dict(name=c['name'],host_velocity=u.tolist(),decimal_velocity=exact.tolist(),relative_velocity_error=error,relative_equation_residual=res,passed=error<=1e-11 and res<=1e-11))
 paths=[fixture,cpp,src/'pypims/lib/include/operators/sgs_numerics.h',exe]
 report=dict(passed=all(x['passed'] for x in results),precision=70,command=cmd,hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},results=results)
 (out/'results.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
 if not report['passed']:raise SystemExit(1)

if __name__=='__main__':main()
