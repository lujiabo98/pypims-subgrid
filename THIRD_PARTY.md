# Third-party runtime notices / 第三方运行库说明

The original pypims/HiPIMS authors and GPLv3 text are retained in `authors.md` and `LICENSE.txt`. The project license does not replace the notices of its dependencies.

`authors.md` 和 `LICENSE.txt` 保留 pypims/HiPIMS 原作者与 GPLv3 原文。本项目许可不替代依赖库自身的声明。

GNU builds may link libstdc++, libgcc and libgomp. The accompanying GCC Runtime Library Exception is reproduced verbatim in `licenses/GCC-runtime-exception-3.1.txt`, from [GCC 10.5.0 COPYING.RUNTIME](https://github.com/gcc-mirror/gcc/blob/releases/gcc-10.5.0/COPYING.RUNTIME). The GPLv3 text is in `LICENSE.txt`. The explicit `PYPIMS_STATIC_CXX_RUNTIME` build option changes linking, while floating-point compilation options remain unchanged. Binary dependency reports identify the actual linked or bundled runtimes.

GNU 构建可能链接 libstdc++、libgcc 和 libgomp。`licenses/GCC-runtime-exception-3.1.txt` 原样保留上述 GCC 运行库例外声明；GPLv3 原文见 `LICENSE.txt`。显式的 `PYPIMS_STATIC_CXX_RUNTIME` 只改变链接方式，浮点运算编译选项保持不变。二进制依赖报告记录实际链接或捆绑的运行库。

Windows repaired wheels may contain Microsoft C/C++ and OpenMP redistributable DLLs. Their original Microsoft notices and applicable [Visual Studio redistribution terms](https://learn.microsoft.com/en-us/visualstudio/releases/2022/redistribution) remain applicable. CUDA builds use NVIDIA CUDA components; consult the [CUDA Toolkit EULA](https://docs.nvidia.com/cuda/eula/index.html) corresponding to the recorded toolkit version. NVIDIA drivers are installed separately and are not included in this package.

修复后的 Windows wheel 可能包含 Microsoft C/C++ 与 OpenMP 可再分发 DLL；其 Microsoft 原始声明和相应条款继续适用。CUDA 构建使用 NVIDIA CUDA 组件，须对照构建记录中的工具包版本及其原始许可。NVIDIA 驱动另行安装，不包含在本包中。

NumPy, SciPy, pandas, Matplotlib, Rasterio, Fiona and other separately installed dependencies retain their own licenses. The Carlisle DEM, HF reference and observations are independent research data and are not relicensed by the source-code GPL. Dataset availability and provenance are described in `docs/carlisle.md` and its Chinese counterpart.

NumPy、SciPy、pandas、Matplotlib、Rasterio、Fiona 等另行安装的依赖保留自身许可。Carlisle DEM、HF 参照及观测属于独立研究数据，不因源码 GPL 许可而改变其数据许可；获取方式及来源见 Carlisle 双语说明。
