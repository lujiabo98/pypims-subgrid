# Carlisle data and evaluation

[简体中文](carlisle.zh-CN.md) · [Operations](operations.md)

The frozen research benchmark compares an independent 5 m HF simulation with 25/50/100/200 m SGS (5/10/20/40 times coarsening). The event is 245700 s with 274 saved frames at 900 s, CFL 0.0625, 1000 hydraulic levels, Manning n=0.055, 0.03 m wet threshold and SG−HF bias. Physics, source support and observation offsets remain frozen.

| Grid m | Coarsening | Common-domain maximum-depth RMSE m | HF-wet bias SG−HF m | Maximum-extent CSI |
|---|---:|---:|---:|---:|
| 25 | 5 | 0.149563 | -0.112905 | 0.925269 |
| 50 | 10 | 0.223999 | -0.298982 | 0.882169 |
| 100 | 20 | 0.497515 | -0.791647 | 0.783485 |
| 200 | 40 | 0.765613 | -1.210391 | 0.645789 |

![Maximum depth: HF and four SGS resolutions](figures/carlisle/maximum_depth.en.png)

The figure and table share the accepted canonical research event `ngpu-canonical-c6-full`; [numeric provenance and figure hashes](figures/carlisle/baseline-data.json) identify that event.

The table reports SGS error against the HF research baseline. The [0.1.0 binary checks](validation.md) compare CPU and GPU on all four SGS grids using the same frozen inputs. Independent stage observations are evaluated separately and retain their legacy datum limitations.

The repository and 0.1.0 release assets publish the benchmark results, figures and data contract. Reproduction requires a separately obtained frozen input bundle, its per-file manifest, and the reference data specified below. Obtain permission to use the required datasets and verify their hashes. A runnable test that generates its own inputs is available in the [CPU quick start](../README.md#quick-start-on-cpu).

## Input manifest

The bundle contains `Coarse_25m/input` through `Coarse_200m/input`. Its manifest contains one entry for every input file, with relative path and SHA256. The runner checks all selected input files before copying; table levels must be 1000. Provide a new case directory for each run.

```json
{"files": [{"path": "Coarse_25m/input/mesh/DEM.txt", "sha256": "SHA256_OF_FILE"}]}
```

The example is schematic: a real manifest must list every input, including tables, fields, forcing and numerical configuration.

## Reference manifest

Paths are relative to the manifest directory unless absolute. A real `hf_frames` list contains every time 0, 900, …, 245700; the abbreviated example below is not a runnable reference. DEM must be the original 5 m grid and points must preserve Name/X/Y and the original 18 IDs.

```json
{
  "dem": {"path": "geometry/Carlisle_5m.asc", "sha256": "SHA256_OF_FILE"},
  "points": {"path": "geometry/validation_locations.csv", "sha256": "SHA256_OF_FILE"},
  "hf_frames": [{"time_s": 0, "path": "hf/h_0.asc", "sha256": "SHA256_OF_FILE"}]
}
```

Evaluation uses the frozen top 600×920 fine pixels. Fine reconstruction is max(eta−fine DEM,0), with volume-conserving initial seeds and genuine missing coverage. No edge padding is introduced. Maximum maps use the same 274 saved instants as HF. All original 18 points receive depth hydrographs, peaks and peak times. Figures, numeric arrays and source hashes are exported together.

## Optional observations

A separate manifest contains hashed `stations` (CSV name/X/Y), `series` (mapping each station name to a hashed EA-qualified CSV), `time_zero` and `datum_offsets_m`. Frozen time zero is 2005-01-07 00:00:00. Offsets are Sheepmount 6.934 m, Botcherby Bridge 12.612 m and Denton Holme 13.326 m. Some offsets derive from historical plots, not a certified gauge-datum survey. Observation conclusions remain conditional on those offsets. Without this manifest, observation metrics are explicitly skipped.

Observation selection uses the inclusive physical interval 900–245700 s, evaluated as integer elapsed nanoseconds before conversion to seconds for interpolation. The source endpoint `2005-01-09T20:15:00` is valid. The legacy Pandas 1.3.5/NumPy 1.21.6 conversion represented it as `245700.00000000003` and a floating upper-bound test omitted it; Pandas 1.5.3/NumPy 1.24.4 represented it as `245700.0`. This changes the three stations' selected sample counts from 272 to 273, with unchanged integer source times. At common source times, observed values are unchanged and the maximum interpolated simulation-value difference is 1.7763568394002505e-15 m. See the [time-conversion diagnosis](../validation/observation-time-conversion.json) and [validation interpretation](validation.md).

Keep the historical observation tables as legacy results. Report the complete-window observed-stage metrics with all valid samples and a separate common-physical-time regression; do not discard the lawful endpoint to match the old table. The installed Windows cp311 C10 real-data CLI regression passed with and without observations, including the independent endpoint-corrected observation reference and the 1579-file SG200 archive semantic restoration check; task `sgs-dist-20261122T002016Z` completed at `2026-11-22T00:22:13Z`. HF/SG maximum-depth, dynamic and 18-point depth/peak differences were zero; summary mean CSI and corrected observation RMSE/bias differed by at most about 1.11e-16 and 2.22e-16 respectively. This was postprocessing and archive recovery, with no solver rerun. The installed 0.1.0 Linux CPU CLI also passed both modes using the 274 saved snapshots. Five tables without observations, seven with observations and six arrays per mode matched the frozen reference with zero maximum absolute difference. The correction changes observation selection, not physical inputs, datum offsets, solver states or the HF flood-score convention.

Use the [operations commands](operations.md) for CPU, single GPU, N GPU and paired-language postprocessing. Historical dissertation HF−SG bias has the opposite sign to the formal SG−HF convention.

## Additional baseline results

![Saved maximum-depth differences SG minus HF](figures/carlisle/depth_error.en.png)

![Wet extent at the frozen threshold](figures/carlisle/wet_extent.en.png)

![Representative reconstructed depth hydrographs](figures/carlisle/hydrographs.en.png)

The original point IDs retain the word "level", but these curves show reconstructed **depth**, not independent observed stage. [All 18 points, peaks and times for HF and four SGS grids](figures/carlisle/point_peaks.csv) share the same event and data provenance. Observed-stage evaluation remains separate.
