# 工作站与 HPC 操作指南

[English](operations.md) · [首页](../README.zh-CN.md)

## 安装与识别

在 Windows x64 或 Linux x86_64 的 Python 3.10 或 3.11 新环境中，可从 PyPI 安装 0.1.0 二进制包。上游 `pypims` 使用相同的导入名称，须另建环境。

```bash
python -m pip install "pypims-subgrid==0.1.0"
python -m pip install "pypims-subgrid[cuda12]==0.1.0"
pypims-subgrid info
```

本地 wheel 安装将包名替换为 wheel 路径。先安装 CPU wheel，需要 GPU 时再安装同版本 CUDA wheel。已验收二进制 wheel 不需要编译器。首发版本将 rasterio 限制为低于 1.4.4、Pillow 低于 12.3，以便 glibc 2.17 系统使用兼容的二进制依赖，避免意外转入 GDAL 源码编译。CPU 不需要 CUDA 或 NVIDIA 驱动；GPU 需要兼容驱动。CUDA 工具包是编译依赖，不是正常安装已验收 wheel 的必要条件。

Conda 包已发布到 `lujiabo98` 频道的 `main` 标签，依赖由 conda-forge 提供。先安装 CPU 包，需要 GPU 时再安装 CUDA 包。

```bash
conda create -n sgs python=3.11
conda activate sgs
conda install -c lujiabo98 -c conda-forge pypims-subgrid=0.1.0
conda install -c lujiabo98 -c conda-forge pypims-subgrid-cuda12=0.1.0
```

Linux 源码安装，从干净克隆和已准备依赖开始：

```bash
export CMAKE_ARGS="-DPYPIMS_ENABLE_OPENMP=ON"
python -m pip install .
export PYPIMS_DISTRIBUTION=cuda12
export PYPIMS_CUDA_ARCHITECTURES="86-real;86-virtual;120-real;120-virtual"
python -m pip install .
unset PYPIMS_DISTRIBUTION
```

串行 CPU 在 CMAKE_ARGS 中设置 `PYPIMS_ENABLE_OPENMP=OFF`。离线构建先安装兼容依赖及 pybind11 2.10.4，再给 pip 添加 `--no-build-isolation --no-index --no-deps`。CPU 和 CUDA wheel 使用独立构建目录；构建系统选择不同组件缓存，两包拥有不同文件。

Windows PowerShell，先初始化 Visual Studio C++ 环境：

```powershell
$env:CMAKE_ARGS = '-DPYPIMS_ENABLE_OPENMP=ON'
python -m pip install .
$env:PYPIMS_DISTRIBUTION = 'cuda12'
$env:PYPIMS_CUDA_ARCHITECTURES = '86-real;86-virtual;120-real;120-virtual'
python -m pip install .
Remove-Item Env:PYPIMS_DISTRIBUTION
pypims-subgrid info
```

研究版已测试工具链为 RTX 5080 工作站上的 MSVC/CUDA 12.9，以及学校 RTX 3090 节点上的 GCC 10.5/CUDA 12.8。0.1.0 Linux wheel 已通过符号检查，wheel 和 conda 两条路线均在 glibc 2.17、Python 3.10 和 3.11 上通过安装验收。在无 GPU 节点，1 线程与 12 线程小算例的状态快照、时间步、测站和最大水深图逐字节一致。`info` 输出实际原生模块路径与哈希。其 `available` 表示原生代码可导入，`availability_scope=native_module` 且 `device_probe_performed=false`，并不表示已经分配 GPU；求解器在执行时检查分配设备。便携 GNU/Linux wheel 在链接时显式启用 `PYPIMS_STATIC_CXX_RUNTIME=ON` 并保留 GCC 运行库声明；普通源码构建默认关闭该选项。在源码目录外运行，避免遮蔽已安装模块。


