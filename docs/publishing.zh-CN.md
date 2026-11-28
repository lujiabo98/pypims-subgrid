# 维护者发布顺序

[English](publishing.md) · [操作手册](operations.zh-CN.md)

安装、数值验收和归档恢复通过前，候选仓库保持私有。已有账号不表示项目已上传。

| 注册表 | 项目 | 工作流 | 环境 |
|---|---|---|---|
| TestPyPI | pypims-subgrid | publish.yml | testpypi |
| TestPyPI | pypims-subgrid-cuda12 | publish-cuda.yml | testpypi |
| PyPI | pypims-subgrid | publish.yml | pypi |
| PyPI | pypims-subgrid-cuda12 | publish-cuda.yml | pypi |

GitHub owner 为 `lujiabo98`。TestPyPI Pending Publisher 当前指向 `pypims-subgrid-public-staging`；正式发布绑定最终的 `pypims-subgrid` 仓库。不同新项目使用不同工作流文件。仓库改名后重新核对绑定。PyPI 和 TestPyPI 的账号与发布记录分别配置；注册表 API token 不保存在源码中。

工作流先核验完整验收清单，再只暂存对应项目的文件。CPU 与 CUDA 发行包分别拥有独立导入文件。发布附原始 GPL 许可和对应源码分发包。修复后的 wheel 哈希与原生二进制哈希分别记录；将相同原生二进制包装为 conda 不能替代干净安装测试。

其中 8 个 wheel 和 1 个源码包逐件从 TestPyPI 的项目索引和文件地址下载。Ubuntu 3.11 另建独立 CPU 环境，从已核验的源码包安装并运行普通网格与亚网格检查。8 个 conda 包从 test 标签安装。四项矩阵作业共产生 13 份收据，覆盖全部 17 件发行包。

测试上传完成后，运行 `verify-test-registries.yml`。正式 PyPI 和 conda main 作业通过 `test_registry_run_id` 接收该成功运行的编号，并用同一份已验收产物的哈希核对 Windows/Linux 与两档 Python 的四项作业。

Conda 使用 `lujiabo98`，先发布 test label，之后发布 main label。`publish-conda.yml` 从受保护的 `anaconda` 环境获取 `ANACONDA_API_TOKEN`。通过 GitHub secret 设置限定权限的发布凭据，不写入被跟踪文件。Conda 构建重新生成可重定位的命令入口，测试原生后端发现与已安装命令。 当前私有暂存仓库为 [lujiabo98/pypims-subgrid-public-staging](https://github.com/lujiabo98/pypims-subgrid-public-staging)。在 Anaconda.org 的 Settings → Access 创建有名称、API 读写权限和有效期的 token，再直接保存到 GitHub Settings → Environments → anaconda → Environment secrets，名称为 `ANACONDA_API_TOKEN`，不把值发送到对话。这些权限覆盖账号 API 操作；Anaconda.org 不会强制将 token 限于这两个包名。工作流另外限制账号、验收产物哈希及上传目标。见[令牌设置说明](https://continuumio-docs.readthedocs-hosted.com/anacondaorg/user-guide/work-with-accounts/)和[包级权限限制](https://conda-forge.org/docs/maintainer/infrastructure/)。

通过验收后，在新环境从实际注册表下载安装验证。随后将原研究仓库改名为私有归档，将干净仓库切换到正式公开名称，并绑定正式发布者。对 conda 测试频道的每个已验收文件核对 SHA-256 后，给同一个文件添加 main 标签。保留 test 标签供复现。失败对照及现场原始证据保留在私有归档。归档哈希与恢复评价通过后再开始清理。
