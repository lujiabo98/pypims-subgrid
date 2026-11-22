"""Independently explain the legacy missing endpoint from source dates and rasters.
从源日期与末帧栅格独立解释旧指标漏记终点，不修改旧表或生产观测筛选。
"""
import csv
import datetime
import hashlib
import json
import math
from pathlib import Path
import re


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(8*1024*1024),b''):h.update(block)
    return h.hexdigest()


def close(a,b):return abs(float(a)-float(b))<=1e-12+1e-12*abs(float(a))


def read_csv(path):
    with Path(path).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))


def write_csv(path,rows):
    with Path(path).open('x',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)


def physical_ns(text,origin):
    """This frozen EA dataset has whole-second ISO source times, not rounded floats.
    此冻结 EA 数据使用整数秒 ISO 源时刻，不使用舍入后的浮点时间戳。
    """
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}',text):
        raise ValueError('The independent reference expects the frozen whole-second ISO timestamps')
    delta=datetime.datetime.fromisoformat(text)-origin
    return (delta.days*86400+delta.seconds)*1_000_000_000+delta.microseconds*1000


def ascii_cell(path,x,y):
    """Read one physical cell directly, without using the production raster helper.
    直接读取一个物理位置的栅格单元，不调用生产栅格读取函数。
    """
    with Path(path).open() as f:
        h={}
        for _ in range(6):
            k,v=f.readline().split();h[k.lower()]=float(v)
        dx=h['cellsize'];column=math.floor((x-h['xllcorner'])/dx)
        row=math.floor((h['yllcorner']+h['nrows']*dx-y)/dx)
        if not (0<=row<int(h['nrows']) and 0<=column<int(h['ncols'])):raise ValueError('Reference station outside raster')
        for _ in range(row+1):line=f.readline()
        value=float(line.split()[column])
    if not math.isfinite(value) or value==h['nodata_value']:raise ValueError('Invalid endpoint cell')
    return value,dict(path=str(path),sha256=digest(path),row=row,column=column,cellsize=dx,value=value)


