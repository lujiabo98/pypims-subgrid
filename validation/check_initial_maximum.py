"""A draining basin must retain its initial depth in the native maximum map.
持续排水闭域的原生最大图必须包含初始水深；检验输出统计，不修改求解方程。
"""
import argparse
import json
from pathlib import Path
import numpy as np
from pypims import IO,flood
from pypims.carlisle import mass_budget


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--backends',nargs='+',choices=['cpu','gpu','mgpu'],default=['cpu','gpu','mgpu'])
    a=p.parse_args();a.output.mkdir(parents=True,exist_ok=False);rows=[]
    for ratio in (1,2):
        for backend in a.backends:
            case=a.output/(backend+'-'+str(ratio));case.mkdir()
            dem=case/'fine.asc';IO.Raster(array=np.zeros((16,16)),header=dict(ncols=16,nrows=16,xllcorner=0,yllcorner=0,cellsize=5,NODATA_value=-9999)).write_asc(str(dem))
            model=IO.InputHipims(str(dem),case_folder=str(case),sgs_ratio=ratio,sgs_num_levels=1000)
            model.set_initial_condition('h0',1.)
            model.set_boundary_condition(outline_boundary='rigid')
            # The inherited input convention uses negative values for extraction.
            # 继承的输入约定使用负值表示排水，实际账本应记录正的排出体积。
            model.set_grid_parameter(manning=.055,sewer_sink=-.1)
            model.set_rainfall(rain_source=np.array([[0.,0.],[1.,0.]]))
            model.set_runtime([0,1,.1,2]);model.set_device_no(0);model.write_input_files()
            (case/'input/precise_output.enabled').touch();(case/'input/audit_mass_balance.enabled').touch()
            if backend=='mgpu':
                from pypims.IO.partition import partition_case
                partition_case(case,1,[0])
            rc=flood.run_cpu(str(case),1) if backend=='cpu' else (flood.run if backend=='gpu' else flood.run_mgpus)(str(case))
            maximum=np.fromfile(case/'output/maximum_depth.bin',dtype='<f8')
            initial=np.fromfile(case/'output/state_0.bin',dtype='<f8').reshape(-1,4)[:,0]
            budget=mass_budget(case,1)
            if budget['actual_sources']['sewer_m3']<=0 or abs(budget['volume_m3']/budget['volume_initial_m3']-.9)>1e-12:
                raise RuntimeError('Invalid draining fixture: actual ledger does not show the prescribed extraction')
            difference=float(np.max(np.abs(maximum-initial)))
            rows.append(dict(backend=backend,ratio=ratio,native=flood.backend_info(backend),exit_code=rc,
                maximum_error_m=difference,initial_depth_m=float(initial[0]),minimum_reported_maximum_m=float(maximum.min()),
                budget=budget,passed=rc==0 and np.array_equal(initial,maximum) and budget['relative_mass_residual']<=1e-6))
            rows[-1]['passed']=bool(rows[-1]['passed'])
            (a.output/'results.json').write_text(json.dumps(dict(passed=all(r['passed'] for r in rows),runs=rows),indent=2)+'\n')
    if not all(r['passed'] for r in rows):raise SystemExit(1)


if __name__=='__main__':main()
