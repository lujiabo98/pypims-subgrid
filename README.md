# pypims-subgrid

[简体中文](README.zh-CN.md)

An independent GPLv3 extension of [pypims](https://github.com/pypims/pypims) / [HiPIMS](https://github.com/HEMLab/hipims), maintained by Jiabo Lu. Fine terrain defines water-level-dependent storage and face geometry on a coarse finite-volume grid. Explicit CPU/OpenMP, single-GPU and single-node N-GPU interfaces share the accepted SGS method. Original authorship is retained.

## Release status

The 0.1.0 CPU/OpenMP and CUDA binaries passed clean-install and complete Carlisle event checks on Windows and Linux. The [acceptance manifest](packaging/acceptance.json) identifies the eight wheels, eight conda packages and source archive by SHA-256. Version 0.1.0 is available on PyPI and the lujiabo98 conda channel. [PyPI CPU](https://pypi.org/project/pypims-subgrid/0.1.0/) · [PyPI CUDA](https://pypi.org/project/pypims-subgrid-cuda12/0.1.0/) · [Conda CPU](https://anaconda.org/lujiabo98/pypims-subgrid) · [Conda CUDA](https://anaconda.org/lujiabo98/pypims-subgrid-cuda12)

## Quick start on CPU

Open a shell in a new writable directory outside any source checkout. The Windows x64 and Linux x86_64 wheels support Python 3.10 and 3.11. The commands use Python 3.11. With 3.10, change the launcher to `py -3.10` on Windows or `python3.10` on Linux. If `py` cannot find your installation, use the full path to its Python executable with `-m venv .venv`. Keep upstream `pypims` in a separate environment because both packages use the import name `pypims`.

**Windows PowerShell**

```powershell
py -3.11 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install "pypims-subgrid==0.1.0"
& .\.venv\Scripts\pypims-subgrid.exe info
& .\.venv\Scripts\pypims-subgrid.exe smoke --backend cpu --threads 4 --ratio 1 --case smoke-cpu-grid
& .\.venv\Scripts\pypims-subgrid.exe smoke --backend cpu --threads 4 --ratio 2 --case smoke-cpu-sgs
```

**Linux**

```bash
python3.11 -m venv .venv
./.venv/bin/python -m pip install "pypims-subgrid==0.1.0"
./.venv/bin/pypims-subgrid info
./.venv/bin/pypims-subgrid smoke --backend cpu --threads 4 --ratio 1 --case smoke-cpu-grid
./.venv/bin/pypims-subgrid smoke --backend cpu --threads 4 --ratio 2 --case smoke-cpu-sgs
```

The tests generate their own model inputs. Ratio 1 runs an ordinary grid and ratio 2 runs a subgrid (SGS) case. Each case directory should contain `smoke.json` with `"passed": true`. The expected final depth is 0.01 m, with `depth_max_error_m` and `budget.relative_mass_residual` both at most `1e-6`. Use new case directory names when rerunning. CUDA, conda and source installations are covered in the [operations guide](docs/operations.md).

## Carlisle research benchmark

The accepted research baseline compares a 5 m HF simulation with four SGS grids over 245700 s. All rows share CFL 0.0625, 1000 hydraulic levels, Manning n=0.055, the same 600×920-pixel physical evaluation domain and a 0.03 m wet threshold. The table gives errors relative to the 5 m HF simulation. The [0.1.0 validation results](docs/validation.md) report agreement between backends on the same frozen inputs.

| Grid / m | Coarsening | Maximum-depth RMSE / m | CSI |
|---|---:|---:|---:|
| 25 | 5 | 0.149563 | 0.925269 |
| 50 | 10 | 0.223999 | 0.882169 |
| 100 | 20 | 0.497515 | 0.783485 |
| 200 | 40 | 0.765613 | 0.645789 |

![HF and four SGS maximum-depth maps](docs/figures/carlisle/maximum_depth.en.png)

The published benchmark includes SG−HF bias, extent and error maps, hydrographs, all 18 point peaks, and data and figure hashes. Reproduction requires the separately sourced frozen inputs and references. Coarsening trades detail for computational cost. The scores use the original roughness and forcing, without a fitted correction coefficient. [Carlisle results and data requirements](docs/carlisle.md)

## Method references

The storage and fine-geometry concepts refer to Casulli, [*A high-resolution wetting and drying algorithm for free-surface hydrodynamics*](https://doi.org/10.1002/fld.1896), and Volp et al., [*A finite volume approach for shallow water flow accounting for high-resolution bathymetry and roughness data*](https://doi.org/10.1002/wrcr.20324). The [method/source map](docs/method.md) distinguishes adopted concepts from SFINCS, ADCIRC and MPAS comparisons, with versions and limitations; this extension does not replace its finite-volume equations with those other solvers.

## Use and reproduce

- [Workstation/HPC installation, runs and postprocessing](docs/operations.md)
- [Self-contained Python rainfall example](docs/operations.md#python-rainfall-example)
- [Build and inspect a case with your own inputs](docs/custom-case.md)
- [Method, variables, sources and limits](docs/method.md)
- [Carlisle benchmark and reproduction requirements](docs/carlisle.md)
- [Validation and distribution acceptance](docs/validation.md)

SGS `h=V/A_coarse` is equivalent depth. Reconstruct fine depth from water level and fine DEM. Coarsening can lose connectivity, path length and velocity-distribution information. CPU/GPU equivalence and HF comparisons do not establish independent observational validity.

[GPLv3](LICENSE.txt) · [Authors](authors.md)
