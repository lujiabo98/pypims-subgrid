# 工作站与 HPC 操作指南

[English](operations.md) · [首页](../README.zh-CN.md)

在 Windows 或 Linux 上首次安装和运行，请先看 [CPU 快速上手](../README.zh-CN.md#cpu-快速上手)。已有地形和驱动数据时，可按[自定义案例指南](custom-case.zh-CN.md)建立案例。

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

激活已安装软件包的环境，在仓库之外的可写目录运行。每次使用新的案例目录。`ratio=1` 测试普通网格，`ratio=2` 测试亚网格。两项 CPU 测试见 [CPU 快速上手](../README.zh-CN.md#cpu-快速上手)。安装 CUDA 扩展后，按实际分配选择单卡或多卡测试。

```bash
pypims-subgrid smoke --backend gpu --devices 0 --ratio 2 --case smoke-gpu
pypims-subgrid smoke --backend mgpu --devices 0 1 --ratio 2 --case smoke-mgpu
```

查看 `smoke.json` 中的 `"passed": true`。相对于预期 0.01 m 的最终水深误差与相对质量残差均须不超过 `1e-6`。GPU 编号是当前进程可见设备的逻辑编号。多卡测试使用单个节点，且须分配命令所需的可见设备数。

## Python 降雨示例

在快速上手所用的工作目录和虚拟环境中，下载并运行 0.1.0 的示例。脚本会生成细 DEM，通过 `IO.InputHipims` 写入亚网格输入，再调用 CPU 求解器。源码展示了粗化倍数、边界、降雨、时段和测点的配置方式。[示例源码](../examples/sgs/rain_basin.py)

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

脚本会打印相对于预期 0.01 m 的最大水深误差，并将最终水深栅格写入 `rain-basin-cpu/output/h_100.asc`。如需先检查输入，在命令末尾添加 `--prepare-only` 并使用新案例目录。生成的求解器输入位于案例的 `input/` 目录。

## 常见问题

- **找不到包或命令。** 使用软件包所在环境的解释器或可执行文件。`pypims-subgrid info` 会列出实际原生模块路径和哈希。如果载入了源码目录中的模块或上游 `pypims`，请到源码目录之外运行，并在干净环境重装。
- **能导入 GPU 后端，但求解启动失败。** 核对配套 CUDA 扩展是否已安装，以及作业是否能看到分配的设备，再用逻辑设备 `0` 跑单卡冒烟。`info` 检查原生模块能否导入，冒烟测试会实际使用已分配的设备。
- **案例目录已存在。** 给 `--case` 指定新目录，保留原输出便于对比。

## Carlisle 运行

以下命令需要另行取得冻结输入包及逐文件 SHA-256 清单。公开仓库与 0.1.0 发布资产提供基准文档和软件包。运行前须取得有权使用的数据并按要求提供清单。数据包包含 `Coarse_25m/input` 至 `Coarse_200m/input`。完整评价还需单独的细 DEM、HF 序列和评价点文件，观测为可选项。每个运行根目录选择一种后端，完整评价前运行四档网格。[Carlisle 数据要求](carlisle.zh-CN.md#输入清单)

```bash
pypims-subgrid carlisle run --bundle /data/carlisle_inputs --manifest /data/carlisle_inputs/manifest.json --resolution 25 --case /work/carlisle_cpu/Coarse_25m --backend cpu --threads 16
pypims-subgrid carlisle run --bundle /data/carlisle_inputs --manifest /data/carlisle_inputs/manifest.json --resolution 25 --case /work/carlisle_gpu/Coarse_25m --backend gpu --devices 0
pypims-subgrid carlisle run --bundle /data/carlisle_inputs --manifest /data/carlisle_inputs/manifest.json --resolution 25 --case /work/carlisle_mgpu/Coarse_25m --backend mgpu --devices 0 1
```

默认完整事件为 245700 s，900 s 输出，CFL 0.0625，水力表 1000 层。`--duration 900` 为冒烟，不能通过完整事件后处理；`--prepare-only` 仅核查／导入输入。物理 DEM、Manning n=0.055、驱动和源区掩膜保留。运行器拒绝现有目录及重复分辨率。

输出包含 `provenance.json`、`output/mass_balance.csv`、状态／测站文件及父目录统一 `results.json`。CPU 额外输出 `cpu_run_receipt.json`。多 GPU 按全局物理格所有权拼接输出，不重复统计晕区，不把内部接口当外边界。发布结果须保留实际二进制与输入哈希。

Windows 使用相同的可执行命令，将 `/data`、`/work` 替换为 PowerShell 可访问的路径。带空格的路径须加引号。按本次运行可用的 CPU 资源设置 `--threads`。工作站验收使用了 16 个线程。

## Slurm

CPU 和 GPU 模板均在单节点单任务内运行 Carlisle 的四档网格。请复制所需模板，按集群配置设置分区、时限、CPU 资源和独占选项。CPU 模板用 `SLURM_CPUS_PER_TASK` 设置 OpenMP 线程，无需申请 GPU。GPU 模板须按需要申请设备数，如设置了 `SGS_GPUS`，其值须与实际分配一致。模板使用 `CUDA_VISIBLE_DEVICES` 所对应的逻辑设备号。[CPU 模板](../scripts/carlisle_cpu.slurm) · [GPU 模板](../scripts/carlisle_gpu.slurm)

将调整后的脚本按下列名称保存，再从脚本所在目录提交。`SGS_ENV` 指向已安装的运行环境前缀，`SGS_BUNDLE` 指向包含 `manifest.json` 的输入目录，`SGS_OUTPUT` 为每种后端各自的新运行根目录。下列 GPU 命令以双卡为例。

```bash
export SGS_ENV=/work/envs/sgs
export SGS_BUNDLE=/data/carlisle_inputs
SGS_OUTPUT=/work/runs/carlisle_cpu sbatch ./carlisle_cpu_site.slurm
SGS_OUTPUT=/work/runs/carlisle_gpu SGS_GPUS=2 sbatch ./carlisle_gpu_site.slurm
```

公开模板默认值来自河海大学验收配置。CPU 验收使用 `hcpu48` 或 `hcpu48y` 分区的 48 线程，双卡 GPU 模板示例使用 `hgpu2`。在实际分配内核查可用内存与 CPU 亲和性。多卡运行限于单节点。完整事件证据覆盖单卡和双卡，四卡和八卡已有分区逻辑测试。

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
