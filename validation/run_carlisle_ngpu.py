"""Run frozen Carlisle single/N-GPU pairs on one allocated node and binary.
使用同一分配节点与二进制，运行冻结 Carlisle 单卡/N 卡对照。
"""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import numpy as np
from pypims import flood
from pypims.IO.partition import digest, partition_case, read_mesh


def evaluate(single, multi, mass_tolerance):
    """Stream field comparisons and budgets using the predeclared tolerances.
    按预先声明的容差逐帧比较场与质量账本。
    """
    with (single / 'output/state_index.csv').open() as stream:
        first = list(csv.DictReader(stream))
    with (multi / 'output/state_index.csv').open() as stream:
        second = list(csv.DictReader(stream))
    if first != second:
        raise AssertionError('Exact output manifests differ')
    maximum = np.zeros(4)
    squared, values, momentum_ratio = 0., 0, 0.
    frames = []
    for row in first:
        a = np.fromfile(str(single / 'output' / row['file']), dtype='<f8').reshape(-1, 4)
        b = np.fromfile(str(multi / 'output' / row['file']), dtype='<f8').reshape(-1, 4)
        if a.shape != b.shape or not np.isfinite(a).all() or not np.isfinite(b).all():
            raise AssertionError('Missing or non-finite output')
        difference = np.abs(a - b)
        maximum = np.maximum(maximum, difference.max(axis=0))
        squared += float(np.square(difference[:, 0]).sum())
        values += len(a)
        momentum_ratio = max(momentum_ratio, float(np.max(difference[:, 2:] / (1e-6 + 1e-8 * np.abs(a[:, 2:])))))
        frames.append(dict(time_s=float(row['time_s']), max_h_eta_difference_m=float(difference[:, :2].max()),
                           depth_rmse_m=float(np.sqrt(np.mean(difference[:, 0] ** 2)))))
    budgets = []
    for case in (single, multi):
        totals = {}
        minima, maximum_internal = float('inf'), 0.
        with (case / 'output/mass_balance.csv').open() as stream:
            for row in csv.DictReader(stream):
                for key in ('boundary_in_m3', 'boundary_out_m3', 'rain_m3', 'infiltration_m3', 'sewer_m3', 'clipping_m3'):
                    totals[key] = totals.get(key, 0.) + float(row[key])
                minima = min(minima, float(row['min_h_after_advection_m']))
                maximum_internal = max(maximum_internal, abs(float(row['internal_flux_residual_m3'])))
                if int(float(row['cells_negative_volume'])) or not all(np.isfinite(float(v)) for v in row.values()):
                    raise AssertionError('Negative or non-finite budget state')
        _, header = read_mesh(case / 'input/mesh/DEM.txt')
        initial = np.fromfile(str(case / 'output' / first[0]['file']), dtype='<f8').reshape(-1, 4)[:, 0].sum() * header['cellsize'] ** 2
        scale = max(float(initial) + totals['boundary_in_m3'] + totals['rain_m3'], 1.)
        residual = abs(float(row['cumulative_balance_residual_m3'])) / scale
        budgets.append(dict(totals=totals, volume_initial_m3=float(initial), volume_final_m3=float(row['volume_m3']),
                            relative_mass_residual=residual, min_depth_after_advection_m=minima,
                            max_step_internal_flux_residual_m3=maximum_internal,
                            steps=int(float(row['step'])) + 1))
    source_error = max(abs(budgets[0]['totals'][key] - budgets[1]['totals'][key]) / max(abs(budgets[0]['totals'][key]), 1.) for key in budgets[0]['totals'])
    station_results, station_checks = [], []
    for field, width in (('h', 1), ('eta', 1), ('hU', 2)):
        a = np.loadtxt(str(single / 'output' / (field + '_gauges.dat')), ndmin=2)
        b = np.loadtxt(str(multi / 'output' / (field + '_gauges.dat')), ndmin=2)
        if a.shape != b.shape or a.shape[1] != 1 + 18 * width:
            raise AssertionError('Expected exactly 18 stations and identical record counts')
        time_error = float(np.max(np.abs(a[:, 0] - b[:, 0])))
        field_error = float(np.max(np.abs(a[:, 1:] - b[:, 1:])))
        # Step-sampled records must match in time before comparing their values.
        # 按步采样的记录必须先核对时刻一致，再比较相应数值。
        allowed = 1e-6 + (1e-8 * np.abs(a[:, 1:]) if width == 2 else 0.)
        station_checks.append(dict(field=field, exact_times=bool(np.array_equal(a[:, 0], b[:, 0])),
                                   finite=bool(np.isfinite(a).all() and np.isfinite(b).all()),
                                   tolerance_ratio=float(np.max(np.abs(a[:, 1:] - b[:, 1:]) / allowed))))
        for component in range(18 * width):
            station, axis = divmod(component, width)
            column = 1 + component
            ia, ib = int(np.argmax(a[:, column])), int(np.argmax(b[:, column]))
            station_results.append(dict(field=field, station=station, component=axis, single_peak=float(a[ia, column]),
                                        multi_peak=float(b[ib, column]), single_peak_time_s=float(a[ia, 0]),
                                        multi_peak_time_s=float(b[ib, 0]), record_time_max_difference_s=time_error,
                                        max_field_difference=field_error))
    amax = np.fromfile(str(single / 'output/maximum_depth.bin'), dtype='<f8')
    bmax = np.fromfile(str(multi / 'output/maximum_depth.bin'), dtype='<f8')
    maximum_depth_error = float(np.max(np.abs(amax - bmax)))
    rmse = float(np.sqrt(squared / values))
    passed = (float(maximum[:2].max()) <= 1e-6 and rmse <= 1e-7 and momentum_ratio <= 1 and source_error <= 1e-8
              and maximum_depth_error <= 1e-6 and all(x['exact_times'] and x['finite'] and x['tolerance_ratio'] <= 1 for x in station_checks)
              and all(x['relative_mass_residual'] <= mass_tolerance and
              x['min_depth_after_advection_m'] >= -1e-12 for x in budgets))
    return dict(passed=passed, max_field_difference=maximum.tolist(), depth_rmse_m=rmse,
                max_depth_map_difference_m=maximum_depth_error, momentum_tolerance_ratio=momentum_ratio,
                actual_source_sink_relative_difference=source_error, mass_tolerance=mass_tolerance,
                budgets=budgets, frames=frames, station_checks=station_checks, stations=station_results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-bundle')
    parser.add_argument('--output')
    parser.add_argument('--duration', type=float, default=900.)
    parser.add_argument('--resolutions', nargs='+', type=int, default=[25, 50, 100, 200])
    parser.add_argument('--devices', nargs='+', type=int, default=[0, 1])
    parser.add_argument('--run-case')
    parser.add_argument('--multi', action='store_true')
    args = parser.parse_args()
    if args.run_case:
        rc = (flood.run_mgpus if args.multi else flood.run)(args.run_case)
        raise SystemExit(rc)
    if not os.environ.get('SLURM_JOB_ID'):
        raise RuntimeError('Submit this runner inside a single-node Slurm allocation')
    if args.duration not in (900., 3600., 245700.):
        raise ValueError('Use a predeclared short or full event duration')
    out, source = Path(args.output).resolve(), Path(args.input_bundle).resolve()
    out.mkdir(parents=True, exist_ok=False)
    manifest = json.loads((source / 'manifest.json').read_text())
    for row in manifest['files']:
        p = source / row['path']
        if p.stat().st_size != row['bytes'] or digest(p) != row['sha256']:
            raise ValueError('Frozen research input hash mismatch: ' + str(p))
    binary=flood.backend_info('cuda')['path']
    report = dict(binary=binary, binary_sha256=digest(binary), duration_s=args.duration,
                  node=os.environ.get('SLURM_JOB_NODELIST'), job=os.environ.get('SLURM_JOB_ID'),
                  visible_devices=os.environ.get('CUDA_VISIBLE_DEVICES'), devices=args.devices,
                  input_manifest_sha256=digest(source / 'manifest.json'), cfl=.0625, levels=1000, runs=[])
    for dx in args.resolutions:
        if dx not in (25, 50, 100, 200):
            raise ValueError('Unsupported frozen Carlisle resolution')
        pair = out / ('Coarse_' + str(dx) + 'm')
        single, multi = pair / 'single', pair / 'multi'
        for case in (single, multi):
            shutil.copytree(str(source / ('Coarse_' + str(dx) + 'm') / 'input'), str(case / 'input'))
            (case / 'output').mkdir()
            (case / 'input/device_setup.dat').write_text(str(args.devices[0]) + '\n')
            (case / 'input/numerics.dat').write_text('0.0625 1e30\n')
            (case / 'input/times_setup.dat').write_text('0 {:.17g} 900 3600\n'.format(args.duration))
            (case / 'input/audit_mass_balance.enabled').touch()
            (case / 'input/precise_output.enabled').touch()
        partition_case(multi, len(args.devices), args.devices)
        timing = {}
        for case, multi_flag in ((single, False), (multi, True)):
            command = [sys.executable, __file__, '--run-case', str(case)]
            if multi_flag:
                command.append('--multi')
            start = time.monotonic()
            with (case / 'solver.log').open('wb') as stream:
                result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT)
            timing[case.name] = time.monotonic() - start
            if result.returncode:
                raise RuntimeError('Carlisle run failed; see ' + str(case / 'solver.log'))
        comparison = evaluate(single, multi, 1e-4 if args.duration == 245700 else 1e-6)
        comparison.update(resolution_m=dx, wall_seconds=timing, speedup=timing['single'] / timing['multi'])
        (pair / 'comparison.json').write_text(json.dumps(comparison, indent=2))
        report['runs'].append(comparison)
        report['passed'] = all(r['passed'] for r in report['runs'])
        (out / 'results.json').write_text(json.dumps(report, indent=2))
        print(json.dumps(dict(resolution=dx, passed=comparison['passed'], maximum=comparison['max_field_difference'], rmse=comparison['depth_rmse_m'])), flush=True)
        if not comparison['passed']:
            raise RuntimeError('Frozen consistency tolerance failed; preserve evidence and locate the cause')


if __name__ == '__main__':
    main()
