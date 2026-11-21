"""Exercise frozen ordinary/SGS fixtures, CPU threads and saved GPU references.
检查冻结普通/亚网格算例、CPU 线程一致性及保存的 GPU 参照。
"""
import argparse,csv,hashlib,json,os,shutil,subprocess,sys,time
from pathlib import Path
import numpy as np
from cpu_fixtures import prepare
from check_regressions import physical_oracle

def states(case):
    with (case/'output/state_index.csv').open() as f:rows=list(csv.DictReader(f))
    return [(float(r['time_s']),np.fromfile(str(case/'output'/r['file']),dtype='<f8').reshape(-1,4)) for r in rows]

def compare(reference,case,bitwise=False):
    a,b=states(reference),states(case);assert len(a)==len(b)
    maximum=rmse=momentum=0.;count=0;first_exceedance=None
    for (t,x),(u,y) in zip(a,b):
        assert t==u and x.shape==y.shape and np.isfinite(x).all() and np.isfinite(y).all()
        if bitwise:np.testing.assert_array_equal(x.view(np.uint64),y.view(np.uint64))
        d=np.abs(x-y);maximum=max(maximum,float(d[:,:2].max()));rmse+=float((d[:,0]**2).sum());count+=len(x)
        momentum=max(momentum,float((d[:,2:]/(1e-6+1e-8*np.abs(x[:,2:]))).max()))
        if first_exceedance is None:
            tolerance=np.full_like(x,1e-6);tolerance[:,2:]+=1e-8*np.abs(x[:,2:])
            bad=np.argwhere(d>tolerance)
            if len(bad):
                j,k=map(int,bad[0]);first_exceedance=dict(time_s=t,cell=j,component=['h','eta','hUx','hUy'][k],reference=float(x[j,k]),candidate=float(y[j,k]),absolute_error=float(d[j,k]),tolerance=float(tolerance[j,k]))
    if bitwise:assert (reference/'output/timestep_log.txt').read_bytes()==(case/'output/timestep_log.txt').read_bytes()
    result=dict(depth_eta_max_abs=maximum,depth_rmse=float(np.sqrt(rmse/count)),momentum_tolerance_ratio=momentum,bitwise_required=bitwise,first_exceedance=first_exceedance)
    result['passed']=maximum<=1e-6 and result['depth_rmse']<=1e-7 and momentum<=1
    return result

def budget(case):
    with (case/'output/mass_balance.csv').open() as f:rows=list(csv.DictReader(f))
    total={k:sum(float(r[k]) for r in rows) for k in ('boundary_in_m3','boundary_out_m3','rain_m3','infiltration_m3','sewer_m3','clipping_m3')}
    initial=float(rows[0]['volume_m3'])-total.get('unused',0)
    # Recover initial volume using the first complete balance row.
    # 使用首个完整收支记录恢复初始储水。
    first=rows[0];initial=float(first['volume_m3'])-float(first['boundary_in_m3'])+float(first['boundary_out_m3'])-float(first['rain_m3'])+float(first['infiltration_m3'])+float(first['sewer_m3'])-float(first['clipping_m3'])-float(first['cumulative_balance_residual_m3'])
    residual=abs(float(rows[-1]['cumulative_balance_residual_m3']))/max(1,initial+total['boundary_in_m3']+total['rain_m3'])
    minimum=min(float(r['min_h_after_advection_m']) for r in rows)
    return dict(relative_residual=residual,minimum_advected_depth=minimum,actual_sources=total,passed=residual<=1e-6 and minimum>=-1e-12)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output');p.add_argument('--run-case');p.add_argument('--threads',nargs='+',type=int,default=[1,2,3]);p.add_argument('--backend',choices=['cpu','gpu'],default='cpu');p.add_argument('--reference');p.add_argument('--ordinary',action='store_true');a=p.parse_args()
    if a.run_case:
        from pypims import flood
        print('BINARY',flood.backend_info('cpu' if getattr(a, 'backend', 'cpu') == 'cpu' else 'cuda')['path'],flush=True)
        if a.backend=='cpu':flood.run_cpu(a.run_case,num_threads=a.threads[0])
        else:flood.run(a.run_case)
        return
    out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=False)
    fixtures=out/'fixtures';fixtures.mkdir();cases=prepare(fixtures,ordinary=a.ordinary);results=[]
    from pypims import flood
    receipt=dict(binary=flood.backend_info('cpu' if getattr(a, 'backend', 'cpu') == 'cpu' else 'cuda')['path'],binary_sha256=hashlib.sha256(Path(flood.backend_info('cpu' if getattr(a, 'backend', 'cpu') == 'cpu' else 'cuda')['path']).read_bytes()).hexdigest(),backend=a.backend,python=sys.version,threads=a.threads)
    (out/'receipt.json').write_text(json.dumps(receipt,indent=2))
    for c in cases:
        template=Path(c['folder']);first=None
        for threads in (a.threads if a.backend=='cpu' else [1]):
            case=out/(c['name']+'-t'+str(threads));shutil.copytree(str(template/'input'),str(case/'input'));(case/'output').mkdir()
            (case/'input/precise_output.enabled').touch()
            if c['ratio']>1:(case/'input/audit_local.dat').write_text('1\n0 0\n'+'\n'.join(map(str,range(c['n']**2 if c['name']!='half_valid' else c['n']**2)))+'\n')
            start=time.monotonic();record=dict(name=c['name'],threads=threads,passed=False)
            with (case/'solver.log').open('wb') as log:
                child=subprocess.run([sys.executable,__file__,'--run-case',str(case),'--threads',str(threads),'--backend',a.backend],stdout=log,stderr=subprocess.STDOUT,timeout=180)
            record.update(exit_code=child.returncode,wall_seconds=time.monotonic()-start)
            if child.returncode==0:
                try:
                    record['budget']=budget(case);record['physics']=physical_oracle(c,case);record['passed']=record['budget']['passed'] and record['physics']['passed']
                    if first:
                        record['thread_comparison']=compare(first,case,True);record['passed'] &= record['thread_comparison']['passed']
                    else:first=case
                    if a.reference:
                        ref=Path(a.reference)/(c['name']+'-t1');record['reference_comparison']=compare(ref,case);record['passed'] &= record['reference_comparison']['passed']
                        if c['ratio']>1:
                            from check_multigpu import first_operator
                            t,x=first_operator(ref);u,y=first_operator(case);np.testing.assert_array_equal(t,u)
                            record['first_operator_normalized']=float(np.max(np.abs(x-y)/(1+np.abs(x))))
                            record['passed'] &= record['first_operator_normalized']<=1e-11
                        for key,value in record['budget']['actual_sources'].items():
                            rv=budget(ref)['actual_sources'][key];assert abs(value-rv)/max(abs(rv),1)<=1e-8
                except Exception as e:record['error']=repr(e);record['passed']=False
            else:record['error']=(case/'solver.log').read_text(errors='replace')[-2000:]
            results.append(record);(out/'results.json').write_text(json.dumps(results,indent=2));print(json.dumps(record),flush=True)
    if not all(r['passed'] for r in results):raise SystemExit(1)

if __name__=='__main__':main()
