"""Run a CPU flood case from a DEM and an inlet hydrograph.
从 DEM 和进口流量过程线建立并运行 CPU 洪水案例。
"""

import argparse
import json
from pathlib import Path
from shutil import copyfile

import numpy as np
from pypims import IO, flood
from pypims.carlisle import mass_budget


def synthetic_dem():
    """Return a small sloping valley on a projected metre grid.
    生成投影米制网格上的小型斜坡河谷。
    """
    rows, cols = 16, 24
    y, x = np.indices((rows, cols))
    bed = 0.45 - 0.014 * x + 0.002 * (y - 7.5) ** 2 + 0.010 * (x % 2)
    header = dict(
        nrows=rows,
        ncols=cols,
        xllcorner=400000,
        yllcorner=300000,
        cellsize=5,
        NODATA_value=-9999,
    )
    return IO.Raster(array=bed, header=header)


def read_inflow(path, end_time):
    with path.open(encoding="utf-8-sig") as source:
        columns = source.readline().strip().split(",")
        if columns != ["time_s", "discharge_m3_s"]:
            raise ValueError("Expected CSV columns time_s,discharge_m3_s / 请检查入流 CSV 表头")
        series = np.loadtxt(source, delimiter=",", ndmin=2)
    if series.shape[0] < 2 or series.shape[1] != 2 or not np.isfinite(series).all():
        raise ValueError("Inflow needs two finite columns and at least two samples / 入流应为至少两行有限数值")
    if series[0, 0] != 0 or series[-1, 0] < end_time or np.any(np.diff(series[:, 0]) <= 0):
        raise ValueError("Inflow time starts at zero, increases and covers the run / 入流时间从零递增并覆盖计算时段")
    if np.any(series[:, 1] < 0):
        raise ValueError("This example uses nonnegative inlet discharge / 本示例的入流流量应非负")
    return series


def reconstruct_final_depth(dem, case, ratio, end_time):
    """Map final coarse water level to fine DEM pixels within each cell.
    将末时刻粗格水位映射到各自格内的细 DEM 像元。
    """
    output = case / "output"
    eta = IO.Raster(str(output / f"eta_{end_time}.asc"))
    fine_eta = eta.array.repeat(ratio, axis=0).repeat(ratio, axis=1)
    if fine_eta.shape != dem.shape or not np.allclose(
        eta.extent, dem.extent, rtol=0, atol=1e-8
    ):
        raise RuntimeError("DEM and final water-level grids do not align / DEM 和末时刻水位网格未对齐")
    fine_depth = np.maximum(fine_eta - dem.array, 0.0)
    valid = np.isfinite(dem.array)
    if not np.any(valid) or not np.isfinite(fine_depth[valid]).all():
        raise RuntimeError("Missing final water level inside the DEM domain / DEM 有效域内缺少末时刻水位")
    fine_depth[~valid] = dem.header["NODATA_value"]
    path = output / f"fine_depth_{end_time}.asc"
    IO.Raster(array=fine_depth, header=dem.header.copy()).write_asc(str(path))
    return float(np.max(fine_depth[valid]))


def set_open_boundaries(model, settings, inflow):
    inlet = {"polyPoints": settings["inlet_extent"], "type": "open"}
    outlet = {"polyPoints": settings["outlet_extent"], "type": "open"}
    boundaries = [inlet, outlet]
    model.set_boundary_condition(boundary_list=boundaries, outline_boundary="rigid")
    inlet_ids, outlet_ids = model.Boundary.cell_id[1:]
    if not len(inlet_ids) or not len(outlet_ids) or np.intersect1d(inlet_ids, outlet_ids).size:
        raise ValueError("Select separate inlet and outlet edge cells / 请分别选中互不重叠的进、出口格")

    direction = tuple(settings["inlet_direction_xy"])
    if direction not in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        raise ValueError("Set a cardinal inward inlet direction / 请指定沿网格轴的进口内法向")
    rows, cols = model.Boundary.cell_subs[1]
    if np.unique(cols if direction[0] else rows).size != 1:
        raise ValueError("The inlet must lie on one grid-aligned edge / 进口须位于同一条沿网格轴的边界上")
    valid = np.pad(np.isfinite(model.DEM.array), 1)
    row_step, col_step = -direction[1], direction[0]
    inside = valid[rows + 1 + row_step, cols + 1 + col_step]
    outside = valid[rows + 1 - row_step, cols + 1 - col_step]
    if not np.all(inside & ~outside):
        raise ValueError("Inlet direction does not point into every selected edge cell / 进口方向须指向所有所选边界格的内部")

    # Spread total Q over the selected face width and prescribe hU in m²/s.
    # 将总流量 Q 均分到选中的边界面，指定单位宽流量 hU（m²/s）。
    face_width = len(inlet_ids) * model.DEM.cellsize
    discharge_per_width = inflow[:, 1] / face_width
    inlet["hU"] = np.column_stack(
        (inflow[:, 0], discharge_per_width * direction[0], discharge_per_width * direction[1])
    )
    model.set_boundary_condition(boundary_list=boundaries, outline_boundary="rigid")
    return len(inlet_ids), len(outlet_ids)


def set_gauges(model, points):
    gauges = np.asarray(points, dtype=float)
    if gauges.ndim != 2 or gauges.shape[1] != 2 or not gauges.size or not np.isfinite(gauges).all():
        raise ValueError("Provide at least one finite gauge X,Y pair / 请提供至少一对有限的测站 X、Y 坐标")
    left, right, bottom, top = model.DEM.extent
    x, y = gauges.T
    if np.any((x <= left) | (x >= right) | (y <= bottom) | (y >= top)):
        raise ValueError("Gauge coordinates must lie inside the grid extent / 测站须位于网格范围内")
    dx = model.DEM.cellsize
    rows = np.floor((top - y) / dx).astype(int)
    cols = np.floor((x - left) / dx).astype(int)
    if not np.isfinite(model.DEM.array[rows, cols]).all():
        raise ValueError("Gauge falls in a NoData cell / 测站落入缺失值格")
    model.set_gauges_position(gauges)


