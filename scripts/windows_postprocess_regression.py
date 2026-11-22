"""Regress installed Carlisle postprocessing and recovered research states.
核验已安装的 Carlisle 后处理，并复算恢复后的研究状态；不运行洪水求解器。
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(8*1024*1024),b''):h.update(chunk)
    return h.hexdigest()


def save(path,value):
    Path(path).write_text(json.dumps(value,indent=2,ensure_ascii=True)+'\n',encoding='utf-8')


def installed_environment(plan,source,bootstrap):
    """Use a test-scoped DLL/bootstrap directory, never a global environment edit.
    使用测试专用 DLL 与启动目录，不修改全局环境。
    """
    prefix=Path(plan['prefix']).resolve();system=Path(os.environ['SystemRoot'])
    installed=Path(plan['installed']).resolve()
    if not (prefix/'python.exe').is_file() or not installed.is_dir():
        raise FileNotFoundError('Prepare the isolated interpreter and installed wheel directory first')
    bootstrap.mkdir(parents=True,exist_ok=False)
    (bootstrap/'sitecustomize.py').write_text(
        "import os,sys\n_dll_cookie=os.add_dll_directory(os.path.join(sys.prefix,'Library','bin'))\n",
        encoding='utf-8')
    env=dict(os.environ)
    env['PATH']=';'.join(map(str,[prefix/'Library/bin',prefix,prefix/'Scripts',system/'System32',system]))
    env.update(CONDA_PREFIX=str(prefix),GDAL_DATA=str(prefix/'Library/share/gdal'),
        PROJ_LIB=str(prefix/'Library/share/proj'),MPLBACKEND='Agg',OPENBLAS_NUM_THREADS='1',
        PYTHONNOUSERSITE='1',PYTHONUTF8='1')
    for name in ('PYTHONHOME','GDAL_DRIVER_PATH'):env.pop(name,None)
    env['PYTHONPATH']=';'.join(map(str,[bootstrap,installed,source/'validation']))
    return env


def prerequisite_checks(plan):
    for item in plan.get('prerequisites',[]):
        record=json.loads(Path(item['path']).read_text(encoding='utf-8'))
        if item['kind']=='full_events':
            if record.get('passed') is not True or record.get('status')!='full_events_passed':
                raise RuntimeError('Full-event prerequisite failed or is incomplete: '+item['path'])
        elif item['kind']=='archive':
            if record.get('status')!='archive_verified' or not all(e.get('verified') for e in record['entries']):
                raise RuntimeError('Archive prerequisite is incomplete: '+item['path'])
        else:raise ValueError('Unknown prerequisite kind')


def worker(plan):
    import numpy as np
    import pandas as pd
    from pypims import flood
    from pypims import postprocess
    from run_carlisle_ngpu import evaluate as compare_states

    prerequisite_checks(plan)
    out=Path(plan['output']).resolve();out.mkdir(parents=True,exist_ok=False)
    installed=Path(plan['installed']).resolve();module=Path(postprocess.__file__).resolve()
    if installed not in module.parents or digest(module)!=plan['expected_postprocess_sha256']:
        raise RuntimeError('The installed postprocessor differs from the frozen candidate')
    report=dict(passed=False,status='running',scope='Postprocess and archive recovery; no solver run',
        python=sys.version,numpy=np.__version__,pandas=pd.__version__,postprocess_path=str(module),
        postprocess_sha256=digest(module),native={b:flood.backend_info(b) for b in ('cpu','cuda')},steps=[],comparisons=[])
    def checkpoint():save(out/'postprocess-regression.json',report)
    checkpoint()

    def hashed(path,**extra):
        path=Path(path).resolve()
        if not path.is_file():raise FileNotFoundError(path)
        return dict(path=str(path),sha256=digest(path),bytes=path.stat().st_size,**extra)

    def command(args,name):
        started=time.monotonic()
        with (out/(name+'.log')).open('wb') as log:
            result=subprocess.run([sys.executable]+list(map(str,args)),cwd=str(out),
                stdout=log,stderr=subprocess.STDOUT,timeout=plan.get('postprocess_timeout_s',14400))
        report['steps'].append(dict(name=name,exit_code=result.returncode,wall_seconds=time.monotonic()-started));checkpoint()
        if result.returncode:raise RuntimeError('Installed postprocessing failed; see '+name+'.log')

    def table(path):
        path=Path(path)
        return pd.DataFrame(json.loads(path.read_text(encoding='utf-8'))) if path.suffix=='.json' else pd.read_csv(path)

    def compare_tables(reference,candidate,keys,fields,exact_fields=()):
        x,y=table(reference),table(candidate)
        if x.duplicated(keys).any() or y.duplicated(keys).any():raise AssertionError('Duplicate regression keys')
        x=x.set_index(keys).sort_index();y=y.set_index(keys).sort_index()
        if not x.index.equals(y.index):raise AssertionError('Regression key coverage differs: '+str(candidate))
        result=dict(reference=str(reference),candidate=str(candidate),rows=len(x),fields={})
        for name in fields:
            a=x[name].to_numpy(dtype=float);b=y[name].to_numpy(dtype=float)
            if not np.isfinite(a).all() or not np.isfinite(b).all():raise AssertionError('Nonfinite numeric table')
            difference=np.abs(a-b)
            allowed=0. if name in exact_fields else 1e-12+1e-12*np.abs(a)
            passed=bool(np.all(difference<=allowed))
            result['fields'][name]=dict(max_absolute_error=float(difference.max(initial=0)),
                max_normalized_error=float(np.max(difference/(1+np.abs(a)),initial=0)),exact_required=name in exact_fields,passed=passed)
        result['passed']=all(v['passed'] for v in result['fields'].values())
        report['comparisons'].append(result);checkpoint()
        if not result['passed']:raise AssertionError('Same-input postprocessing regression failed: '+str(candidate))

    try:
        # The accepted canonical event is immutable; package/native acceptance is separate.
        # 已验收 canonical 事件作为不可变后处理参照；包和原生数值验收另行执行。
        baseline=Path(plan['baseline_analysis']).resolve()
        if digest(baseline/'summary.csv')!=plan['expected_baseline_summary_sha256']:
            raise ValueError('The accepted canonical summary checksum differs')
        index=Path(plan['runs_index']).resolve();run_rows=json.loads(index.read_text(encoding='utf-8'))
        if sorted(r['dx'] for r in run_rows)!=[25,50,100,200]:raise ValueError('Four complete resolutions are required')
        if any(r['exit_code'] or r['time_s']!=245700 for r in run_rows):raise ValueError('Incomplete canonical event')
        times=list(range(0,245701,900))
        references=dict(dem=hashed(plan['dem']),points=hashed(plan['points']),
            hf_frames=[hashed(plan['hf_template'].format(time_s=t),time_s=t) for t in times])
        save(out/'reference-manifest.json',references)
        stations=Path(plan['observations_directory'])
        observation=dict(stations=hashed(stations/'stage_station_locations.csv'),
            series={name:hashed(stations/(name.replace(' ','-')+'-level-15min-Qualified.csv'))
                    for name in ('Sheepmount','Botcherby Bridge','Denton Holme')},
            time_zero='2005-01-07 00:00:00',
            datum_offsets_m={'Sheepmount':6.934,'Botcherby Bridge':12.612,'Denton Holme':13.326})
        save(out/'observations-manifest.json',observation)
        source_files=[hashed(index)]
        for row in run_rows:
            case=Path(row['case'])
            source_files.extend(hashed(case/'output'/('h_0.asc' if t==0 else 'eta_%d.asc'%t)) for t in times)
        baseline_names=['summary.csv','maximum_metrics.json','dynamic_metrics.csv','point_hydrographs.csv',
            'point_peaks.csv','observation_metrics.json','observation_hydrographs.csv','maxima.npz']
        baseline_files=[hashed(baseline/name) for name in baseline_names]
        save(out/'source-manifest.json',dict(source_files=source_files,baseline_files=baseline_files,
            references=references,observations=observation))
        report['postprocess_contract']=dict(absolute_table_tolerance=1e-12,relative_table_tolerance=1e-12,
            exact_fields=['time_s','peak_time_s','n','cells'],
            explanation='Same saved-raster arithmetic/serialization check only; not a relaxation of native state tolerances. Saved-raster rounding cannot recover unsaved trajectory information.',
            explanation_zh='仅核对同一保存栅格的算术与序列化；不放宽原生状态容差。栅格输出舍入不能恢复未保存的轨迹信息。',
            native_depth_eta_max_m=1e-6,native_depth_rmse_m=1e-7,native_momentum_abs=1e-6,
            native_momentum_rel=1e-8,native_source_relative=1e-8,native_mass_relative=1e-4)
        checkpoint();print('HASHED_REFERENCE_MANIFESTS_READY',flush=True)
        for mode in ('without-observations','with-observations'):
            args=['-m','pypims.cli','carlisle','postprocess','--runs-index',index,
                  '--reference-manifest',out/'reference-manifest.json','--output',out/mode,'--language','both']
            if plan.get('font_zh'):args+=['--font-zh',plan['font_zh']]
            if mode=='with-observations':args+=['--observations-manifest',out/'observations-manifest.json']
            command(args,mode)
            folder=out/mode;protocol=json.loads((folder/'evaluation_protocol.json').read_text())
            figures={family+'.'+lang+'.png' for family in ('maximum_depth','depth_error','wet_extent','hydrographs') for lang in ('en','zh-CN')}
            if not protocol['passed'] or figures!={p.name for p in folder.glob('*.png')}:raise AssertionError('Incomplete bilingual figures')
            for name in figures:
                if digest(folder/name)!=protocol['figure_sha256'][name]:raise AssertionError('Figure provenance differs')
            if mode=='without-observations':
                if not protocol['observations'].startswith('skipped') or (folder/'observation_metrics.json').exists():
                    raise AssertionError('Missing observations were not explicitly skipped')
            else:
                obs=table(folder/'observation_metrics.json')
                if len(obs)!=15 or obs.groupby('station').dx.nunique().tolist()!=[5,5,5]:raise AssertionError('Observed station/grid coverage differs')
        first,second=out/'without-observations',out/'with-observations'
        for name in ('maximum_metrics.json','dynamic_metrics.csv','point_hydrographs.csv','point_peaks.csv','summary.csv'):
            if (first/name).read_bytes()!=(second/name).read_bytes():raise AssertionError('Observation option changed HF-reference data')
        contract=[
            ('maximum_metrics.json',['dx'],['rmse_all_m','rmse_union_m','rmse_hf_wet_m','bias_sg_minus_hf_m','csi','cells'],['cells']),
            ('dynamic_metrics.csv',['dx','time_s'],['rmse_all_m','rmse_union_m','rmse_hf_wet_m','bias_sg_minus_hf_m','csi','cells','hf_volume_common_m3','sg_reconstructed_volume_common_m3'],['cells']),
            ('point_hydrographs.csv',['dx','point','time_s'],['depth_m'],[]),
            ('point_peaks.csv',['dx','point'],['peak_depth_m','peak_time_s'],['peak_time_s'])]
        for name,keys,fields,exact in contract:compare_tables(baseline/name,second/name,keys,fields,exact)
        # The historical pandas conversion excluded a legal endpoint. Preserve the old table,
        # prove common records unchanged, then add the independently derived endpoint only.
        # 历史 pandas 转换漏掉合法终点：保留旧表，先证明共同记录未变，再仅补入独立推导的终点。
        from observation_endpoint_reference import build_reference
        correction=build_reference(plan,second,out/'observation-reference')
        save(out/'legacy_endpoint_correction.json',correction)
        report['legacy_endpoint_correction']=dict(path='legacy_endpoint_correction.json',
            sha256=digest(out/'legacy_endpoint_correction.json'))
        files=correction['files'];keys=['station','dx','physical_time_ns']
        fields=['observed_absolute_level_m','simulated_level_m']
        compare_tables(files['common-reference.csv']['path'],files['common-candidate.csv']['path'],keys,fields)
        compare_tables(files['corrected-full-reference.csv']['path'],files['full-candidate.csv']['path'],keys,fields)
        compare_tables(files['corrected-observation-metrics.json']['path'],second/'observation_metrics.json',
            ['station','dx'],['n','rmse_stage_m','bias_sim_minus_obs_m','peak_sim_m','peak_obs_m','datum_offset_m'],['n'])
        summary_fields=['rmse_all_m','rmse_union_m','bias_sg_minus_hf_m','csi','mean_dynamic_rmse_union_m','mean_dynamic_csi']
        compare_tables(baseline/'summary.csv',second/'summary.csv',['dx'],summary_fields)
        with np.load(str(baseline/'maxima.npz')) as a,np.load(str(second/'maxima.npz')) as b:
            for dx in (5,25,50,100,200):
                old='HF' if dx==5 else plan['event_label']+'_'+str(dx);new='HF' if dx==5 else 'SG_'+str(dx)
                x,y=a[old],b[new]
                if not np.array_equal(np.isfinite(x),np.isfinite(y)):raise AssertionError('Maximum-map coverage differs')
                mask=np.isfinite(x);d=np.abs(x[mask]-y[mask])
                result=dict(kind='maximum-array',resolution_m=dx,max_absolute_error=float(d.max(initial=0)),
                            passed=bool(np.all(d<=1e-12+1e-12*np.abs(x[mask]))))
                report['comparisons'].append(result);checkpoint()
                if not result['passed']:raise AssertionError('Maximum raster reconstruction changed')
        all_references=[references['dem'],references['points']]+references['hf_frames']+[observation['stations']]+list(observation['series'].values())
        if any(digest(row['path'])!=row['sha256'] for row in source_files+baseline_files+all_references):
            raise RuntimeError('Immutable postprocessing source changed during evaluation')

        # Recovery must also reproduce unrounded state, station and budget metrics.
        # 恢复检查还须复现未舍入状态、测站及收支指标。
        recovery=plan['recovery'];status_path=Path(recovery['status']);status=json.loads(status_path.read_text())
        if status.get('status')!='archive_verified':raise RuntimeError('Archive verification is incomplete')
        matches=[e for e in status['entries'] if e['id']==recovery['entry'] and e.get('verified')]
        if len(matches)!=1:raise ValueError('Missing verified archive entry')
        entry=matches[0];origin=Path(entry['source']);restored=Path(recovery['restored_case'])
        manifest=Path(recovery['archive_root'])/'manifests'/(recovery['entry']+'.jsonl')
        if digest(manifest)!=entry['manifest_sha256']:raise ValueError('Archive manifest checksum differs')
        rows=[json.loads(line) for line in manifest.read_text().splitlines()]
        if len(rows)!=entry['files']:raise ValueError('Archive entry count differs')
        restored_hashes={}
        for row in rows:
            path=Path(row['path'])
            if path.is_absolute() or '..' in path.parts:raise ValueError('Unsafe archive path')
            if digest(restored/path)!=row['sha256']:raise ValueError('Restored content checksum differs: '+str(path))
            restored_hashes[str(path)]=row['sha256']
        result=compare_states(origin,restored,1e-4)
        result.update(archive_entry=recovery['entry'],archive_status_sha256=digest(status_path),
            archive_manifest_sha256=digest(manifest),restored_files=len(restored_hashes))
        save(out/'archive-recovery-metrics.json',result)
        if not result['passed'] or any(result['max_field_difference']) or result['depth_rmse_m']!=0.:
            raise AssertionError('Restored state metrics do not reproduce the original exactly')
        report.update(passed=True,status='postprocess_and_recovery_passed',archive_recovery='archive-recovery-metrics.json')
    except BaseException as error:
        report.update(passed=False,status='failed',error=repr(error));raise
    finally:checkpoint()
    print(json.dumps(dict(passed=report['passed'],status=report['status'],output=str(out))))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--plan',type=Path,required=True);p.add_argument('--worker',action='store_true')
    a=p.parse_args();plan=json.loads(a.plan.read_text(encoding='utf-8'))
    if a.worker:return worker(plan)
    prerequisite_checks(plan)
    out=Path(plan['output']).resolve()
    if out.exists():raise FileExistsError(out)
    source=Path(__file__).resolve().parents[1]
    env=installed_environment(plan,source,out.with_name(out.name+'-bootstrap'))
    out.parent.mkdir(parents=True,exist_ok=True)
    log=out.with_name(out.name+'-launcher.log')
    with log.open('xb') as stream:
        subprocess.run([str(Path(plan['prefix'])/'python.exe'),str(Path(__file__).resolve()),
                        '--plan',str(a.plan.resolve()),'--worker'],cwd=str(out.parent),env=env,
                       stdout=stream,stderr=subprocess.STDOUT,check=True,timeout=plan.get('total_timeout_s',43200))


if __name__=='__main__':main()
