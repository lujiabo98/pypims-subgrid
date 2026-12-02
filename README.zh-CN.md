# pypims-subgrid

[English](README.md)

由卢家波维护的 [pypims](https://github.com/pypims/pypims) / [HiPIMS](https://github.com/HEMLab/hipims) 独立 GPLv3 扩展。程序利用细地形构建随水位变化的蓄水量和面几何，在粗有限体积网格上计算。显式 CPU/OpenMP、单 GPU 和单节点 N GPU 接口共用已验收的 SGS 方法，保留原作者署名。

## 发布状态

0.1.0 的 CPU/OpenMP 和 CUDA 二进制已通过 Windows 与 Linux 干净环境安装及 Carlisle 完整事件验收。[发行包验收清单](packaging/acceptance.json) 列出 8 个 wheel、8 个 conda 包及 1 个源码包的 SHA-256。0.1.0 已在 PyPI 和 lujiabo98 的 conda 频道发布。[PyPI CPU 包](https://pypi.org/project/pypims-subgrid/0.1.0/) · [PyPI CUDA 包](https://pypi.org/project/pypims-subgrid-cuda12/0.1.0/) · [Conda CPU 包](https://anaconda.org/lujiabo98/pypims-subgrid) · [Conda CUDA 包](https://anaconda.org/lujiabo98/pypims-subgrid-cuda12)

## 安装

在 Python 3.10 或 3.11 的新环境中，按需选择 CPU 包或 CUDA 12 扩展。

```bash
python -m pip install "pypims-subgrid==0.1.0"
python -m pip install "pypims-subgrid[cuda12]==0.1.0"
```

第一条安装 CPU/OpenMP；第二条额外安装同版本 CUDA 后端。CUDA 调用需要受支持的 NVIDIA 驱动，CPU 调用不初始化 CUDA。同一环境不要再安装上游 `pypims`，因为两个项目都使用 `pypims` 导入名称。

源码构建及当前产物可用性见[操作指南](docs/operations.zh-CN.md)。首批 wheel 目标为 Windows x64、Linux x86_64，Python 3.10/3.11；CUDA 目标为 RTX 3090/5080。其他硬件与 Python 版本须另行验证。

```python
from pypims import IO, flood
print(flood.backend_info("cpu"))
flood.run_cpu(case_dir, num_threads=16)
flood.run(case_dir)
flood.run_mgpus(case_dir)
```

每个已准备案例显式选择一种后端。CPU 线程不对应 GPU 分区；N GPU 使用已分配逻辑设备，不固定为两张卡。

## Carlisle 研究基准

已验收研究基线以 5 m HF 模拟与四档 SGS 对照，时段为 245700 s。所有行使用相同的 CFL 0.0625、1000 层水力表、Manning n=0.055、600×920 像元共同物理评价域和 0.03 m 湿阈值。下表给出相对 5 m HF 模拟的误差。[0.1.0 验收结果](docs/validation.zh-CN.md) 另列各后端在相同冻结输入下的一致性。

| 网格 / m | 粗化倍数 | 最大水深 RMSE / m | CSI |
|---|---:|---:|---:|
| 25 | 5 | 0.149563 | 0.925269 |
| 50 | 10 | 0.223999 | 0.882169 |
| 100 | 20 | 0.497515 | 0.783485 |
| 200 | 40 | 0.765613 | 0.645789 |

![HF 与四档 SGS 的最大水深图](docs/figures/carlisle/maximum_depth.zh-CN.png)

[完整双语示例](docs/carlisle.zh-CN.md) 同时提供 SG−HF 偏差、范围及误差图、过程线、全部 18 点峰值和数据／图件哈希。粗化以细节换取计算效率；这些分数没有通过拟合糙率、驱动或修正系数获得。

## 方法参考

蓄水与细几何概念参考 Casulli 的 [*A high-resolution wetting and drying algorithm for free-surface hydrodynamics*](https://doi.org/10.1002/fld.1896)，以及 Volp 等的 [*A finite volume approach for shallow water flow accounting for high-resolution bathymetry and roughness data*](https://doi.org/10.1002/wrcr.20324)。[方法／源码对应说明](docs/method.zh-CN.md) 区分实际采用的概念与 SFINCS、ADCIRC、MPAS 的对照，列出版本及限制；本扩展不以这些其他求解器的方程替换自身有限体积方程。

## 使用与复现

- [工作站／HPC 安装、运行与后处理](docs/operations.zh-CN.md)
- [方法、变量、来源和限制](docs/method.zh-CN.md)
- [Carlisle 参照及数据契约](docs/carlisle.zh-CN.md)
- [数值与发行包验收](docs/validation.zh-CN.md)

SGS 中 `h=V/A_coarse` 为等效水深，细水深由水位和细 DEM 重构。粗化可能丢失连通性、路径长度和速度分布信息。CPU/GPU 一致性及 HF 比较不构成独立观测验证。

[GPLv3](LICENSE.txt) · [作者](authors.md)
