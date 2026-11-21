# pypims-subgrid

[简体中文](README.zh-CN.md)

An independent GPLv3 extension of [pypims](https://github.com/pypims/pypims) / [HiPIMS](https://github.com/HEMLab/hipims), maintained by Jiabo Lu. Fine terrain defines water-level-dependent storage and face geometry on a coarse finite-volume grid. Explicit CPU/OpenMP, single-GPU and single-node N-GPU interfaces share the accepted SGS method. Original authorship is retained.

## Release status

The numerical baseline is the accepted `sgs-v9-cpu` research release. This clean `0.1.0` distribution is being validated: registry packages and the new binaries must pass their own gates before publication. The complete private research history remains separately archived. Do not treat a successful build as full-event acceptance.

## Install

Use Python 3.10 or 3.11 in a new environment. The intended registry commands, once the release is published, are:

```bash
python -m pip install pypims-subgrid
python -m pip install "pypims-subgrid[cuda12]"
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

## Use and reproduce

- [Workstation/HPC installation, runs and postprocessing](docs/operations.md)
- [Method, variables, sources and limits](docs/method.md)
- [Carlisle reference and data contract](docs/carlisle.md)
- [Validation and distribution acceptance](docs/validation.md)

SGS `h=V/A_coarse` is equivalent depth. Reconstruct fine depth from water level and fine DEM. Coarsening can lose connectivity, path length and velocity-distribution information. CPU/GPU equivalence and HF comparisons do not establish independent observational validity.

[GPLv3](LICENSE.txt) · [Authors](authors.md)
