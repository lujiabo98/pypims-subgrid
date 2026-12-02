# Workstation and HPC operations

[简体中文](operations.zh-CN.md) · [Home](../README.md)

## Install and identify

The 0.1.0 distribution is a release candidate until the acceptance report says published. Use a new environment; do not mix upstream `pypims` with this fork. Python 3.10/3.11 binaries are the first target. Registry commands are enabled only after publication.

```bash
python -m pip install pypims-subgrid
python -m pip install "pypims-subgrid[cuda12]"
pypims-subgrid info
```

For local wheels, replace the package name with the wheel path. Install the CPU wheel first, followed by the matching-version CUDA wheel when required. No compiler is needed for accepted binary wheels. The initial release limits rasterio to versions below 1.4.4 and Pillow below 12.3 so that installation on glibc 2.17 can use its compatible binary wheels instead of unexpectedly compiling GDAL. CPU requires neither CUDA nor an NVIDIA driver; GPU requires a compatible driver. CUDA toolkits are build-time requirements, not required for normal accepted-wheel installation.

Conda publication uses the `lujiabo98` channel, recorded in `packaging/publish.json`. Until publication is verified, build the local recipe; the following registry commands describe the planned installation:

```bash
conda create -n sgs python=3.11
conda activate sgs
conda install -c lujiabo98 -c conda-forge pypims-subgrid
conda install -c lujiabo98 -c conda-forge pypims-subgrid-cuda12
```

Source installation on Linux, from a clean clone and prepared dependencies:

```bash
export CMAKE_ARGS="-DPYPIMS_ENABLE_OPENMP=ON"
python -m pip install .
export PYPIMS_DISTRIBUTION=cuda12
export PYPIMS_CUDA_ARCHITECTURES="86-real;86-virtual;120-real;120-virtual"
python -m pip install .
unset PYPIMS_DISTRIBUTION
```

Use `PYPIMS_ENABLE_OPENMP=OFF` in CMAKE_ARGS for serial CPU. Offline builds preinstall compatible dependencies and pybind11 2.10.4, then add `--no-build-isolation --no-index --no-deps` to pip. Build CPU and CUDA wheels into separate build directories; the build system selects distinct component caches and the packages own different files.

Windows PowerShell, with the Visual Studio C++ environment initialized:

```powershell
$env:CMAKE_ARGS = '-DPYPIMS_ENABLE_OPENMP=ON'
python -m pip install .
$env:PYPIMS_DISTRIBUTION = 'cuda12'
$env:PYPIMS_CUDA_ARCHITECTURES = '86-real;86-virtual;120-real;120-virtual'
python -m pip install .
Remove-Item Env:PYPIMS_DISTRIBUTION
pypims-subgrid info
```

The tested research tools are MSVC/CUDA 12.9 on the RTX 5080 workstation and GCC 10.5/CUDA 12.8 on RTX 3090 school nodes. The 0.1.0 Linux wheels passed the symbol checks. Both wheel and conda installations passed on glibc 2.17 with Python 3.10 and 3.11. On the CPU-only node, the 1-thread and 12-thread smoke cases produced byte-identical snapshots, timesteps, gauges and maximum-depth maps. `info` reports actual native paths and hashes. Its `available` value describes importable native code, with `availability_scope=native_module` and `device_probe_performed=false`; it does not assert that a GPU was allocated. The solver checks allocated devices at execution. Portable GNU/Linux wheels explicitly enable `PYPIMS_STATIC_CXX_RUNTIME=ON` at link time and retain the GCC runtime notices; ordinary source builds keep that option off by default. Run outside a source tree to avoid shadowing installed modules.


