# Maintainer publication sequence

[简体中文](publishing.zh-CN.md) · [Operations](operations.md)

Version 0.1.0 is published on PyPI and the `lujiabo98` conda channel. The [acceptance manifest](../packaging/acceptance.json) records the SHA-256 of every file in the release.

| Registry | Project | Workflow | Environment |
|---|---|---|---|
| TestPyPI | pypims-subgrid | publish.yml | testpypi |
| TestPyPI | pypims-subgrid-cuda12 | publish-cuda.yml | testpypi |
| PyPI | pypims-subgrid | publish.yml | pypi |
| PyPI | pypims-subgrid-cuda12 | publish-cuda.yml | pypi |

For each PyPI project, bind the corresponding workflow and environment to the public repository `lujiabo98/pypims-subgrid`. TestPyPI and PyPI maintain separate trusted publisher records. Verify the owner, repository, workflow and environment after any rename.

The workflows validate the complete acceptance manifest before staging only the corresponding project's files. CPU and CUDA distributions own separate import files. The original GPL license and matching source distribution accompany the release. Record repaired wheel hashes and native hashes separately; wrapping an unchanged native binary in conda does not replace the clean-install test.

For 0.1.0, four Windows/Linux jobs on Python 3.10 and 3.11 produced 13 receipts covering all 17 files. They downloaded eight wheels and the sdist from TestPyPI and installed eight conda packages from the test label. Ubuntu with Python 3.11 installed the sdist in a separate CPU environment and ran the ordinary-grid and subgrid controls. [Test registry verification](https://github.com/lujiabo98/pypims-subgrid/actions/runs/46805354386)

After the test uploads, run `verify-test-registries.yml`. The production PyPI and conda main jobs take its successful run ID as `test_registry_run_id` and check all four Windows/Linux and Python matrix jobs against the same accepted artifact hashes.

Conda uses `lujiabo98`, initially the test label and then the main label. `publish-conda.yml` obtains `ANACONDA_API_TOKEN` from the protected `anaconda` environment. Configure the scoped publication credential through GitHub's secret settings, never through a tracked file. Conda builds regenerate the console entry point for relocation and test both native discovery and the installed command. On Anaconda.org, use Settings → Access to create a named token with API read/write scopes and an expiry, then save it directly under GitHub Settings → Environments → anaconda → Environment secrets as `ANACONDA_API_TOKEN`. Do not send its value in chat. These scopes cover account API operations; Anaconda.org does not enforce a restriction to just these two package names. The workflow separately restricts the owner, accepted artifact hashes and upload targets. See the [token settings documentation](https://continuumio-docs.readthedocs-hosted.com/anacondaorg/user-guide/work-with-accounts/) and [package-scope limitation](https://conda-forge.org/docs/maintainer/infrastructure/).

For conda promotion, verify each test-label file against the accepted SHA-256, then apply the main label to the same file. Retain the test label for reproducibility. Keep raw site evidence and failed controls in the private archive. Cleanup requires verified archive hashes and a successful recovery evaluation.
