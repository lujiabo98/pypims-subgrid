# Carlisle 数据与评价

[English](carlisle.md) · [操作指南](operations.zh-CN.md)

冻结示例比较独立 5 m HF 与 25/50/100/200 m SGS（5/10/20/40 倍粗化）。事件时长 245700 s，900 s 保存一次共 274 帧，CFL 0.0625，水力表 1000 层，Manning n=0.055，湿阈值 0.03 m，偏差 SG−HF。物理输入、源区范围和观测偏移保持冻结。

| 网格 m | 粗化倍数 | 共同域最大水深 RMSE m | HF 湿区偏差 SG−HF m | 最大淹没范围 CSI |
|---|---:|---:|---:|---:|
| 25 | 5 | 0.149563 | -0.112905 | 0.925269 |
| 50 | 10 | 0.223999 | -0.298982 | 0.882169 |
| 100 | 20 | 0.497515 | -0.791647 | 0.783485 |
| 200 | 40 | 0.765613 | -1.210391 | 0.645789 |

表中给出 SGS 相对 HF 研究基线的误差。[0.1.0 二进制验收](validation.zh-CN.md) 使用相同的冻结输入，在四档 SGS 网格上另行比较 CPU 与 GPU。独立观测水位另行评价，保留其历史高程基准限制。大 DEM、HF 和观测数据不因代码许可而自动可再分发；应单独取得允许使用的数据并核验哈希。仓库合成冒烟无需外部研究数据。

![HF 与四档 SGS 的最大水深](figures/carlisle/maximum_depth.zh-CN.png)

图表共用已验收的 canonical 研究事件 `ngpu-canonical-c6-full`；[数值来源与图件哈希](figures/carlisle/baseline-data.json) 标明其事件身份。

## 输入清单

输入包为 `Coarse_25m/input` 至 `Coarse_200m/input`。清单逐文件记录相对路径及 SHA256。运行器复制前核对所选输入的全部文件，水力表须为 1000 层。每次运行使用新案例目录。

```json
{"files": [{"path": "Coarse_25m/input/mesh/DEM.txt", "sha256": "SHA256_OF_FILE"}]}
```

此为结构示意；真实清单必须覆盖全部输入，包括水力表、场值、驱动及数值配置。

## 参照清单

路径默认相对于清单目录，也可为绝对路径。真实 `hf_frames` 包含 0、900、…、245700 的全部时刻；下方缩略示例不能直接运行。DEM 须为原始 5 m 网格，点文件保留 Name/X/Y 和原 18 个 ID。

```json
{
  "dem": {"path": "geometry/Carlisle_5m.asc", "sha256": "SHA256_OF_FILE"},
  "points": {"path": "geometry/validation_locations.csv", "sha256": "SHA256_OF_FILE"},
  "hf_frames": [{"time_s": 0, "path": "hf/h_0.asc", "sha256": "SHA256_OF_FILE"}]
}
```

评价使用冻结的顶部 600×920 细像元。细水深为 max(eta−细 DEM,0)，初始种子保体积重构，真实缺失域保持缺失，不补齐域外边缘。最大图与 HF 使用相同 274 个保存时刻。原 18 点全部输出水深过程、峰值和峰现时间；图件、数值数组及来源哈希共同导出。

## 可选观测

独立清单包含带哈希的 `stations`（CSV name/X/Y）、`series`（测站名称到带哈希 EA-qualified CSV 的映射）、`time_zero` 和 `datum_offsets_m`。冻结时间原点为 2005-01-07 00:00:00，偏移为 Sheepmount 6.934 m、Botcherby Bridge 12.612 m、Denton Holme 13.326 m。部分偏移来自历史图件，并非认证测站高程调查，观测结论仍以这些偏移为条件。无该清单时明确跳过观测指标。

观测筛选采用包含两端的物理时窗 900–245700 s，先用整数纳秒时长判断，再转换为秒用于插值。源终点 `2005-01-09T20:15:00` 合法。旧 Pandas 1.3.5/NumPy 1.21.6 将其转换为 `245700.00000000003`，浮点上限判断因此漏去该点；Pandas 1.5.3/NumPy 1.24.4 的结果为 `245700.0`。三个测站的样本数由 272 改为 273，整数源时刻不变；共同源时刻的观测值未变，插值后模拟值的最大差为 1.7763568394002505e-15 m。见[时轴转换归因](../validation/observation-time-conversion.json)与[验收解释](validation.zh-CN.md)。

历史观测表保留为 legacy 结果。完整时窗观测水位指标包含全部合法样本，另报共同物理时刻回归；不得为匹配旧表剔除合法终点。Windows 已安装 cp311 C10 的真实数据 CLI 已分别带观测和不带观测通过回归，包括独立纠正终点的观测参照及含 1579 个文件的 SG200 归档语义恢复检查；任务 `sgs-dist-20261122T002016Z` 完成于 `2026-11-22T00:22:13Z`。HF/SG 最大水深、动态及 18 点水深/峰值差为零；CSI 均值汇总及纠正后观测 RMSE/偏差的差分别不超过约 1.11e-16 与 2.22e-16。此项为后处理与归档恢复，没有重新运行求解器。已安装的 0.1.0 Linux CPU 命令行工具也使用 274 个保存时刻通过了两种模式的回归。无观测模式的 5 张表、有观测模式的 7 张表，以及每种模式的 6 个数组，相对冻结参照的最大绝对差均为零。该修正改变观测筛选，不改变物理输入、高程偏移、求解状态或 HF 洪水评分约定。

CPU、单 GPU、N GPU 及双语后处理见[操作命令](operations.zh-CN.md)。博士论文历史 HF−SG 偏差与正式 SG−HF 约定方向相反。

## 其他基线结果

![保存时刻最大水深的 SG 减 HF 误差](figures/carlisle/depth_error.zh-CN.png)

![固定湿阈值下的淹没范围](figures/carlisle/wet_extent.zh-CN.png)

![代表点的细尺度重构水深过程](figures/carlisle/hydrographs.zh-CN.png)

原始点编号保留 "level" 字样，但图中曲线表示重构后的**水深**，不是独立观测水位。[全部 18 点在 HF 和四档 SGS 下的峰值与峰现时间](figures/carlisle/point_peaks.csv) 共用同一事件和数据来源。观测水位评价仍另行报告。
