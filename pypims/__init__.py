#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
init
To do:
    initialize a package
Created on Wed Apr  1 14:56:15 2020

@author: Xilin Xia
"""

# Distinct distributions must not own the same import package.
# 不同发行包不能同时占有同一个导入包。
try:
    from importlib import metadata as _metadata
except ImportError:
    _metadata = None
if _metadata is not None:
    try:
        _upstream = _metadata.distribution("pypims")
    except _metadata.PackageNotFoundError:
        pass
    else:
        raise ImportError("Upstream pypims is installed in this environment. Create a new environment for pypims-subgrid; do not mix both distributions. / 检测到上游同名导入包，请使用独立环境。")

from .version import __version__
from . import flood, IO

__all__ = [
  '__version__',
  'flood',
  'IO',
]