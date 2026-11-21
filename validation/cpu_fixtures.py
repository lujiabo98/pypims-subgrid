"""Frozen v9 synthetic geometries shared by CPU acceptance.
CPU 验收沿用已冻结的 v9 合成几何和物理输入。
"""
import json
from pathlib import Path

def prepare(out,ordinary=False):
    import numpy as np
    from pypims import IO
    specs=[('no_sgs',1,'rigid',1.,0.,0.,1.,10.),('lake',2,'rigid',1.,0.,0.,10.,10.),('rain',2,'rigid',0.,0.,1e-4,100.,10.),('friction',2,'open',2.,2.,0.,100.,100.),('fall',2,'fall',1.,0.,0.,10.,10.),('stage',2,'stage',1.,0.,0.,10.,10.),('discharge',2,'discharge',0.,0.,0.,20.,10.),('step_lake',2,'rigid',1.,0.,0.,10.,10.),('half_valid',2,'rigid',.5,0.,0.,10.,10.)]
    specs.append(('discharge_step',2,'discharge',0.,0.,0.,20.,10.))
    specs.append(('head_step',2,'rigid',0.,0.,0.,1.,10.))
    specs.append(('head_step_rotated',2,'rigid',0.,0.,0.,1.,10.))
    specs.extend([('friction_half',2,'open',2.,2.,0.,100.,100.),('friction_quarter',2,'open',2.,2.,0.,100.,100.),('dry_dam',2,'rigid',0.,0.,0.,100.,10.),('rain_ramp',2,'rigid',0.,0.,1e-4,100.,10.)])
    cases=[]
    for name,ratio,bound,h,q,rain,T,dx in specs:
        if ordinary:
            if name not in ('lake','rain','friction','fall','stage','discharge','step_lake','dry_dam','rain_ramp'):continue
            ratio=1
        folder=out/name;folder.mkdir(parents=True)
        n=20 if name.startswith('friction') else 8
        fine=np.zeros((n*ratio,n*ratio),dtype=float)
        if name in ('step_lake','discharge_step'):fine[:,1::2]=.6
        if name=='half_valid':fine[:,::2]=-9999
        if name.startswith('head_step'):
            fine[1::2,:]=.6
            if name.endswith('rotated'):fine=np.rot90(fine)
        header=dict(ncols=n*ratio,nrows=n*ratio,xllcorner=0,yllcorner=0,cellsize=dx/ratio,NODATA_value=-9999)
        dem=folder/'fine.asc';IO.Raster(array=fine,header=header).write_asc(str(dem))
        obj=IO.InputHipims(str(dem),case_folder=str(folder),sgs_ratio=ratio)
        h0=h if name!='step_lake' else .7
        if ordinary and name=='step_lake':h0=1.-fine
        if name=='dry_dam':
            h0=np.zeros((n,n));h0[:,:n//2]=1.
        if name.startswith('head_step'):
            # eta_left=.61 > eta_right=.59 across an identical step section.
            # Mean wet depth A/W falls when the high bench first becomes wet.
            h0=np.full((n,n),.295);h0[:,:n//2]=.31
            if name.endswith('rotated'):h0=np.rot90(h0)
        obj.set_initial_condition('h0',h0);obj.set_initial_condition('hU0x',q);obj.set_initial_condition('hU0y',0.)
        if bound=='stage':obj.set_boundary_condition(boundary_list=[dict(type='open',h=np.array([[0.,h],[T,h]]))])
        elif bound=='discharge':
            obj.set_boundary_condition(boundary_list=[dict(type='open',polyPoints=np.array([[0.,dx],[dx,(n-1)*dx]]),hU=np.array([[0.,1.],[T,1.]]))],outline_boundary='rigid')
        else:obj.set_boundary_condition(outline_boundary=bound)
        obj.set_grid_parameter(manning=.055 if name.startswith('friction') else 0.)
        obj.set_rainfall(rain_source=np.array([[0.,rain],[T,rain]]))
        if name=='rain_ramp':obj.set_rainfall(rain_source=np.array([[0.,0.],[37.,2e-4],[T,0.]]))
        obj.set_gauges_position(np.array([[n*dx/2+dx/2,n*dx/2+dx/2]]))
        obj.set_runtime([0,T,T/10,T*2]);obj.set_device_no(0);obj.write_input_files()
        (folder/'input/audit_mass_balance.enabled').write_text('1\n')
        if name.startswith('friction'):
            maxdt={'friction':1.,'friction_half':.5,'friction_quarter':.25}[name]
            (folder/'input/numerics.dat').write_text('0.5 '+str(maxdt)+'\n')
        cases.append(dict(name=name,folder=str(folder),ratio=ratio,n=n,dx=dx,T=T,h0=h,q0=q,rain=rain))
    (out/'cases.json').write_text(json.dumps(cases,indent=2),encoding='utf-8')
    return cases
