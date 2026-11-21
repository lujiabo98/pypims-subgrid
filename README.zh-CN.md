# pypims-subgrid

[English](README.md)

由卢家波维护的 [pypims](https://github.com/pypims/pypims) / [HiPIMS](https://github.com/HEMLab/hipims) 独立 GPLv3 扩展。程序利用细地形构建随水位变化的蓄水量和面几何，在粗有限体积网格上计算。显式 CPU/OpenMP、单 GPU 和单节点 N GPU 接口共用已验收的 SGS 方法，保留原作者署名。

## 发布状态

数值基线为已验收研究版 `sgs-v9-cpu`。当前干净的 `0.1.0` 发行版本正在验收：注册表安装包及新二进制须通过各自关卡后才发布。完整私有研究历史另行归档。构建成功不等同于完整事件验收。

## 安装

使用 Python 3.10 或 3.11 的新环境。以下为正式发布后的目标注册表安装命令：

```bash
python -m pip install pypims-subgrid
python -m pip install "pypims-subgrid[cuda12]"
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

## 使用与复现

- [工作站／HPC 安装、运行与后处理](docs/operations.zh-CN.md)
- [方法、变量、来源和限制](docs/method.zh-CN.md)
- [Carlisle 参照及数据契约](docs/carlisle.zh-CN.md)
- [数值与发行包验收](docs/validation.zh-CN.md)

SGS 中 `h=V/A_coarse` 为等效水深，细水深由水位和细 DEM 重构。粗化可能丢失连通性、路径长度和速度分布信息。CPU/GPU 一致性及 HF 比较不构成独立观测验证。

[GPLv3](LICENSE.txt) · [作者](authors.md)