Linux conda CUDA 包针对 RTX 3090 SASS 路径使用 `__cuda>=12.2`；对应已验收研究节点记录的驱动为 535.104.05。Windows CUDA 包目标为 `__cuda>=12.9`。这是驱动能力要求，与 CUDA 12.8/12.9 编译工具包版本分别记录。0.1.0 Linux 安装测试在实际分配的两张卡上分别完成了单卡和双卡运行，实测 CUDA 驱动 API 为 12.2。CUDA 次版本兼容存在功能和 PTX 限制，较旧驱动依赖已编译的 sm_86 SASS 路径；RTX 5080 须使用支持 Blackwell 的驱动。安装包不会安装或更新 NVIDIA 驱动。见 [NVIDIA 次版本兼容说明](https://docs.nvidia.com/deploy/cuda-compatibility/minor-version-compatibility.html)。

## 合成冒烟

每次使用新的输出目录。ratio 一测试普通网格，ratio 二测试 SGS。预期最终水深为 0.01 m，相对质量残差不超过 1e-6。

```bash
pypims-subgrid smoke --backend cpu --threads 4 --ratio 1 --case /work/smoke_cpu_grid
pypims-subgrid smoke --backend cpu --threads 4 --ratio 2 --case /work/smoke_cpu_sgs
pypims-subgrid smoke --backend gpu --devices 0 --ratio 2 --case /work/smoke_gpu
pypims-subgrid smoke --backend mgpu --devices 0 1 --ratio 2 --case /work/smoke_mgpu
```

工作站只有一张 GPU；仅在分配到足够设备时执行多 GPU 命令。逻辑设备号对应当前进程可见的分配。CPU 始终使用总域，不按每线程划分 GPU 分区。

## Carlisle 运行

导入冻结输入包及其逐文件清单。包内为 `Coarse_25m/input` 至 `Coarse_200m/input`；细 DEM、HF 序列和观测为独立参照。每个运行根目录选择一种后端，完整评价前重复运行 25、50、100、200 m。

```bash
pypims-subgrid carlisle run --bundle /data/carlisle_inputs --manifest /data/carlisle_inputs/manifest.json --resolution 25 --case /work/carlisle_cpu/Coarse_25m --backend cpu --threads 16
pypims-subgrid carlisle run --bundle /data/carlisle_inputs --manifest /data/carlisle_inputs/manifest.json --resolution 25 --case /work/carlisle_gpu/Coarse_25m --backend gpu --devices 0
pypims-subgrid carlisle run --bundle /data/carlisle_inputs --manifest /data/carlisle_inputs/manifest.json --resolution 25 --case /work/carlisle_mgpu/Coarse_25m --backend mgpu --devices 0 1
```

默认完整事件为 245700 s，900 s 输出，CFL 0.0625，水力表 1000 层。`--duration 900` 为冒烟，不能通过完整事件后处理；`--prepare-only` 仅核查／导入输入。物理 DEM、Manning n=0.055、驱动和源区掩膜保留。运行器拒绝现有目录及重复分辨率。

输出包含 `provenance.json`、`output/mass_balance.csv`、状态／测站文件及父目录统一 `results.json`。CPU 额外输出 `cpu_run_receipt.json`。多 GPU 按全局物理格所有权拼接输出，不重复统计晕区，不把内部接口当外边界。发布结果须保留实际二进制与输入哈希。

Windows 使用相同命令，将 `/data`、`/work` 替换为站点路径，例如指向输入包和新 F 盘运行根目录的变量。正式工作站配置为 16 个 CPU 线程。私有主机地址和认证信息留在本地站点配置中。

## Slurm

使用 `scripts/` 中 CPU／GPU 模板。申请单节点单任务；CPU 申请 48 CPU，不申请 GPU。hcpu48 和 hcpu48y 使用同一 CPU 模板。本站错误的 RealMemory 值不代表实际物理内存；在分配内核查物理内存、cgroup 和亲和性。GPU 模板按 N 精确申请设备，并使用已分配逻辑设备号。调度包装器使用其支持的字面分区指令。

```bash
sbatch scripts/carlisle_cpu.slurm
sbatch scripts/carlisle_gpu.slurm
```

将模板复制为私有站点文件，替换分区、环境、输入和输出路径。学校验收配置为 48 CPU 线程。N GPU 可配置，未实现跨节点 MPI。四／八 GPU 映射在对应硬件验收前仍仅有逻辑测试。

## 后处理

提供 [Carlisle 数据契约](carlisle.zh-CN.md)定义的显式参照清单。命令要求四档完整事件，核查守恒、重构细水深并计算固定域指标，不依赖旧历史缓存。

```bash
pypims-subgrid carlisle postprocess --runs-index /work/carlisle_cpu/results.json --reference-manifest /data/references/reference.json --output /work/analysis_cpu --language both --font-zh /fonts/NotoSansCJKsc-Regular.otf
pypims-subgrid carlisle postprocess --runs-index /work/carlisle_cpu/results.json --reference-manifest /data/references/reference.json --observations-manifest /data/references/observations.json --output /work/analysis_cpu_obs --language both --font-zh /fonts/NotoSansCJKsc-Regular.otf
```

已安装受支持中文字体时可省略字体路径。指标包括最大水深 RMSE／偏差／CSI、逐时湿域并集指标、共同域储水及完整 18 点峰值／峰现时间。双语图共用相同数值数据。观测水位指标单列，无观测清单时明确跳过。

SGS h 为等效水深，不能当作细水深，也不能普遍当作 eta−粗床高。细水深为 max(eta−细 DEM,0)，初始状态保体积重构，域外缺失保持缺失。正式最大图使用 274 个保存时刻，不替代为原生每步最大值。

## 源码构建作业

使用 `scripts/build_backend.slurm` 编译，使用生产模板运行模拟。构建环境须预装 CMake、pybind11 2.10.4、setuptools 和 wheel。CPU 编译不申请 GPU，也不加载 CUDA；CUDA 编译在 CPU 节点加载工具包。模块名是站点示例，使用前核实。每个组件使用独立的 wheel 输出目录。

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

该模板生成 wheel，不代表数值正式验收。将配套 CPU 及可选 CUDA wheel 安装到已准备的运行环境；以实际原生哈希确认适用的验收证据。
