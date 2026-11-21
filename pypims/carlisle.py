"""Verified frozen-input Carlisle runs on explicitly selected backends.
使用已核验冻结输入，在显式选择的后端运行 Carlisle。
"""
import csv
import hashlib
import json
import math
from pathlib import Path
import shutil
import time


def digest(path):
    """Stream a file hash. / 流式计算文件哈希。"""
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def mass_budget(case, duration):
    """Check the actual ledger, including initial storage and every source.
    核查实际账本，包含初始储水及全部源汇。
    """
    totals = {k: 0. for k in ('boundary_in_m3','boundary_out_m3','rain_m3',
                             'infiltration_m3','sewer_m3','clipping_m3')}
    minimum = math.inf
    first = last = None
    with (Path(case)/'output/mass_balance.csv').open() as stream:
        for row in csv.DictReader(stream):
            if not all(math.isfinite(float(v)) for v in row.values()):
                raise RuntimeError('Nonfinite mass ledger / 质量账本包含非有限数')
            if first is None:
                first = row
            last = row
            for k in totals:
                totals[k] += float(row[k])
            minimum = min(minimum, float(row['min_h_after_advection_m']))
            if int(float(row['cells_negative_volume'])):
                raise RuntimeError('Negative-volume cells / 存在负体积单元')
    if last is None or float(last['time_s']) != duration:
        raise RuntimeError('Incomplete event ledger / 事件账本未达到结束时刻')
    initial = float(first['volume_m3']) - (totals.get('_unused',0))
    # The first row records an update; recover initial volume from its own ledger.
    # 首行记录一次更新，用该行收支恢复初始储水。
    net = (float(first['boundary_in_m3'])-float(first['boundary_out_m3'])+
           float(first['rain_m3'])-float(first['infiltration_m3'])-
           float(first['sewer_m3'])+float(first['clipping_m3']))
    initial -= net + float(first['cumulative_balance_residual_m3'])
    scale = max(initial + totals['boundary_in_m3'] + totals['rain_m3'], 1.)
    residual = abs(float(last['cumulative_balance_residual_m3']))/scale
    result = dict(time_s=float(last['time_s']), volume_initial_m3=initial,
                  volume_m3=float(last['volume_m3']), relative_mass_residual=residual,
                  minimum_depth_m=minimum, actual_sources=totals,
                  mass_residual_m3=float(last['cumulative_balance_residual_m3']))
    result['passed'] = residual <= 1e-4 and minimum >= -1e-12 and totals['clipping_m3'] == 0
    if not result['passed']:
        raise RuntimeError('Mass acceptance failed: '+json.dumps(result))
    return result


