"""Self-contained closed-basin rainfall example; no research dataset needed.
独立的闭域降雨示例，无需真实案例数据。
"""
import argparse
from pathlib import Path
import numpy as np
from pypims import IO, flood


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', required=True)
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--gpus', type=int, default=1)
    parser.add_argument('--multi-entry', action='store_true')
    parser.add_argument('--backend', choices=['gpu', 'cpu'], default='gpu')
    parser.add_argument('--threads', type=int)
    args = parser.parse_args()
    if args.backend == 'cpu' and (args.gpus != 1 or args.multi_entry):
        parser.error('CPU uses one global input, not GPU partitions / CPU 使用总域输入，不使用 GPU 分区')
    case = Path(args.case).resolve()
    case.mkdir(parents=True, exist_ok=False)
    # A flat 80 m basin sampled at 5 m, integrated on a 10 m grid.
    # 80 m 宽的平底水池，细地形为 5 m，计算网格为 10 m。
    dem = case / 'fine.asc'
    header = dict(ncols=16, nrows=16, xllcorner=0, yllcorner=0,
                  cellsize=5, NODATA_value=-9999)
    IO.Raster(array=np.zeros((16, 16)), header=header).write_asc(str(dem))
    model = IO.InputHipims(str(dem), case_folder=str(case), num_of_sections=args.gpus, sgs_ratio=2,
                          sgs_num_levels=1000)
    model.set_numerics(cfl=0.5)
    model.set_boundary_condition(outline_boundary='rigid')
    model.set_grid_parameter(manning=0.055)
    model.set_rainfall(rain_source=np.array([[0., 1e-4], [100., 1e-4]]))
    model.set_runtime([0, 100, 10, 200])
    model.set_gauges_position(np.array([[35., 35.]]))
    model.set_device_no(list(range(args.gpus)))
    model.write_input_files()
    if not args.prepare_only:
        if args.backend == 'cpu':
            rc = flood.run_cpu(str(case), num_threads=args.threads)
        else:
            rc = (flood.run_mgpus if args.gpus > 1 or args.multi_entry else flood.run)(str(case))
        if rc:
            raise RuntimeError('Solver failed: {}'.format(rc))
        depth = np.loadtxt(str(case / 'output/h_100.asc'), skiprows=6)
        error = float(np.max(np.abs(depth - 0.01)))
        if error > 1e-6:
            raise RuntimeError('Rainfall storage check failed: {}'.format(error))
        print('Expected depth / 预期水深: 0.01 m; maximum error / 最大误差:', error)


if __name__ == '__main__':
    main()
