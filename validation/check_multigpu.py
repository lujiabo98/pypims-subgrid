"""Compare the shared single/N-GPU solver on allocated devices, without tuning.
在已分配设备上比较共用单卡与 N 卡求解流程，不调参。
"""
import argparse
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import numpy as np
from pypims import IO, flood
from pypims.IO.partition import partition_case, read_mesh


def states(case):
    with (case / 'output/state_index.csv').open() as stream:
        records = list(csv.DictReader(stream))
    return [(float(r['time_s']), np.fromfile(str(case / 'output' / r['file']), dtype='<f8').reshape(-1, 4)) for r in records]


def compare(single, multi):
    first, second = states(single), states(multi)
    if len(first) != len(second):
        raise AssertionError('Output frame counts differ')
    maximum, square, count, momentum_ratio = 0., 0., 0, 0.
    for (t, a), (u, b) in zip(first, second):
        if t != u or a.shape != b.shape:
            raise AssertionError('Output times or physical cell counts differ')
        if not np.isfinite(t) or not np.isfinite(a).all() or not np.isfinite(b).all():
            raise AssertionError('Non-finite state or output timestamp')
        d = np.abs(a - b)
        maximum = max(maximum, float(d[:, :2].max()))
        square += float((d[:, 0] ** 2).sum())
        count += len(a)
        momentum_ratio = max(momentum_ratio, float(np.max(d[:, 2:] / (1e-6 + 1e-8 * np.abs(a[:, 2:])))))
    rmse = np.sqrt(square / count)
    if maximum > 1e-6 or rmse > 1e-7 or momentum_ratio > 1:
        raise AssertionError('Single/N mismatch: ' + repr((maximum, rmse, momentum_ratio)))
    budgets = []
    for case in (single, multi):
        totals = {}
        with (case / 'output/mass_balance.csv').open() as stream:
            for row in csv.DictReader(stream):
                for key in ('boundary_in_m3', 'boundary_out_m3', 'rain_m3', 'infiltration_m3', 'sewer_m3', 'clipping_m3'):
                    totals[key] = totals.get(key, 0.) + float(row[key])
                if float(row['min_h_after_advection_m']) < -1e-12:
                    raise AssertionError('Unexplained negative depth')
        _, header = read_mesh(case / 'input/mesh/DEM.txt')
        initial = states(case)[0][1][:, 0].sum() * header['cellsize'] ** 2
        scale = max(initial + totals['boundary_in_m3'] + totals['rain_m3'], 1.)
        relative = abs(float(row['cumulative_balance_residual_m3'])) / scale
        if relative > 1e-6:
            raise AssertionError('Synthetic mass conservation failed: ' + str(relative))
        budgets.append(dict(totals=totals, relative_residual=relative))
    source_error = max(abs(budgets[0]['totals'][k] - budgets[1]['totals'][k]) / max(abs(budgets[0]['totals'][k]), 1.) for k in budgets[0]['totals'])
    if source_error > 1e-8:
        raise AssertionError('Actual source/sink volumes differ')
    # Exercise the public output reader against the ownership-assembled files.
    # 用公开输出接口读取所有权拼接后的文件，核验站点次序和栅格形状。
    plan = json.loads((multi / 'input/partition.json').read_text(encoding='utf-8'))
    output = IO.OutputHipims(case_folder=str(multi), num_of_sections=len(plan['partitions']))
    final_tag = 'h_' + format(second[-1][0], '.6g')
    actual_grid = output.read_grid_file(final_tag).array
    expected_grid = np.loadtxt(str(multi / 'output' / (final_tag + '.asc')), skiprows=6)
    np.testing.assert_array_equal(np.nan_to_num(actual_grid, nan=-9999), expected_grid)
    for field in ('h', 'eta', 'hU'):
        if not plan['gauge_global_cells']:
            continue
        positions, times, values = output.read_gauges_file(field)
        recorded = np.loadtxt(str(multi / 'output' / (field + '_gauges.dat')), ndmin=2)
        np.testing.assert_array_equal(times, recorded[:, 0])
        expected = recorded[:, 1:]
        if field == 'hU':
            expected = np.array([expected[:, 0::2], expected[:, 1::2]])
        np.testing.assert_array_equal(values, expected)
        assert len(positions) == len(plan['gauge_global_cells'])
    return dict(max_h_eta_difference_m=maximum, depth_rmse_m=float(rmse), momentum_tolerance_ratio=momentum_ratio,
                source_relative_difference=source_error, budgets=budgets, public_output_reader=True)