The Linux conda CUDA target uses `__cuda>=12.2` for the RTX 3090 SASS path; the corresponding accepted research-node record has driver 535.104.05. Windows CUDA packages target `__cuda>=12.9`. These are driver-capability requirements, distinct from the CUDA 12.8/12.9 build toolkits. The Linux 0.1.0 installation tests exercised both single- and dual-GPU runs on two allocated devices with CUDA driver API 12.2. CUDA minor-version compatibility has feature and PTX limits; the compiled sm_86 SASS path is essential on the older driver, while RTX 5080 requires a Blackwell-capable driver. The package does not install or update NVIDIA drivers. See [NVIDIA minor-version compatibility](https://docs.nvidia.com/deploy/cuda-compatibility/minor-version-compatibility.html).

## Synthetic smoke

Choose a new output directory each time. Ratio one tests the ordinary grid; ratio two tests SGS. The expected final depth is 0.01 m, with relative mass residual at most 1e-6.

```bash
pypims-subgrid smoke --backend cpu --threads 4 --ratio 1 --case /work/smoke_cpu_grid
pypims-subgrid smoke --backend cpu --threads 4 --ratio 2 --case /work/smoke_cpu_sgs
pypims-subgrid smoke --backend gpu --devices 0 --ratio 2 --case /work/smoke_gpu
pypims-subgrid smoke --backend mgpu --devices 0 1 --ratio 2 --case /work/smoke_mgpu
```

The workstation has one GPU; run the multi-GPU command only in an allocation with enough devices. Logical device IDs refer to the process-visible allocation. CPU always uses the global domain, not one partition per thread.

## Carlisle runs

Import the frozen bundle and its file-level manifest. It contains `Coarse_25m/input` through `Coarse_200m/input`; fine DEM, HF frames and observations are separate references. Choose one backend per run root, and repeat for 25, 50, 100 and 200 m before full evaluation.

```bash
pypims-subgrid carlisle run --bundle /data/carlisle_inputs --manifest /data/carlisle_inputs/manifest.json --resolution 25 --case /work/carlisle_cpu/Coarse_25m --backend cpu --threads 16
pypims-subgrid carlisle run --bundle /data/carlisle_inputs --manifest /data/carlisle_inputs/manifest.json --resolution 25 --case /work/carlisle_gpu/Coarse_25m --backend gpu --devices 0
pypims-subgrid carlisle run --bundle /data/carlisle_inputs --manifest /data/carlisle_inputs/manifest.json --resolution 25 --case /work/carlisle_mgpu/Coarse_25m --backend mgpu --devices 0 1
```

The default is the complete 245700 s event with 900 s output, CFL 0.0625 and 1000 table levels. `--duration 900` is a smoke run and cannot pass full-event postprocessing. `--prepare-only` checks/imports inputs without computing. Physical DEM, Manning n=0.055, forcing and source masks are retained. The runner refuses existing output directories and duplicate resolutions.

Outputs include `provenance.json`, `output/mass_balance.csv`, state/gauge files and a shared parent `results.json`. CPU also writes `cpu_run_receipt.json`. Multi-GPU outputs are assembled by global cell ownership. Never sum halos or interpret internal interfaces as external boundaries. Preserve the binary and input hashes with every published result.

Windows uses the same executable commands; replace `/data` and `/work` with site-specific paths, such as variables pointing at the input bundle and a fresh F-drive run root. The formal workstation setting is 16 CPU threads. Private host addresses and authentication remain in local site configuration.

## Slurm

Use the CPU/GPU templates in `scripts/`. Request one node and one task; CPU requests 48 CPUs and no GPU. Both hcpu48 and hcpu48y use the same CPU template. The site's incorrect RealMemory value is not a physical-memory measurement; check actual memory, cgroup and affinity inside the allocation. GPU templates request exactly N devices and use allocated logical IDs. Use the literal site partition directive supported by the scheduler wrapper.

```bash
sbatch scripts/carlisle_cpu.slurm
sbatch scripts/carlisle_gpu.slurm
```

Copy a template to a private site file and replace partition, environment, input and output paths. The school acceptance environment uses 48 CPU threads. N GPU is configurable; no cross-node MPI is implemented. Four/eight-GPU mappings have logic tests only until corresponding hardware tests pass.

## Postprocess

Provide the explicit reference manifest described in the [Carlisle contract](carlisle.md). The command requires all four complete events, checks mass, reconstructs fine depth and computes fixed-domain metrics. It does not require the old historical cache.

```bash
pypims-subgrid carlisle postprocess --runs-index /work/carlisle_cpu/results.json --reference-manifest /data/references/reference.json --output /work/analysis_cpu --language both --font-zh /fonts/NotoSansCJKsc-Regular.otf
pypims-subgrid carlisle postprocess --runs-index /work/carlisle_cpu/results.json --reference-manifest /data/references/reference.json --observations-manifest /data/references/observations.json --output /work/analysis_cpu_obs --language both --font-zh /fonts/NotoSansCJKsc-Regular.otf
```

The CJK font may be omitted if a supported Chinese font is installed. Metrics include maximum-depth RMSE/bias/CSI, per-time wet-union metrics, common-domain storage, and all 18 point peaks/times. Paired figures share the same numeric data. Observed-stage metrics are separate and explicitly skipped without an observation manifest.

SGS h is equivalent depth, not fine depth or universally eta−coarse-bed. Reconstruct fine depth as max(eta−fine-DEM,0), with volume-conserving initial reconstruction and missing coverage preserved. The formal maxima use 274 saved snapshots, not the native every-step maximum.

## Source-build allocation

Use `scripts/build_backend.slurm` for compilation and the production templates for simulations. The build environment must already contain CMake, pybind11 2.10.4, setuptools and wheel. CPU compilation requests no GPU and does not load CUDA; CUDA compilation loads its toolkit on the CPU node. These site module names are examples to verify at your site. Use a distinct wheel directory per component.

```bash
export SGS_SOURCE=/work/pypims-subgrid
export SGS_ENV=/work/envs/sgs-build
export SGS_COMPONENT=cpu
export SGS_WHEELHOUSE=/work/wheels/cpu-new
sbatch scripts/build_backend.slurm
export SGS_COMPONENT=cuda12
export SGS_WHEELHOUSE=/work/wheels/cuda-new
sbatch scripts/build_backend.slurm
```

The template creates wheels, not an accepted numerical release. Install the matching CPU and optional CUDA wheels into a prepared runtime environment; recorded native hashes determine which numerical acceptance applies.
