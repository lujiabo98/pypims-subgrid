# 用自己的 DEM 和边界条件建立二维洪水模型

[English](custom-case.md) · [安装与运行](operations.zh-CN.md) · [示例文件](../examples/custom_case/)

本教程使用正式版 `pypims-subgrid 0.1.0` 的 CPU 接口。先用自动生成的斜坡河谷跑通建模流程，再把高程、入流、进出口和测站替换成自己的数据。例程涵盖一段沿网格轴的直线流量进口、一段自由出流边界和封闭的其余边界。

## 1. 运行合成案例

按[快速入门](../README.zh-CN.md#cpu-快速上手)安装 CPU 包，在同一工作目录克隆仓库并运行以下三条命令。使用已经启用的 Python 环境，或者把 `python` 换成虚拟环境中解释器的路径。运行时留在仓库的父目录，避免源码遮蔽已安装的模块。每个 `--case` 都指向尚未创建的目录。

```text
git clone https://github.com/lujiabo98/pypims-subgrid.git
python pypims-subgrid/examples/custom_case/run.py --case valley_sgs --ratio 2 --threads 4
python pypims-subgrid/examples/custom_case/run.py --case valley_regular --ratio 1 --threads 4
```

示例在 120 m × 80 m 的域上使用 5 m 细 DEM。`--ratio 1` 直接在 5 m 网格计算，`--ratio 2` 使用 10 m 计算网格和 5 m 地形水力表。两次计算采用相同的进口流量过程线，通过西侧 60 m 宽的进口输入流量，东侧 60 m 宽的出口允许自由出流。示例运行 300 s，每 30 s 保存栅格。初始水深设置为 0.15 m，在 SGS 中表示等效水深。

## 2. 替换为自己的数据

复制示例的 [config.json](../examples/custom_case/config.json) 和 [inflow.csv](../examples/custom_case/inflow.csv) 到自己的输入目录。配置中的相对路径以 JSON 所在目录为准。将 `dem` 从 `null` 改为实际 DEM 文件名，例如 `dem.asc`。`null` 会启用合成地形。

| 配置项 | 准备方法 |
| --- | --- |
| `dem`、`crs`、`vertical_datum` | 使用米制投影坐标、正方形像元的 Arc ASCII Grid（`.asc`）。核对高程单位、垂直基准、像元大小、左下角原点和 NoData。`crs` 和 `vertical_datum` 写入记录，坐标转换和高程换算在建模前完成。 |
| `inlet_extent`、`outlet_extent` | 每段用矩形框的两个对角点 `[[xmin,ymin],[xmax,ymax]]` 选取边界格。两段应互不重叠，各自选中预期的有效边界格。坐标与 DEM 使用同一投影。 |
| `inlet_direction_xy` | 进口沿网格轴的内法向。西边界向东输入用 `[1,0]`，东边界向西用 `[-1,0]`，南边界向北用 `[0,1]`，北边界向南用 `[0,-1]`。 |
| `inflow` | CSV 两列为 `time_s,discharge_m3_s`，时间从 0 s 开始严格递增并覆盖整个模拟，流量为非负的总入流量，单位为 m³/s。 |
| `gauges` | 填写一个或多个 `[x,y]` 坐标，位于域内且避开 NoData。 |
| `manning`、`initial_depth_m` | 示例采用统一 Manning 糙率和统一初始水深。准备真实初始条件时，按网格类型分别理解物理水深和等效水深。 |
| `end_time_s`、`output_interval_s`、`ratio` | 将时长设为输出间隔的整数倍。教程支持 `ratio=1` 和 `ratio=2`，命令行的 `--ratio` 可以覆盖配置，未设置时默认为 2。 |

先检查细 DEM 的行列数能被粗化倍数整除，最好在 GIS 中叠置进口、出口和测站检查范围。通用 SGS 预处理会裁去无法组成完整粗格的边缘细像元。本脚本会提前报错，要求先对齐栅格范围。它把原始 DEM 复制到案例目录，再生成粗格 DEM 和水力表，方便对照并复跑。

入流文件可按以下格式填写，使用自己的过程线数据。

```csv
time_s,discharge_m3_s
0,0.5
60,1.2
150,1.2
240,0.5
300,0.5
```

脚本按所选进口面的总宽度 `L` 把 `Q` 换算为单位宽流量 `Q/L`（m²/s），再按内法向分解为 `hU` 的两个分量。边界的数值通量还取决于流动状态，请在质量账本中核对实际累计入流。真实事件的出口若为给定水位过程线或其他控制条件，应在 `IO.InputHipims.set_boundary_condition` 中设置与场地相符的边界。 [边界接口](../pypims/IO/InputHipims.py#L229)

```text
python pypims-subgrid/examples/custom_case/run.py --config my_inputs/config.json --case my_event_sgs --threads 4
```

## 3. 核对输出和质量收支

| 文件 | 内容和检查方法 |
| --- | --- |
| `summary.json`、`case_config.json` | 核对实际后端、网格倍数、选中的边界格数、复制后的输入路径、结束时间和质量收支。 |
| `output/h_300.asc`、`output/eta_300.asc` | 300 s 时的计算格水深和水位，单位为 m。普通网格的 `h` 是物理水深，SGS 的 `h=V/A_coarse` 是等效水深。`eta` 与 DEM 须采用同一高程基准。 |
| `output/fine_depth_300.asc` | 将末时刻粗格内的 `eta` 映射到各自细像元，计算 `max(eta − z_fine, 0)` 并保留原 NoData。结果是粗格内共水位假设下的末时刻细水深图。计算事件最大水深时，应逐个保存时刻重构后取最大值，并记录采用的保存间隔。 |
| `output/eta_gauges.dat`、`output/h_gauges.dat` | 首列为自模拟开始起算的秒数，后续列对应配置中的各测站。CPU 原生测站在首步后写出，此后每隔 100 个自适应求解步写出，实际时标与栅格保存时标分别读取。 |
| `output/mass_balance.csv` | 使用写入 `input/audit_mass_balance.enabled` 的方式开启。核对初末蓄量、实际累计入流和出流以及残差。先确认终点和通量方向，再判断收支是否合理。 |

在 Windows CPU 的正式版实测中，两次合成计算均到达 300 s，实际累计入流和出流均为正，相对质量残差均小于 `1e-6`。普通网格和 SGS 的实测末时刻细水深最大值分别约为 0.295 m 和 0.267 m。这个案例可用来检查建模流程和收支。应用到实际洪水时，还应核对驱动数据、糙率、边界条件、网格敏感性以及可用的独立观测。 [示例脚本](../examples/custom_case/run.py) · [数值验收说明](validation.zh-CN.md)