def run_case(bundle, manifest_path, resolution, case_dir, backend='cpu', threads=None,
             devices=None, duration=245700, prepare_only=False):
    """Import immutable inputs and create one reproducible run.
    导入不可变输入并新建一次可复现运行，不覆盖现有目录。
    """
    if backend not in ('cpu','gpu','mgpu') or resolution not in (25,50,100,200):
        raise ValueError('Invalid backend or Carlisle resolution')
    if duration not in (900,245700):
        raise ValueError('Use 900 s smoke or the frozen 245700 s event')
    if backend == 'cpu' and devices is not None:
        raise ValueError('CPU uses threads, not GPU devices')
    if backend != 'cpu' and threads is not None:
        raise ValueError('threads applies only to CPU')
    if threads is not None and (isinstance(threads,bool) or threads <= 0):
        raise ValueError('threads must be positive')
    if backend != 'cpu':
        devices = [0] if devices is None else devices
        if not devices or any(isinstance(x,bool) or x < 0 for x in devices) or len(set(devices)) != len(devices):
            raise ValueError('Devices must be unique nonnegative logical IDs')
        if backend == 'gpu' and len(devices) != 1:
            raise ValueError('Single GPU requires one device')
    bundle, manifest_path, case = map(lambda p: Path(p).resolve(),(bundle,manifest_path,case_dir))
    if case.exists():
        raise FileExistsError(case)
    index = case.parent/'results.json'
    rows = json.loads(index.read_text()) if index.exists() else []
    if any(r['dx']==resolution for r in rows):
        raise ValueError('Resolution already present; choose a new run root')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    entries = {r['path']:r['sha256'] for r in manifest['files']}
    if len(entries)!=len(manifest['files']):
        raise ValueError('Duplicate paths in the input manifest')
    source = bundle/('Coarse_%dm'%resolution)/'input'
    files = [p for p in sorted(source.rglob('*')) if p.is_file()]
    if not files:
        raise FileNotFoundError(source)
    # Missing files must fail even when the remaining files all match their hashes.
    # 即使剩余文件的哈希正确，清单中缺失的文件仍须在计算前拒绝。
    prefix=source.relative_to(bundle).as_posix()+'/'
    expected={name for name in entries if name.startswith(prefix)}
    if expected!={p.relative_to(bundle).as_posix() for p in files}:
        raise ValueError('Input manifest file set differs from the selected case')
    for p in files:
        if p.is_symlink() or entries.get(p.relative_to(bundle).as_posix()) != digest(p):
            raise ValueError('Input checksum/symlink error: '+str(p))
    cells = (source/'mesh/SGS_Cell_MinZ.dat').stat().st_size//4
    if not cells or (source/'mesh/SGS_Cell_Vol.dat').stat().st_size != cells*1000*4:
        raise ValueError('Carlisle requires the frozen 1000-level tables')
    from . import flood
    native = flood.backend_info(backend)
    if not prepare_only and not native['available']:
        raise RuntimeError(native['error'])
    case.mkdir(parents=True)
    shutil.copytree(str(source),str(case/'input'))
    (case/'output').mkdir()
    (case/'input/numerics.dat').write_text('0.0625 1e30\n')
    (case/'input/times_setup.dat').write_text('0\n%d\n900\n%d\n'%(duration,duration+900))
    (case/'input/audit_mass_balance.enabled').write_text('1\n')
    # Formal workflows retain unrounded states and the actual step sequence.
    # 正式工作流保留未舍入状态与实际时间步，便于严格复核。
    (case/'input/precise_output.enabled').write_text('1\n')
    (case/'input/timestep_log.enabled').write_text('1\n')
    if backend == 'gpu':
        (case/'input/device_setup.dat').write_text(str(devices[0])+'\n')
    if backend == 'mgpu':
        from .IO.partition import partition_case
        partition_case(case,len(devices),devices)
    record = dict(schema='pypims-carlisle-run-v1',status='prepared',backend=backend,
                  dx=resolution,case=str(case),threads=threads,devices=devices,
                  duration_s=duration,cfl=.0625,levels=1000,native=native,
                  source_manifest_sha256=digest(manifest_path),
                  actual_inputs={p.relative_to(case).as_posix():digest(p)
                                 for p in sorted((case/'input').rglob('*')) if p.is_file()})
    receipt = case/'provenance.json'
    receipt.write_text(json.dumps(record,indent=2)+'\n')
    if prepare_only:
        return record
    start = time.monotonic()
    try:
        rc = flood.run_cpu(str(case),threads) if backend=='cpu' else (flood.run if backend=='gpu' else flood.run_mgpus)(str(case))
        if rc:
            raise RuntimeError('Solver exit code: '+str(rc))
        budget = mass_budget(case,duration)
        record.update(status='completed',exit_code=rc,wall_seconds=time.monotonic()-start,budget=budget)
        summary = dict(dx=resolution,case=str(case),backend=backend,exit_code=0,
                       wall_seconds=record['wall_seconds'],**budget)
        summary.update(budget['actual_sources'])
        rows.append(summary)
        temporary=index.with_suffix('.json.tmp');temporary.write_text(json.dumps(rows,indent=2)+'\n');temporary.replace(index)
    except BaseException as error:
        record.update(status='failed',error=str(error),wall_seconds=time.monotonic()-start)
        raise
    finally:
        receipt.write_text(json.dumps(record,indent=2)+'\n')
    return record
