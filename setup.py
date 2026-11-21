#!/usr/bin/env python3
# Original package author: Xilin Xia. SGS packaging maintained by Jiabo Lu.
# 原包作者：Xilin Xia；亚网格扩展构建由卢家波维护。
import os
import runpy
from pathlib import Path
import shlex
import subprocess
import sys
from setuptools import Extension, find_packages, setup
from setuptools.command.build_ext import build_ext
from setuptools.command.build import build

ROOT = Path(__file__).resolve().parent
COMPONENT = os.environ.get("PYPIMS_DISTRIBUTION", "cpu")
if COMPONENT not in ("cpu", "cuda12"):
    raise ValueError("PYPIMS_DISTRIBUTION must be cpu or cuda12")
CUDA = COMPONENT == "cuda12"

class ComponentBuild(build):
    """Keep independently owned distributions out of each other's staging tree.
    两个独立发行包使用不同的暂存目录，避免旧文件混入另一个 wheel。
    """
    def initialize_options(self):
        super().initialize_options()
        self.build_base = str(ROOT / "build" / COMPONENT)

class CMakeBuild(build_ext):
    """Build the installed extension through the repository CMake entry point.
    通过仓库统一的 CMake 入口构建安装用扩展。
    """
    def build_extension(self, ext):
        import pybind11
        output = Path(self.get_ext_fullpath(ext.name)).resolve().parent.parent
        build = Path(self.build_temp).resolve() / ext.name
        output.mkdir(parents=True, exist_ok=True)
        build.mkdir(parents=True, exist_ok=True)
        config = "Debug" if self.debug else "Release"
        args = ["-DCMAKE_BUILD_TYPE=" + config,
                "-DPython3_EXECUTABLE=" + sys.executable,
                "-Dpybind11_DIR=" + pybind11.get_cmake_dir(),
                "-DPYPIMS_PYTHON_OUTPUT_DIR=" + str(output)]
        if os.environ.get("CUDAToolkit_ROOT"):
            args.append("-DCUDAToolkit_ROOT=" + os.environ["CUDAToolkit_ROOT"])
        # Additional CMake options also support offline dependency paths.
        # 附加 CMake 选项也支持指定离线依赖路径。
        args += shlex.split(os.environ.get("CMAKE_ARGS", ""))
        args += ["-DPYPIMS_BUILD_COMPONENT=" + ("cuda" if CUDA else "cpu"),
                 "-DPYPIMS_ENABLE_CUDA=" + ("ON" if CUDA else "OFF")]
        cmake = os.environ.get("CMAKE_EXECUTABLE", "cmake")
        subprocess.check_call([cmake, "-S", str(ROOT), "-B", str(build)] + args)
        subprocess.check_call([cmake, "--build", str(build), "--config", config, "--parallel"])

version = {}
exec((ROOT / "pypims/version.py").read_text(encoding="utf-8"), version)
setup(
    name="pypims-subgrid-cuda12" if CUDA else "pypims-subgrid", version=version["__version__"],
    author="Xilin Xia", author_email="x.xia2@lboro.ac.uk",
    maintainer="Jiabo Lu", url="https://github.com/lujiabo98/pypims-subgrid",
    description="Subgrid-scale flood modelling extension of pypims/HiPIMS",
    long_description=runpy.run_path(str(ROOT / "scripts/index_readme.py"))["render"]((ROOT / "README.md").read_text(encoding="utf-8")),
    long_description_content_type="text/markdown", license="GPLv3",
    license_files=["LICENSE.txt", "authors.md", "THIRD_PARTY.md", "licenses/*.txt"],
    packages=find_packages(include=["pypims_subgrid_cuda", "pypims_subgrid_cuda.*"] if CUDA else ["pypims", "pypims.*"]),
    ext_modules=[Extension("pypims_subgrid_cuda._backend" if CUDA else "pypims._flood_cpu", sources=[])], cmdclass={"build": ComponentBuild, "build_ext": CMakeBuild},
    python_requires=">=3.7,<3.12",
    extras_require={} if CUDA else {"cuda12": ["pypims-subgrid-cuda12==" + version["__version__"]]},
    entry_points={} if CUDA else {"console_scripts": ["pypims-subgrid=pypims.cli:main"]}, zip_safe=False, include_package_data=True,
    # Retain the upstream IO dependency family verified with v9.
    # 保留 v9 已验证的上游输入输出依赖系列，避免安装不兼容的新主版本。
    install_requires=["pypims-subgrid==" + version["__version__"]] if CUDA else ["numpy>=1.18,<2", "scipy>=1.4,<1.12", "matplotlib>=3.2,<3.9", "imageio",
                      "pandas>=1.0,<2", "rasterio<1.4.4", "pillow<12.3", "pyshp", "fiona"],
)
