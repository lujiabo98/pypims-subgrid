# pypims-subgrid

[简体中文](README.zh-CN.md)

An independent GPLv3 extension of [pypims](https://github.com/pypims/pypims) / [HiPIMS](https://github.com/HEMLab/hipims), maintained by Jiabo Lu. Fine terrain defines water-level-dependent storage and face geometry on a coarse finite-volume grid. Explicit CPU/OpenMP, single-GPU and single-node N-GPU interfaces share the accepted SGS method. Original authorship is retained.

## Release status

The 0.1.0 CPU/OpenMP and CUDA binaries passed clean-install and complete Carlisle event checks on Windows and Linux. The [acceptance manifest](packaging/acceptance.json) identifies the eight wheels, eight conda packages and source archive by SHA-256. Version 0.1.0 is available on PyPI and the lujiabo98 conda channel. [PyPI CPU](https://pypi.org/project/pypims-subgrid/0.1.0/) · [PyPI CUDA](https://pypi.org/project/pypims-subgrid-cuda12/0.1.0/) · [Conda CPU](https://anaconda.org/lujiabo98/pypims-subgrid) · [Conda CUDA](https://anaconda.org/lujiabo98/pypims-subgrid-cuda12)

## Install

In a new Python 3.10 or 3.11 environment, choose the CPU package or the CUDA 12 extra.

```bash
python -m pip install "pypims-subgrid==0.1.0"
python -m pip install "pypims-subgrid[cuda12]==0.1.0"
```

The first command installs CPU/OpenMP. The second additionally installs the matching CUDA backend. CUDA calls require a supported NVIDIA driver; CPU calls do not initialize CUDA. Do not install upstream `pypims` into the same environment because both projects use the `pypims` import name.

Source builds and current artifact availability are described in the [operations guide](docs/operations.md). The first wheel matrix targets Windows x64 and Linux x86_64, Python 3.10/3.11; CUDA targets RTX 3090/5080. Other hardware and Python versions require their own validation.

```python
from pypims import IO, flood
print(flood.backend_info("cpu"))
flood.run_cpu(case_dir, num_threads=16)
flood.run(case_dir)
flood.run_mgpus(case_dir)
```

Choose one explicit backend for each prepared case. CPU threads do not imply GPU partitions; N-GPU uses allocated logical devices and is not fixed at two cards.

## Carlisle research benchmark

The accepted research baseline compares a 5 m HF simulation with four SGS grids over 245700 s. All rows share CFL 0.0625, 1000 hydraulic levels, Manning n=0.055, the same 600×920-pixel physical evaluation domain and a 0.03 m wet threshold. The table gives errors relative to the 5 m HF simulation. The [0.1.0 validation results](docs/validation.md) report agreement between backends on the same frozen inputs.

| Grid / m | Coarsening | Maximum-depth RMSE / m | CSI |
|---|---:|---:|---:|
| 25 | 5 | 0.149563 | 0.925269 |
| 50 | 10 | 0.223999 | 0.882169 |
| 100 | 20 | 0.497515 | 0.783485 |
| 200 | 40 | 0.765613 | 0.645789 |

![HF and four SGS maximum-depth maps](docs/figures/carlisle/maximum_depth.en.png)

The [full bilingual example](docs/carlisle.md) includes SG−HF bias, extent and error maps, process curves, all 18 point peaks, and data/figure hashes. Coarsening trades detail for computational cost; no roughness, forcing or correction coefficient was fitted to improve these scores.

## Method references

The storage and fine-geometry concepts refer to Casulli, [*A high-resolution wetting and drying algorithm for free-surface hydrodynamics*](https://doi.org/10.1002/fld.1896), and Volp et al., [*A finite volume approach for shallow water flow accounting for high-resolution bathymetry and roughness data*](https://doi.org/10.1002/wrcr.20324). The [method/source map](docs/method.md) distinguishes adopted concepts from SFINCS, ADCIRC and MPAS comparisons, with versions and limitations; this extension does not replace its finite-volume equations with those other solvers.

## Use and reproduce

- [Workstation/HPC installation, runs and postprocessing](docs/operations.md)
- [Method, variables, sources and limits](docs/method.md)
- [Carlisle reference and data contract](docs/carlisle.md)
- [Validation and distribution acceptance](docs/validation.md)

SGS `h=V/A_coarse` is equivalent depth. Reconstruct fine depth from water level and fine DEM. Coarsening can lose connectivity, path length and velocity-distribution information. CPU/GPU equivalence and HF comparisons do not establish independent observational validity.

[GPLv3](LICENSE.txt) · [Authors](authors.md)
