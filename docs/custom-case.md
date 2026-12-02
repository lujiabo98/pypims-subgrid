# Build a flood model with your own DEM and boundary conditions

[简体中文](custom-case.zh-CN.md) · [Operations](operations.md) · [Example files](../examples/custom_case/)

This tutorial uses the CPU interface of the public `pypims-subgrid 0.1.0` release. Run the generated valley case first, then replace the elevation, inflow, boundary extents, and gauges with your own data. The example has one straight, grid-aligned discharge inlet, one free-outflow segment, and a closed boundary elsewhere.

## 1. Run the example

Install the CPU package using the [quick start](../README.md#quick-start-on-cpu), clone the repository into the same working directory, and run the three commands below. Use the active Python environment or replace `python` with your virtual environment's interpreter. Stay in the parent directory of the checkout so the repository source does not shadow the installed package. Each `--case` must name a new directory.

```text
git clone https://github.com/lujiabo98/pypims-subgrid.git
python pypims-subgrid/examples/custom_case/run.py --case valley_sgs --ratio 2 --threads 4
python pypims-subgrid/examples/custom_case/run.py --case valley_regular --ratio 1 --threads 4
```

The generated 5 m DEM covers 120 m × 80 m. `--ratio 1` solves on the 5 m grid. `--ratio 2` solves on a 10 m grid with hydraulic tables derived from the 5 m terrain. Both cases use the same inflow hydrograph at the 60 m wide west inlet and allow free outflow at the 60 m wide east outlet. The run lasts 300 s, with raster outputs every 30 s. The configured initial depth is 0.15 m, expressed as equivalent depth for SGS.

## 2. Use your own data

Copy the example [config.json](../examples/custom_case/config.json) and [inflow.csv](../examples/custom_case/inflow.csv) into an input directory. The configuration resolves relative paths from the JSON file's directory. Change `dem` from `null` to a DEM filename such as `dem.asc`. The `null` value enables the synthetic terrain.

| Setting | Preparation |
| --- | --- |
| `dem`, `crs`, `vertical_datum` | Use an Arc ASCII Grid (`.asc`) with projected metre coordinates and square cells. Verify elevation units, vertical datum, cell size, lower-left origin, and NoData. The script records `crs` and `vertical_datum` as metadata. Reproject and convert elevations before running the example. |
| `inlet_extent`, `outlet_extent` | Select boundary cells with two opposite corners `[[xmin,ymin],[xmax,ymax]]` for each segment. The segments should select distinct valid boundary cells, using the same projection as the DEM. |
| `inlet_direction_xy` | Inward normal along a grid axis. Use `[1,0]` on the west edge, `[-1,0]` on the east, `[0,1]` on the south, or `[0,-1]` on the north. |
| `inflow` | A CSV with header `time_s,discharge_m3_s`. Time starts at 0 s, increases strictly, and covers the simulation. Discharge is the nonnegative total inlet flow in m³/s. |
| `gauges` | One or more valid `[x,y]` points inside the domain and away from NoData cells. |
| `manning`, `initial_depth_m` | The example uses uniform Manning roughness and initial depth. Interpret the initial condition as physical depth on the ordinary grid and equivalent depth for SGS. |
| `end_time_s`, `output_interval_s`, `ratio` | Choose a duration divisible by the output interval. This example accepts ratios 1 and 2. `--ratio` overrides the JSON setting. The default is 2. |

Check that the fine DEM dimensions are divisible by the ratio, and overlay the boundary segments and gauges on the DEM. The SGS preprocessor can crop trailing fine cells that do not form complete coarse cells. This script stops early and asks you to align the raster first. It copies the source DEM into the case directory before generating the coarse DEM and hydraulic tables.

Use the following CSV structure with your hydrograph values.

```csv
time_s,discharge_m3_s
0,0.5
60,1.2
150,1.2
240,0.5
300,0.5
```

The script divides total discharge `Q` by the selected inlet face width `L` to prescribe `Q/L` in m²/s. It resolves that value along the inward normal to obtain the two `hU` components. The numerical flux also depends on the flow state. Use the mass ledger to check the realised cumulative inflow. For a stage hydrograph or another outlet control, configure the boundary appropriate to your site through `IO.InputHipims.set_boundary_condition`. [Boundary API](../pypims/IO/InputHipims.py#L229)

```text
python pypims-subgrid/examples/custom_case/run.py --config my_inputs/config.json --case my_event_sgs --threads 4
```

## 3. Check the outputs and mass balance

| File | Interpretation |
| --- | --- |
| `summary.json`, `case_config.json` | Check the native backend, grid ratio, selected boundary cell counts, copied input paths, end time, and mass balance. |
| `output/h_300.asc`, `output/eta_300.asc` | Computational-grid depth and water level at 300 s, in metres. On the ordinary grid, `h` is physical depth. For SGS, `h=V/A_coarse` is equivalent depth. Use the same vertical datum for `eta` and the DEM. |
| `output/fine_depth_300.asc` | Final fine-grid depth, calculated as `max(eta − z_fine, 0)` with a common water level within each coarse cell. NoData stays masked. For maximum depth over the event, reconstruct each saved time before taking the maximum and record the output interval used. |
| `output/eta_gauges.dat`, `output/h_gauges.dat` | The first column is elapsed time in seconds, followed by the gauges in configuration order. Native CPU gauges are written after the first step and then every 100 adaptive solver steps. Read the gauge and raster times independently. |
| `output/mass_balance.csv` | Enabled by writing `input/audit_mass_balance.enabled`. Check initial and final storage, realised cumulative inflow and outflow, and the residual. Confirm the final time and flux directions before interpreting the budget. |

On the Windows CPU release, both synthetic runs reached 300 s, with positive realised cumulative inflow and outflow and relative mass residuals below `1e-6`. The maximum reconstructed final depths were about 0.295 m on the ordinary grid and 0.267 m on the SGS grid. Use these results to check the example workflow. For a real event, assess forcing, roughness, boundaries, grid sensitivity, and available independent observations. [Example script](../examples/custom_case/run.py) · [Numerical validation](validation.md)
