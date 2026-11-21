# 方法、署名与来源

[English](method.zh-CN.md) · [首页](validation.zh-CN.md)

## 目的与程序来源

程序在 pypims/HiPIMS 的粗笛卡尔有限体积网格上加入细地形蓄水和面几何表达，目的是提高计算效率，同时保留部分格内地形信息。源码保留原作者和 GPLv3 声明，扩展由卢家波维护。

继承的求解器与 Python 接口来自 [pypims/pypims](https://github.com/pypims/pypims) 和 [HEMLab/hipims](https://github.com/HEMLab/hipims)。由于本地 SGS 工作树包含未提交和未跟踪改动，另行冻结了完整快照；仅靠上游提交历史不能标识这套研究实现。原始快照和审计分支均在私有研究归档中保留。

## 变量与离散项

| 物理量 | 定义、位置与单位 |
|---|---|
| 粗格面积 | A_c，完整笛卡尔网格面积，m² |
| 储水量 | V(η)=Σ a_k max(η−z_k,0)，格中心，m³ |
| 等效水深 | h=V/A_c，格中心，m |
| 湿面积 | A_w=dV/dη，格中心，m² |
| 动量状态 | hU=M/A_c，格中心，m²/s |
| 速度 | U=hU/h，格内体积加权速度，m/s |
| 面几何 | A_f(η)=Σ Δs_j max(η−z_f,j,0)，m²；W_f=dA_f/dη，m |
| 摩阻水深 | R=V/A_w，宽浅流近似，m |
| 细尺度输出 | d_k=max(η−z_k,0)，m |

面控制高程取相邻细像元高程的较大值。每个 HLLC 问题采用共同湿宽 W*=max(W_L,W_R)，重构水深为 A_L/W*、A_R/W*。这是当前的等效矩形压力近似，不是所有复合断面的精确压力积分。

储水更新使用实际面流量 Q（m³/s）。共享供水格因子 θ=min(1,V/(Δt Σ Q_out)) 限制出流；动量中的压力和床面修正保持配对。v9 对固定 C_f 的隐式摩阻方程使用代数解，其中 C_f=g n²/R^(4/3)。准确求解这个方程，不代表其闭合能够表达任意细尺度速度分布。

水力表使用 float 存储和 CUDA 纹理插值，守恒状态使用 double 运算。查表量化和算术误差分别检查。平底与表顶外延拓使用有效湿面积或蓄水面积；平面湿区周长不作为横断面湿周。

## 实际采用的思想与仅作对照的源码

| 来源及固定核查范围 | 本项目用途 | 未采用内容 |
|---|---|---|
| Casulli；Volp 等 | 储水与水位分离、细几何积分；对照闭合假设 | 完整的半隐式或交错离散 |
| [SFINCS v2.5.0 momentum](https://github.com/Deltares/SFINCS/blob/v2.5.0_Hautacam_release/source/src/sfincs_momentum.f90) 与 [continuity](https://github.com/Deltares/SFINCS/blob/v2.5.0_Hautacam_release/source/src/sfincs_continuity.f90) | 对照湿比例、代表性摩阻与体积反查，研究未解析河曲限制 | 局部惯性公式和拟合曲折率修正 |
| [ADCIRC v56.0.0 subgridLookup.F](https://github.com/adcirc/adcirc/blob/v56.0.0/src/subgridLookup.F) | 对照分别存储的摩阻、湿润/动量和平流查表量 | ADCIRC 有限元系数 |
| [MPAS 固定源码](https://github.com/E3SM-Project/E3SM/blob/fc6adbbd05871042c53c21e294b6ae56a1a25b5c/components/mpas-ocean/src/shared/mpas_ocn_subgrid.F) | 对照 cell/edge/vertex 上的体积、湿比例和阻力 | 海洋分层算子及其闭合 |
| Kennedy 等；Begmohammadi 等 | 解释缺失的闭合和连通信息 | 额外矩、克隆单元或多水位 |
| Kurganov | 分别检验守恒、静水平衡和正性 | 整体替换继承的数值格式 |

SFINCS 论文使用 v2.1.1，核查源码为 v2.5.0，两者分开登记。查阅源码不等于直接移植或方法等价。外部模型不作为 Carlisle 真值。

## 源码对应

| 实现 | 负责内容 |
|---|---|
| [SubGridSampling.py](../pypims/IO/SubGridSampling.py) | 总域几何表与储水反查 |
| [cuda_advection_NSWEs.h](../pypims/lib/include/operators/cuda_advection_NSWEs.h) | 表、状态定义和共享查表 |
| [cuda_advection_NSWEs.cu](../pypims/lib/src/operators/cuda_advection_NSWEs.cu) | 面重构、HLLC 和供水限制 |
| [cuda_friction.cu](../pypims/lib/src/operators/cuda_friction.cu) | v9 隐式摩阻 |
| [cuda_flood_solvers.cu](../pypims/apps/cudaFloodSolversPybind/cuda_flood_solvers.cu) | 加载、时间积分、源项与输出 |

## 结论边界

单一水位不能区分有效水力表相同而格内隔离的水体。相同水量和平均动量不能确定动量二阶矩或非线性摩阻。未解析弯道可同时涉及路径和方向效应。第三轮建立了控制反例和部分 Carlisle 局部响应，但没有给出唯一的全域误差份额。v9 不包含新闭合、独立盆地状态或标定系数。

## 论文

- Casulli (2009; first published online 2008), *A high-resolution wetting and drying algorithm for free-surface hydrodynamics*. https://doi.org/10.1002/fld.1896
- Volp, van Prooijen & Stelling (2013), *A finite volume approach for shallow water flow accounting for high-resolution bathymetry and roughness data*. https://doi.org/10.1002/wrcr.20324
- *Subgrid corrections for the linear inertial equations of a compound flood model – a case study using SFINCS 2.1.1 Dollerup release* (2025). https://doi.org/10.5194/gmd-18-843-2025
- Kennedy et al. (2019), *Subgrid theory for storm surge modeling*. https://doi.org/10.1016/j.ocemod.2019.101491
- Begmohammadi et al. (2021), *Subgrid surface connectivity for storm surge modeling*. https://doi.org/10.1016/j.advwatres.2021.103939
- Kurganov (2018), *Finite-volume schemes for shallow-water equations*. https://doi.org/10.1017/S0962492918000028


## CPU 执行与方法来源

CPU 版本保持上述 v9 方程、变量与 SGS 假设，增加主机数组和 OpenMP 执行。纹理、模长和幂函数兼容计算用于复现已验证 GPU 的有限精度运算，不引入新的输水、河曲或动量闭合系数，也不依赖运行时 GPU。其独立探针、失败记录及适用范围见 [C143 算术说明](validation.zh-CN.md)和 [CPU 发布验收](validation.zh-CN.md)。论文与开源方法引用保持上文的“实际采用／对照／未采用”边界。
