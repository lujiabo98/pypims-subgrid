"""Explicit, lazy access to CPU and CUDA solvers.
显式、延迟加载 CPU 与 CUDA 求解器；保持既有运行入口。
"""
import hashlib
import importlib
import importlib.util
from pathlib import Path
from .version import __version__


def _native(backend):
    name = 'pypims._flood_cpu' if backend == 'cpu' else 'pypims_subgrid_cuda._backend'
    try:
        module = importlib.import_module(name)
    except ModuleNotFoundError as error:
        if error.name not in (name, name.split('.')[0]):
            raise
        command = 'pypims-subgrid' if backend == 'cpu' else 'pypims-subgrid[cuda12]'
        raise RuntimeError('Missing %s backend; install %s / 缺少对应后端，请安装配套包' % (backend, command)) from error
    if module.__version__ != __version__:
        raise RuntimeError('Backend/base version mismatch: %s != %s / 后端与基础包版本不匹配' %
                           (module.__version__, __version__))
    return module


def backend_info(backend='cpu'):
    """Return actual native provenance; never initialize a CUDA device.
    返回实际原生模块来源；不初始化 CUDA 设备。
    """
    if backend not in ('cpu', 'gpu', 'cuda', 'mgpu'):
        raise ValueError('backend must be cpu, gpu, cuda or mgpu')
    kind = 'cpu' if backend == 'cpu' else 'cuda'
    try:
        module = _native(kind)
    except (RuntimeError, ImportError, OSError) as error:
        return dict(backend=kind, available=False, availability_scope='native_module', device_probe_performed=False,
                    version=__version__, error=str(error))
    path = Path(module.__file__).resolve()
    result = dict(backend=kind, available=True, version=__version__, native_module=module.__name__,
                  path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                  availability_scope='native_module',device_probe_performed=False)
    result.update(dict(module.build_info))
    return result


def run_cpu(case_dir, num_threads=None):
    """Run ordinary-grid or SGS on CPU. / 使用 CPU 运行普通网格或亚网格。"""
    return _native('cpu').run_cpu(str(case_dir), num_threads)


def run(case_dir):
    """Run one logical GPU. / 使用一个逻辑 GPU，不自动回退到 CPU。"""
    return _native('cuda').run(str(case_dir))


def run_mgpus(case_dir):
    """Run configured single-node N GPUs. / 使用已配置的单节点 N 张 GPU。"""
    return _native('cuda').run_mgpus(str(case_dir))