def build_reference(plan,candidate,out):
    """Keep all legacy files intact; create explicit common/full physical-time views.
    保持全部旧文件原样，另建共同时刻及完整物理时刻的显式对照视图。
    """
    out=Path(out);out.mkdir(parents=True,exist_ok=False)
    baseline=Path(plan['baseline_analysis']);candidate=Path(candidate)
    origin=datetime.datetime(2005,1,7);lower=900_000_000_000;upper=245_700_000_000_000
    offsets={'Sheepmount':6.934,'Botcherby Bridge':12.612,'Denton Holme':13.326}
    stations=read_csv(Path(plan['observations_directory'])/'stage_station_locations.csv')
    cases={int(r['dx']):Path(r['case']) for r in json.loads(Path(plan['runs_index']).read_text())}
    legacy=read_csv(baseline/'observation_hydrographs.csv');current=read_csv(candidate/'observation_hydrographs.csv')
    old_metrics=json.loads((baseline/'observation_metrics.json').read_text())
    new_metrics=json.loads((candidate/'observation_metrics.json').read_text())
    old_map={(r['station'],int(r['dx'])):r for r in old_metrics}
    new_map={(r['station'],int(r['dx'])):r for r in new_metrics}
    if set(old_map)!=set(new_map) or len(old_map)!=15:raise AssertionError('Expected three stations and five grid scales')
    source_hashes={str(p):digest(p) for p in [baseline/'observation_hydrographs.csv',baseline/'observation_metrics.json',
        candidate/'observation_hydrographs.csv',candidate/'observation_metrics.json',Path(plan['observations_directory'])/'stage_station_locations.csv']}
    corrected=[];groups=[];common_old=[];common_new=[];full_old=[];full_new=[]
    for station in stations:
        name=station['name'];source=Path(plan['observations_directory'])/(name.replace(' ','-')+'-level-15min-Qualified.csv')
        source_hashes[str(source)]=digest(source);qualified={};lookup={}
        for line,row in enumerate(read_csv(source),2):
            ns=physical_ns(row['dateTime'],origin)
            value=float(row['value']) if row['value'] else float('nan')
            if lower<=ns<=upper and row['quality']=='Good' and math.isfinite(value):
                if ns in qualified:raise AssertionError('Duplicate physical source observation')
                qualified[ns]=dict(source_line=line,source_datetime=row['dateTime'],raw_value=value,
                    observed_absolute_level_m=value+offsets[name],quality=row['quality'],qcode=row.get('qcode',''))
                # Exactly recognize two known float representations; no time tolerance or re-filtering.
                # 精确识别两种已知浮点表示；不增加时间容差，也不重新删选旧记录。
                for representation in (float(ns)/1_000_000_000.,float(ns)*1e-9):
                    if representation in lookup and lookup[representation]!=ns:raise AssertionError('Ambiguous historical time representation')
                    lookup[representation]=ns
        if upper not in qualified or len(qualified)!=273:raise AssertionError('Frozen inclusive source window is not 273 observations')
        for dx in (5,25,50,100,200):
            def physical_view(rows,legacy_times):
                view={}
                for row in rows:
                    if row['station']!=name or int(row['dx'])!=dx:continue
                    raw=float(row['time_s'])
                    if raw not in lookup:raise AssertionError('A reported timestamp does not identify a source record exactly')
                    ns=lookup[raw]
                    if not legacy_times and raw!=float(ns)/1_000_000_000.:raise AssertionError('New timestamp is not the exact source seconds')
                    if ns in view:raise AssertionError('Duplicate output observation key')
                    view[ns]=dict(station=name,dx=dx,physical_time_ns=ns,reported_time_s=row['time_s'],
                        observed_absolute_level_m=row['observed_absolute_level_m'],simulated_level_m=row['simulated_level_m'])
                return view
            a,b=physical_view(legacy,True),physical_view(current,False)
            missing=set(qualified)-set(a)
            if missing!={upper} or set(a)-set(qualified) or set(b)!=set(qualified):
                raise AssertionError('The only allowed legacy defect is the independently identified final source endpoint')
            if int(old_map[(name,dx)]['n'])!=len(a) or int(new_map[(name,dx)]['n'])!=len(b):
                raise AssertionError('Observation metric counts disagree with their own hydrographs')
            difference={field:0. for field in ('observed_absolute_level_m','simulated_level_m')}
            for ns in sorted(a):
                for field in difference:
                    if not close(a[ns][field],b[ns][field]):raise AssertionError('A common physical observation changed')
                    difference[field]=max(difference[field],abs(float(a[ns][field])-float(b[ns][field])))
                if not close(qualified[ns]['observed_absolute_level_m'],b[ns]['observed_absolute_level_m']):
                    raise AssertionError('Observed stage does not match its independent source row')
                common_old.append(a[ns]);common_new.append(b[ns]);full_old.append(a[ns]);full_new.append(b[ns])
            x,y=float(station['X']),float(station['Y'])
            field=Path(plan['hf_template'].format(time_s=245700)) if dx==5 else cases[dx]/'output/eta_245700.asc'
            level,cell=ascii_cell(field,x,y);cells=[cell]
            if dx==5:
                elevation,terrain=ascii_cell(plan['dem'],x,y);level+=elevation;cells.append(terrain)
            observed=qualified[upper]['observed_absolute_level_m'];error=level-observed
            if not close(level,b[upper]['simulated_level_m']) or not close(observed,b[upper]['observed_absolute_level_m']):
                raise AssertionError('Candidate final point differs from the independent endpoint/raster reference')
            endpoint=dict(station=name,dx=dx,physical_time_ns=upper,reported_time_s='245700.0',
                          observed_absolute_level_m=observed,simulated_level_m=level)
            full_old.append(endpoint);full_new.append(b[upper])
            old=old_map[(name,dx)];n=int(old['n']);expected=dict(old);expected.pop('tag',None)
            expected.update(n=n+1,rmse_stage_m=math.sqrt((n*old['rmse_stage_m']**2+error**2)/(n+1)),
                bias_sim_minus_obs_m=(n*old['bias_sim_minus_obs_m']+error)/(n+1),
                peak_sim_m=max(old['peak_sim_m'],level),peak_obs_m=max(old['peak_obs_m'],observed))
            common_errors=[float(a[ns]['simulated_level_m'])-float(a[ns]['observed_absolute_level_m']) for ns in sorted(a)]
            if not close(old['rmse_stage_m'],math.sqrt(math.fsum(e*e for e in common_errors)/n)) or not close(old['bias_sim_minus_obs_m'],math.fsum(common_errors)/n):
                raise AssertionError('Legacy aggregate is not reproduced from its unchanged common records')
            for key in ('n','rmse_stage_m','bias_sim_minus_obs_m','peak_sim_m','peak_obs_m','datum_offset_m'):
                if not close(expected[key],new_map[(name,dx)][key]):raise AssertionError('Endpoint-only corrected aggregate does not explain the new metrics')
            corrected.append(expected)
            groups.append(dict(station=name,dx=dx,old_n=n,correct_n=n+1,common_max_absolute_difference=difference,
                added_source=dict(path=str(source),sha256=source_hashes[str(source)],**qualified[upper]),
                endpoint_raster_cells=cells,endpoint_simulated_stage_m=level,endpoint_observed_stage_m=observed,
                endpoint_error_m=error,legacy_rmse_m=old['rmse_stage_m'],corrected_rmse_m=expected['rmse_stage_m'],
                legacy_bias_m=old['bias_sim_minus_obs_m'],corrected_bias_m=expected['bias_sim_minus_obs_m']))
    paths={}
    for name,rows in [('common-reference.csv',common_old),('common-candidate.csv',common_new),
                      ('corrected-full-reference.csv',full_old),('full-candidate.csv',full_new)]:
        path=out/name;write_csv(path,rows);paths[name]=dict(path=str(path),sha256=digest(path))
    path=out/'corrected-observation-metrics.json';path.write_text(json.dumps(corrected,indent=2)+'\n',encoding='utf-8')
    paths[path.name]=dict(path=str(path),sha256=digest(path))
    legacy_source=plan.get('legacy_observation_source')
    if legacy_source:
        if digest(legacy_source['path'])!=legacy_source['sha256']:raise AssertionError('Frozen legacy observation source changed')
        source_hashes[legacy_source['path']]=legacy_source['sha256']
    return dict(passed=True,scope='Observed-stage endpoint correction only; legacy files unchanged, no solver or physical input change',
        window_ns=[lower,upper],source_filter='quality == Good, finite value, inclusive integer source time',
        timestamp_matching='Exact source integer seconds or the historical float(ns)*1e-9 representation; no added time tolerance',
        formula=dict(mse='(n_old * RMSE_old**2 + endpoint_error**2) / (n_old+1)',
                     bias='(n_old * bias_old + endpoint_error) / (n_old+1)'),
        absolute_comparison_tolerance=1e-12,relative_comparison_tolerance=1e-12,
        source_sha256=source_hashes,groups=groups,files=paths,
        limitation='Legacy 272-point metrics remain historical. Corrected 273-point metrics use the originally intended complete physical window; this is not an improvement in the flood simulation.')