def run(config_path, case, ratio, threads):
    settings = json.loads(config_path.read_text(encoding="utf-8-sig"))
    if ratio is None:
        ratio = settings.get("ratio", 2)
    if type(ratio) is not int or ratio not in (1, 2):
        raise ValueError("Use ratio 1 or 2 in this example / 本示例的粗化倍数为 1 或 2")
    end_time = settings["end_time_s"]
    output_interval = settings["output_interval_s"]
    if (type(end_time) is not int or type(output_interval) is not int
            or end_time <= 0 or output_interval <= 0 or end_time % output_interval):
        raise ValueError("Use positive integer times and an exact output interval / 时长须为输出间隔的整数倍")
    if not np.isfinite(settings["manning"]) or settings["manning"] <= 0:
        raise ValueError("Manning n must be positive and finite / Manning 糙率必须为正的有限值")
    if not np.isfinite(settings["initial_depth_m"]) or settings["initial_depth_m"] < 0:
        raise ValueError("Initial depth must be nonnegative and finite / 初始水深必须为非负的有限值")
    synthetic = settings["dem"] is None
    source_dem = None if synthetic else config_path.parent / settings["dem"]
    if source_dem is not None and source_dem.suffix.lower() != ".asc":
        raise ValueError("Use an Arc ASCII Grid DEM with square metre cells / 请使用米制正方形像元的 Arc ASCII DEM")
    dem = synthetic_dem() if synthetic else IO.Raster(str(source_dem))
    if any(size % ratio for size in dem.shape):
        raise ValueError("Align DEM rows and columns to the ratio first / 请先将 DEM 行列数对齐到粗化倍数")

    inflow_path = config_path.parent / settings["inflow"]
    inflow = read_inflow(inflow_path, end_time)
    case.mkdir(parents=True, exist_ok=False)
    fine_dem = case / "dem_fine.asc"
    if synthetic:
        dem.write_asc(str(fine_dem))
    else:
        copyfile(source_dem, fine_dem)
    copyfile(inflow_path, case / "inflow.csv")
    model = IO.InputHipims(str(fine_dem), case_folder=str(case), sgs_ratio=ratio)
    inlet_count, outlet_count = set_open_boundaries(model, settings, inflow)

    # The start state is physical depth on the ordinary grid, equivalent depth on SGS.
    # 普通网格初始值为实际水深，SGS 初始值为等效水深。
    model.set_initial_condition("h0", settings["initial_depth_m"])
    model.set_grid_parameter(manning=settings["manning"])
    model.set_numerics(cfl=0.25)
    model.set_runtime([0, end_time, output_interval, end_time + output_interval])
    set_gauges(model, settings["gauges"])
    model.write_input_files()

    (case / "input" / "audit_mass_balance.enabled").write_text("1\n", encoding="ascii")
    status = flood.run_cpu(str(case), num_threads=threads)
    if status != 0:
        raise RuntimeError(f"CPU solver returned / CPU 求解器返回 {status}")
    budget = mass_budget(case, end_time)
    if synthetic and (
        budget["relative_mass_residual"] > 1e-6
        or min(budget["actual_sources"][key] for key in ("boundary_in_m3", "boundary_out_m3")) <= 0
    ):
        raise RuntimeError("Synthetic flow or mass check failed / 合成案例流量或质量收支核查失败")
    gauge_eta = np.loadtxt(case / "output" / "eta_gauges.dat", ndmin=2)
    # Native CPU gauges are written every 100 adaptive solver steps.
    # CPU 原生测站文件每 100 个自适应求解步保存一次。
    if (
        gauge_eta.shape[1] != len(settings["gauges"]) + 1
        or not np.isfinite(gauge_eta).all()
        or np.any(np.diff(gauge_eta[:, 0]) <= 0)
        or gauge_eta[0, 0] < 0
        or gauge_eta[-1, 0] > end_time
    ):
        raise RuntimeError("Unexpected gauge stage output / 测站水位的列数、数据或时轴异常")

    recorded_settings = {
        **settings, "dem": fine_dem.name, "inflow": "inflow.csv", "ratio": ratio,
    }
    (case / "case_config.json").write_text(
        json.dumps(recorded_settings, indent=2) + "\n", encoding="utf-8"
    )
    summary = {
        "synthetic": synthetic,
        # Metadata for ASCII grids. Coordinate values and elevations are used as supplied.
        # 记录 ASCII 栅格的元数据。坐标值与高程值按输入原值计算。
        "crs": settings["crs"],
        "vertical_datum": settings["vertical_datum"],
        "ratio": ratio,
        "inlet_cells": inlet_count,
        "outlet_cells": outlet_count,
        "gauge_samples": len(gauge_eta),
        "fine_depth_max_m": reconstruct_final_depth(dem, case, ratio, end_time),
        "budget": budget,
        "native": flood.backend_info("cpu"),
    }
    (case / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True, help="New case directory / 新案例目录")
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("config.json"))
    parser.add_argument("--ratio", type=int, choices=(1, 2), help="Override the configuration / 覆盖配置中的粗化倍数")
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    if args.threads < 1:
        parser.error("--threads must be positive / 线程数须为正整数")
    run(args.config.resolve(), args.case.resolve(), args.ratio, args.threads)
