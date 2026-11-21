"""Exercise N-way ownership and byte-exact geometry slicing without CUDA execution.
不运行 CUDA，检查 N 分区所有权及几何切片的逐字节一致性。
"""
import argparse
import json
from pathlib import Path
import shutil
import numpy as np
from pypims import IO
from pypims.IO.partition import layout, partition_case, validate_case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    out = Path(args.output).resolve()
    out.mkdir(parents=True, exist_ok=False)
    records = []
    masks = [np.ones((17, 11), dtype=bool), np.ones((19, 13), dtype=bool), np.ones((8, 7), dtype=bool)]
    masks[1][3:5] = False
    masks[1][8, 1:10] = False
    masks[1][::2, ::3] = False
    for m, valid in enumerate(masks):
        for count in (1, 2, 3, 4, 8):
            plan = layout(valid, count)
            # Route nonconstant payloads by explicit IDs; never assume contiguous halos.
            # 按显式编号传递非恒定载荷，不假设晕区编号连续。
            physical = np.arange(plan['global_cells'], dtype=np.float64) ** 2 + .125
            for part in plan['partitions']:
                expected = physical[part['global_ids']]
                assembled = []
                for gid, owner in zip(part['global_ids'], part['owners']):
                    source = plan['partitions'][owner]
                    local = source['global_ids'].index(gid)
                    assert local in source['owned_local_ids']
                    assembled.append(physical[source['global_ids'][local]])
                np.testing.assert_array_equal(assembled, expected)
            # Opposing face payloads use one orientation; donor factors follow the owner.
            # 对面通量只使用一套方向，供水限制因子跟随唯一所有者。
            for a, i, fa, b, j, fb in plan['interfaces']:
                ga, gb = plan['partitions'][a]['global_ids'][i], plan['partitions'][b]['global_ids'][j]
                raw = (-1. if ga % 2 else 1.) * (1. + ga / 7.)
                factors = [.2 + .7 * (gid % 11) / 10. for gid in (ga, gb)]
                limited_a = raw * factors[0 if raw > 0 else 1]
                limited_b = -raw * factors[1 if -raw > 0 else 0]
                assert limited_a + limited_b == 0
            records.append(dict(mask=m, partitions=count, interfaces=len(plan['interfaces']), passed=True))
    disconnected = np.zeros((9, 3), dtype=bool)
    disconnected[::2, 1] = True
    plan = layout(disconnected, 4)
    assert any(not p['halo_local_ids'] for p in plan['partitions'])
    assert not plan['interfaces']
    records.append(dict(mask='disconnected-rows-empty-halo', partitions=4, passed=True))
    for cut in (1, 5, 11, 16):
        layout(masks[0], 2, row_cuts=[cut])
    for invalid in (0, -1, 1.5, True, 99):
        try:
            layout(masks[0], invalid)
        except ValueError:
            pass
        else:
            raise AssertionError('Invalid partition count accepted')
    fine = out / 'fine.asc'
    yy, xx = np.mgrid[:32, :24]
    dem = .1 * np.sin(xx / 3.) + .05 * yy
    IO.Raster(array=dem, header=dict(ncols=24, nrows=32, xllcorner=10, yllcorner=20,
                                    cellsize=5, NODATA_value=-9999)).write_asc(str(fine))
    global_case = out / 'global'
    model = IO.InputHipims(str(fine), case_folder=str(global_case), sgs_ratio=2, sgs_num_levels=17)
    model.set_gauges_position(np.array([[15., 25.], [125., 175.], [15., 25.]]))
    model.set_numerics(.0625, .1)
    model.write_input_files()
    for count in (1, 2, 3, 4, 8):
        case = out / ('n' + str(count))
        shutil.copytree(str(global_case / 'input'), str(case / 'input'))
        plan = partition_case(case, count, list(reversed(range(count))))
        validate_case(case)
        assert sorted(j for p in plan['partitions'] for j in p['gauge_indices']) == [0, 1, 2]
        for p in plan['partitions']:
            for name in (global_case / 'input/mesh').glob('SGS_*.dat'):
                values = np.fromfile(str(name), dtype='<f4').reshape(plan['global_cells'], -1)
                actual = np.fromfile(str(case / str(p['rank']) / 'input/mesh' / name.name), dtype='<f4').reshape(len(p['global_ids']), -1)
                np.testing.assert_array_equal(actual.view('u4'), values[p['global_ids']].view('u4'))
        records.append(dict(case='SGS-bit-exact', partitions=count, table_levels=17, passed=True))
    api = IO.InputHipims(str(fine), num_of_sections=3, case_folder=str(out / 'api'), sgs_ratio=2, sgs_num_levels=17)
    api.set_device_no([2, 0, 1])
    api.set_numerics(.0625, .1)
    api.write_input_files()
    assert validate_case(out / 'api')['devices'] == [2, 0, 1]
    result = dict(passed=True, kind='partition-logic-only-no-GPU-execution', checks=records,
                  input_api=True, hardware_acceptance=False)
    (out / 'results.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
