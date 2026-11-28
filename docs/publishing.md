# Maintainer publication sequence

[简体中文](publishing.zh-CN.md) · [Operations](operations.md)

The candidate remains private until installation, numerical acceptance and archive recovery pass. Account names alone do not mean a project has been uploaded.

| Registry | Project | Workflow | Environment |
|---|---|---|---|
| TestPyPI | pypims-subgrid | publish.yml | testpypi |
| TestPyPI | pypims-subgrid-cuda12 | publish-cuda.yml | testpypi |
| PyPI | pypims-subgrid | publish.yml | pypi |
| PyPI | pypims-subgrid-cuda12 | publish-cuda.yml | pypi |

Use GitHub owner `lujiabo98`. TestPyPI pending publishers currently refer to `pypims-subgrid-public-staging`; production publishers refer to the final `pypims-subgrid` repository. Distinct new projects use distinct workflow files. Verify the repository binding after any rename. PyPI and TestPyPI use separate accounts and separate publisher records; no registry API token is stored in source.

The workflows validate the complete acceptance manifest before staging only the corresponding project's files. CPU and CUDA distributions own separate import files. The original GPL license and matching source distribution accompany the release. Record repaired wheel hashes and native hashes separately; wrapping an unchanged native binary in conda does not replace the clean-install test.

The four matrix jobs produce 13 receipts covering all 17 distribution files. They download the eight wheels and the sdist from the project indexes on TestPyPI and install the eight conda packages from the test label. Ubuntu with Python 3.11 also installs the downloaded sdist in its own CPU environment and runs the ordinary-grid and subgrid controls.

After the test uploads, run `verify-test-registries.yml`. The production PyPI and conda main jobs take its successful run ID as `test_registry_run_id` and check all four Windows/Linux and Python matrix jobs against the same accepted artifact hashes.

Conda uses `lujiabo98`, initially the test label and then the main label. `publish-conda.yml` obtains `ANACONDA_API_TOKEN` from the protected `anaconda` environment. Configure the scoped publication credential through GitHub's secret settings, never through a tracked file. Conda builds regenerate the console entry point for relocation and test both native discovery and the installed command. The current private staging repository is [lujiabo98/pypims-subgrid-public-staging](https://github.com/lujiabo98/pypims-subgrid-public-staging). On Anaconda.org, use Settings → Access to create a named token with API read/write scopes and an expiry, then save it directly under GitHub Settings → Environments → anaconda → Environment secrets as `ANACONDA_API_TOKEN`. Do not send its value in chat. These scopes cover account API operations; Anaconda.org does not enforce a restriction to just these two package names. The workflow separately restricts the owner, accepted artifact hashes and upload targets. See the [token settings documentation](https://continuumio-docs.readthedocs-hosted.com/anacondaorg/user-guide/work-with-accounts/) and [package-scope limitation](https://conda-forge.org/docs/maintainer/infrastructure/).

After acceptance, verify actual registry installation in new environments. Then rename the original research repository to the private archive, switch the clean repository to the final public name and bind production publishers. For conda, verify each accepted test-channel file by SHA-256 and add the main label to that exact file. Preserve the test label for reproducibility. Keep failed controls and raw site evidence in the private archive. Cleanup starts after archive hashes and a recovery evaluation pass.
