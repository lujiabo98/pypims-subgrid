# Workstation and HPC operations

[简体中文](operations.zh-CN.md) · [Home](../README.md)

To install the CPU package and run the first model on Windows or Linux, start with the [CPU quick start](../README.md#quick-start-on-cpu). To set up a case from your own terrain and forcing, see the [custom case guide](custom-case.md).

## Install and identify

Install the 0.1.0 binaries from PyPI in a new Python 3.10 or 3.11 environment on Windows x64 or Linux x86_64. Upstream `pypims` uses the same import name and requires a separate environment.

```bash
python -m pip install "pypims-subgrid==0.1.0"
python -m pip install "pypims-subgrid[cuda12]==0.1.0"
pypims-subgrid info
```

For local wheels, replace the package name with the wheel path. Install the CPU wheel first, followed by the matching-version CUDA wheel when required. No compiler is needed for accepted binary wheels. The initial release limits rasterio to versions below 1.4.4 and Pillow below 12.3 so that installation on glibc 2.17 can use its compatible binary wheels instead of unexpectedly compiling GDAL. CPU requires neither CUDA nor an NVIDIA driver; GPU requires a compatible driver. CUDA toolkits are build-time requirements, not required for normal accepted-wheel installation.

Conda packages are available from the `main` label of the `lujiabo98` channel, with dependencies from conda-forge. Install the CPU package first, then add the CUDA package if needed.

```bash
conda create -n sgs python=3.11
conda activate sgs
conda install -c lujiabo98 -c conda-forge pypims-subgrid=0.1.0
conda install -c lujiabo98 -c conda-forge pypims-subgrid-cuda12=0.1.0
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

Run the commands from a writable directory outside the repository, with the package environment active. Use a new case directory for each run. Ratio 1 tests the ordinary grid and ratio 2 tests SGS. Both CPU cases are in the [CPU quick start](../README.md#quick-start-on-cpu). After installing the CUDA add-on, choose the single-GPU or multi-GPU smoke command that matches your allocation.

```bash
pypims-subgrid smoke --backend gpu --devices 0 --ratio 2 --case smoke-gpu
pypims-subgrid smoke --backend mgpu --devices 0 1 --ratio 2 --case smoke-mgpu
```

Check `smoke.json` for `"passed": true`. Both the final depth error relative to 0.01 m and the relative mass residual must be at most `1e-6`. GPU device IDs are logical IDs within the process-visible allocation. Multi-GPU uses one node and needs the stated number of visible devices.

## Python rainfall example

From the working directory and virtual environment created in the quick start, download and run the example for version 0.1.0. It generates a fine DEM, writes SGS inputs with `IO.InputHipims`, and runs the CPU solver. The source shows how to set the grid ratio, boundary, rainfall, runtime and gauge. [Example source](../examples/sgs/rain_basin.py)

**Windows PowerShell**

```powershell
Invoke-WebRequest -Uri 'https://raw.githubusercontent.com/lujiabo98/pypims-subgrid/v0.1.0/examples/sgs/rain_basin.py' -OutFile rain_basin.py
& .\.venv\Scripts\python.exe rain_basin.py --backend cpu --threads 4 --case rain-basin-cpu
```

**Linux**

```bash
curl -fsSL https://raw.githubusercontent.com/lujiabo98/pypims-subgrid/v0.1.0/examples/sgs/rain_basin.py -o rain_basin.py
./.venv/bin/python rain_basin.py --backend cpu --threads 4 --case rain-basin-cpu
```

The script prints the maximum error against the expected depth of 0.01 m and writes the final depth raster to `rain-basin-cpu/output/h_100.asc`. To inspect the inputs before solving, append `--prepare-only` and use a new case directory. The prepared inputs are under the case's `input/` directory.

## Troubleshooting

- **Package or CLI cannot be found.** Use the interpreter or executable inside the environment that received the package. `pypims-subgrid info` prints the actual native module path and hash. If it picks up a source checkout or upstream `pypims`, run outside the checkout and reinstall into a clean environment.
- **GPU backend imports but fails at startup.** Verify both the matching CUDA add-on and a device visible to the job, then try the single-GPU smoke with logical device `0`. `info` verifies native module import. The smoke run exercises the allocated device.
- **Case directory already exists.** Supply a new `--case` path and keep the earlier results for comparison.

## Carlisle runs

The commands below require a separately obtained frozen input bundle and its file-level SHA-256 manifest. The public repository and 0.1.0 release assets provide the benchmark documentation and model distribution. Obtain the required data with permission and follow the manifest format before running the case. The bundle contains `Coarse_25m/input` through `Coarse_200m/input`. Full evaluation also requires independent reference files for the fine DEM, HF frames and evaluation points. Observations are optional. Choose one backend per run root and run all four resolutions for full evaluation. [Carlisle data requirements](carlisle.md#input-manifest)

```bash
pypims-subgrid carlisle run --bundle /data/carlisle_inputs --manifest /data/carlisle_inputs/manifest.json --resolution 25 --case /work/carlisle_cpu/Coarse_25m --backend cpu --threads 16
pypims-subgrid carlisle run --bundle /data/carlisle_inputs --manifest /data/carlisle_inputs/manifest.json --resolution 25 --case /work/carlisle_gpu/Coarse_25m --backend gpu --devices 0
pypims-subgrid carlisle run --bundle /data/carlisle_inputs --manifest /data/carlisle_inputs/manifest.json --resolution 25 --case /work/carlisle_mgpu/Coarse_25m --backend mgpu --devices 0 1
```

The default is the complete 245700 s event with 900 s output, CFL 0.0625 and 1000 table levels. `--duration 900` is a smoke run and cannot pass full-event postprocessing. `--prepare-only` checks/imports inputs without computing. Physical DEM, Manning n=0.055, forcing and source masks are retained. The runner refuses existing output directories and duplicate resolutions.

Outputs include `provenance.json`, `output/mass_balance.csv`, state/gauge files and a shared parent `results.json`. CPU also writes `cpu_run_receipt.json`. Multi-GPU outputs are assembled by global cell ownership. Never sum halos or interpret internal interfaces as external boundaries. Preserve the binary and input hashes with every published result.

On Windows, use the same executable commands and replace `/data` and `/work` with paths accessible to PowerShell. Quote any path containing spaces. Set `--threads` to the CPU capacity available for your run. The workstation acceptance run used 16 threads.

## Slurm

The CPU and GPU templates run all four Carlisle resolutions on one node with one task. Copy the template for your backend and adjust the partition, time limit, CPU allocation and exclusivity to match your cluster. The CPU template uses `SLURM_CPUS_PER_TASK` for OpenMP and does not request a GPU. In the GPU template, adjust the Slurm GPU request for the exact number of devices and ensure `SGS_GPUS`, if set, matches that number. The template uses the logical device IDs within `CUDA_VISIBLE_DEVICES`. [CPU template](../scripts/carlisle_cpu.slurm) · [GPU template](../scripts/carlisle_gpu.slurm)

After saving each customized script under the name shown below, submit from the directory containing that script. Set `SGS_ENV` to the installed runtime prefix, `SGS_BUNDLE` to the input directory containing `manifest.json`, and `SGS_OUTPUT` to a fresh run root per backend. The GPU command below illustrates a two-device job.

```bash
export SGS_ENV=/work/envs/sgs
export SGS_BUNDLE=/data/carlisle_inputs
SGS_OUTPUT=/work/runs/carlisle_cpu sbatch ./carlisle_cpu_site.slurm
SGS_OUTPUT=/work/runs/carlisle_gpu SGS_GPUS=2 sbatch ./carlisle_gpu_site.slurm
```

The published template defaults are from the Hohai University acceptance runs. The CPU runs used 48 threads on `hcpu48` or `hcpu48y`, and the dual-GPU template shows `hgpu2`. Check memory and CPU affinity inside your allocation. Multi-GPU execution is confined to one node. The full-event evidence covers one and two GPUs, with four- and eight-GPU mappings covered by logic tests.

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