def first_operator(case, plan=None):
    """Read first positive-step local records into unique global cell order.
    将首个正时间步局部记录按唯一全局格编号拼接。
    """
    folders = [(case, None)] if plan is None else [(case / str(p['rank']), p) for p in plan['partitions']]
    result, time_dt = {}, None
    for folder, part in folders:
        ids = np.loadtxt(str(folder / 'output/local_cells.csv'), skiprows=1, delimiter=',', ndmin=2)[:, 1].astype(int)
        count = len(ids)
        with (folder / 'output/local_steps.bin').open('rb') as stream:
            record = np.frombuffer(stream.read(8 * (2 + 116 * count)), dtype='<f8')
        assert record[1] > 0
        if time_dt is None:
            time_dt = record[:2].copy()
        np.testing.assert_array_equal(record[:2], time_dt)
        for local_id, row in zip(ids, record[2:].reshape(count, 116)):
            global_id = local_id if part is None else part['global_ids'][local_id]
            if global_id in result:
                raise AssertionError('Duplicate operator record')
            result[global_id] = row.copy()
    return time_dt, np.array([result[j] for j in range(len(result))])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output')
    parser.add_argument('--run-case')
    parser.add_argument('--devices', nargs='+', type=int, default=[0, 1])
    args = parser.parse_args()
    if args.run_case:
        flood.run_mgpus(args.run_case)
        return
    out = Path(args.output).resolve()
    out.mkdir(parents=True, exist_ok=False)
    if len(set(args.devices)) != len(args.devices) or min(args.devices) < 0:
        raise ValueError('Specify distinct allocated logical devices')
    records = []
    for geometry, ratio in (('flat-rain', 2), ('dam-break', 2), ('limited-step', 2), ('ordinary-dam', 1),
                            ('narrow-channel', 2), ('disconnected', 2), ('source-sink', 2), ('heterogeneous-flow', 2)):
        case = out / geometry
        case.mkdir()
        fine = case / 'fine.asc'
        shape = (24, 20)
        dem = np.zeros(shape)
        if geometry == 'dam-break':
            dem[:, :8] = .1
            dem[:, 12:] = .2
        if geometry == 'narrow-channel':
            dem[:, :8] = -9999
            dem[:, 12:] = -9999
        if geometry == 'disconnected':
            dem[10:14] = -9999
        if geometry == 'heterogeneous-flow':
            random = np.random.RandomState(20261114)
            dem = random.uniform(-.2, .2, shape)
        IO.Raster(array=dem, header=dict(ncols=20, nrows=24, xllcorner=0, yllcorner=0,
                                       cellsize=5, NODATA_value=-9999)).write_asc(str(fine))
        single = case / 'single'
        model = IO.InputHipims(str(fine), case_folder=str(single), sgs_ratio=ratio, sgs_num_levels=101)
        model.set_boundary_condition(outline_boundary='rigid')
        model.set_device_no(args.devices[0])
        model.set_grid_parameter(manning=.055)
        model.set_numerics(.0625, .05)
        end = .005 if geometry == 'limited-step' else 5.
        if geometry == 'heterogeneous-flow':
            end = .25
            model.set_numerics(.0625, 1. / 256)
        model.set_runtime([0., end, end if end < 1 else 1., 100.])
        model.set_gauges_position(np.array([[25., 25.], [25., 85.], [75., 55.]]))
        if geometry == 'source-sink':
            model.set_grid_parameter(hydraulic_conductivity=2e-5, capillary_head=.15,
                                     water_content_diff=.2, sewer_sink=1e-5)
            model.set_initial_condition('h0', .1)
            model.set_rainfall(rain_source=np.array([[0., 0.], [1.3, 2e-4], [3.1, 1e-4], [5., 0.]]))
        elif geometry == 'heterogeneous-flow':
            model.set_initial_condition('h0', random.uniform(.03, .4, model.shape))
            model.set_initial_condition('hU0x', random.uniform(-.15, .15, model.shape))
            model.set_initial_condition('hU0y', random.uniform(-.15, .15, model.shape))
        elif geometry == 'flat-rain':
            model.set_rainfall(rain_source=np.array([[0., 1e-4], [5., 1e-4]]))
        else:
            initial = np.zeros(model.shape)
            initial[initial.shape[0] // 2:] = .8
            if geometry == 'limited-step':
                initial[:] = .001
                model.set_initial_condition('hU0y', 100.)
            model.set_initial_condition('h0', initial)
        model.write_input_files()
        (single / 'input/precise_output.enabled').touch()
        (single / 'input/audit_mass_balance.enabled').touch()
        if ratio > 1:
            cell_dem, cell_header = read_mesh(single / 'input/mesh/DEM.txt')
            count_cells = int(np.sum(cell_dem > cell_header['nodata_value']))
            (single / 'input/audit_local.dat').write_text('1\n0 0\n' + '\n'.join(map(str, range(count_cells))) + '\n')
        flood.run(str(single))
        count = len(args.devices)
        configurations = [(1, args.devices[:1], False, None), (count, args.devices, False, None),
                          (count, list(reversed(args.devices)), False, None), (count, args.devices, True, None)]
        if count == 2 and geometry in ('dam-break', 'narrow-channel', 'source-sink', 'heterogeneous-flow'):
            configurations += [(count, args.devices, False, [1]), (count, args.devices, False, [9])]
        for k, (count, devices, force_host, row_cuts) in enumerate(configurations):
            multi = case / ('multi_' + str(k))
            shutil.copytree(str(single / 'input'), str(multi / 'input'))
            (multi / 'input/device_setup.dat').write_text(str(devices[0]) + '\n')
            plan = partition_case(multi, count, devices, row_cuts=row_cuts)
            os.environ['PYPIMS_FORCE_HOST_TRANSFER'] = '1' if force_host else '0'
            start = time.monotonic()
            flood.run_mgpus(str(multi))
            result = compare(single, multi)
            if ratio > 1:
                t, reference = first_operator(single)
                u, actual = first_operator(multi, plan)
                np.testing.assert_array_equal(t, u)
                if not np.isfinite(reference).all() or not np.isfinite(actual).all():
                    raise AssertionError('Non-finite same-state operator record')
                normalized = float(np.max(np.abs(reference - actual) / (1 + np.abs(reference))))
                if normalized > 1e-11:
                    raise AssertionError('Same-state operator differs: ' + str(normalized))
                result['first_positive_operator_normalized_difference'] = normalized
                anti = 0.
                for a, i, fa, b, j, fb in plan['interfaces']:
                    ga, gb = plan['partitions'][a]['global_ids'][i], plan['partitions'][b]['global_ids'][j]
                    for offset in (9, 10):
                        qa, qb = actual[ga, 20 + fa * 24 + offset], actual[gb, 20 + fb * 24 + offset]
                        anti = max(anti, abs(qa + qb) / (1 + max(abs(qa), abs(qb))))
                if anti > 1e-12:
                    raise AssertionError('Shared-face mass flux is not antisymmetric')
                result['shared_mass_antisymmetry_normalized'] = anti
                if geometry == 'heterogeneous-flow':
                    # A stricter targeted regression for C4's directional/packet rounding.
                    # C4 方向及通信包舍入差异的专项回归，要求逐位一致。
                    np.testing.assert_array_equal(reference, actual)
                    for (_, ref_state), (_, new_state) in zip(states(single), states(multi)):
                        np.testing.assert_array_equal(ref_state, new_state)
                    grid, header = read_mesh(single / 'input/mesh/DEM.txt')
                    valid = grid[::-1] > header['nodata_value']
                    ids = np.full(valid.shape, -1, dtype=int)
                    ids[valid] = np.arange(valid.sum())
                    for row in range(ids.shape[0]):
                        for col in range(ids.shape[1]):
                            j = ids[row, col]
                            if j < 0:
                                continue
                            for rr, cc, fa, fb in ((row + 1, col, 2, 0), (row, col + 1, 1, 3)):
                                if rr >= ids.shape[0] or cc >= ids.shape[1] or ids[rr, cc] < 0:
                                    continue
                                for offset in (9, 10, 12, 13):
                                    assert reference[j, 20 + 24 * fa + offset] == -reference[ids[rr, cc], 20 + 24 * fb + offset]
                    result['canonical_faces_bitwise_regression'] = True
                if geometry == 'limited-step' and not np.any(reference[:, 7] < 1):
                    raise AssertionError('Limiter stress case did not activate draining')
                if geometry == 'limited-step':
                    ref_update, actual_update = states(single)[-1][1], states(multi)[-1][1]
                    step_error = float(np.max(np.abs(ref_update - actual_update) / (1 + np.abs(ref_update))))
                    if step_error > 1e-11:
                        raise AssertionError('Positive single-step update differs')
                    result['single_step_update_normalized_difference'] = step_error
            result.update(geometry=geometry, partitions=count, devices=devices, force_host=force_host,
                          row_cuts=row_cuts,
                          wall_seconds=time.monotonic() - start, passed=True)
            records.append(result)
            if count == 1:
                flood.run_mgpus(str(multi))
                compare(single, multi)
        # A failed worker must wake other workers and return an exception promptly.
        # 失败工作线程必须唤醒其他线程，并及时返回异常。
        failure_case = case / 'multi_1'
        env = dict(os.environ, PYPIMS_TEST_FAIL_RANK=str(len(args.devices) - 1))
        process = subprocess.run([sys.executable, __file__, '--run-case', str(failure_case)],
                                 env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
        (case / 'failure.log').write_bytes(process.stdout)
        if process.returncode == 0 or b'Injected partition failure' not in process.stdout:
            raise AssertionError('Failure propagation check failed')
    report = dict(passed=True, tests=records, repeated_run=True, worker_failure_exit=True,
                  source_binary=flood.backend_info('cuda')['path'], allocated_devices=os.environ.get('CUDA_VISIBLE_DEVICES'))
    (out / 'results.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
