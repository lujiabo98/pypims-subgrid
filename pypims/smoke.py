"""A self-contained closed-basin test with the actual mass ledger.
独立闭域试验，使用实际质量账本检验普通网格和 SGS。
"""
import json
from pathlib import Path
import numpy as np
from . import IO, flood
from .carlisle import mass_budget


def run(case_dir,backend='cpu',threads=None,devices=None,ratio=2):
    if ratio not in (1,2) or backend not in ('cpu','gpu','mgpu'):
        raise ValueError('Invalid smoke configuration')
    if backend=='cpu' and devices is not None or backend!='cpu' and threads is not None:
        raise ValueError('Use CPU threads or GPU devices, not both')
    devices=[0] if devices is None else devices
    if not devices or any(x<0 for x in devices) or len(set(devices))!=len(devices):
        raise ValueError('Invalid logical devices')
    if backend=='gpu' and len(devices)!=1:
        raise ValueError('Single GPU needs exactly one logical device')
    root=Path(case_dir).resolve();root.mkdir(parents=True,exist_ok=False)
    fine=root/'fine.asc';header=dict(ncols=16,nrows=16,xllcorner=0,yllcorner=0,cellsize=5,NODATA_value=-9999)
    IO.Raster(array=np.zeros((16,16)),header=header).write_asc(str(fine))
    model=IO.InputHipims(str(fine),case_folder=str(root),num_of_sections=1,sgs_ratio=ratio,sgs_num_levels=1000)
    model.set_numerics(cfl=.5);model.set_boundary_condition(outline_boundary='rigid')
    model.set_grid_parameter(manning=.055)
    model.set_rainfall(rain_source=np.array([[0.,1e-4],[100.,1e-4]]))
    model.set_runtime([0,100,10,200]);model.set_gauges_position(np.array([[35.,35.]]))
    model.set_device_no(devices[:1]);model.write_input_files()
    (root/'input/audit_mass_balance.enabled').write_text('1\n')
    (root/'input/precise_output.enabled').write_text('1\n')
    (root/'input/timestep_log.enabled').write_text('1\n')
    if backend=='mgpu':
        from .IO.partition import partition_case
        partition_case(root,len(devices),devices)
    rc=flood.run_cpu(str(root),threads) if backend=='cpu' else (flood.run if backend=='gpu' else flood.run_mgpus)(str(root))
    if rc:
        raise RuntimeError('Solver failed')
    budget=mass_budget(root,100)
    depth=np.loadtxt(root/'output/h_100.asc',skiprows=6)
    error=float(np.max(np.abs(depth-.01)))
    passed=error<=1e-6 and budget['relative_mass_residual']<=1e-6
    result=dict(passed=passed,backend=backend,ratio=ratio,depth_max_error_m=error,budget=budget,native=flood.backend_info(backend))
    (root/'smoke.json').write_text(json.dumps(result,indent=2)+'\n')
    if not passed:
        raise RuntimeError('Synthetic acceptance failed: '+json.dumps(result))
    return result
