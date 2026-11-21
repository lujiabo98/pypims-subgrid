"""CPU execution provenance; no CUDA imports or device initialization.
CPU 执行来源记录；不导入 CUDA，也不初始化设备。
"""
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
import time

def _sha(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()

def begin(case_dir, requested_threads, build, binary_path):
    """Freeze input and loaded-binary hashes before native execution.
    在进入原生求解前记录输入及实际加载二进制的哈希。
    """
    root = Path(case_dir).resolve()
    if not (root / 'input/mesh/DEM.txt').is_file():
        raise ValueError('Missing CPU case DEM / CPU 案例缺少 DEM')
    (root / 'output').mkdir(exist_ok=True)
    binary = Path(binary_path).resolve()
    record = dict(schema='pypims-cpu-run-v1', backend='cpu', status='running',
                  started_utc=datetime.datetime.utcnow().isoformat() + 'Z',
                  requested_threads=requested_threads, binary=str(binary), binary_sha256=_sha(binary),
                  build=build, python=sys.version, host=platform.node(), platform=platform.platform(),
                  inputs={p.relative_to(root / 'input').as_posix(): _sha(p)
                          for p in sorted((root / 'input').rglob('*')) if p.is_file()},
                  thread_environment={k: os.environ.get(k) for k in
                                      ('OMP_NUM_THREADS','OMP_THREAD_LIMIT','SLURM_CPUS_PER_TASK','LAB_THREADS')})
    (root / 'output/cpu_run_receipt.json').write_text(json.dumps(record, indent=2), encoding='utf-8')
    return str(root), record, time.monotonic()

def finish(context, error=None):
    """Finalize status without modifying model inputs or results.
    更新完成状态，不修改模型输入或计算结果。
    """
    path, record, start = context
    root = Path(path)
    record.update(status='failed' if error else 'completed', error=error,
                  completed_utc=datetime.datetime.utcnow().isoformat() + 'Z',
                  execution_wall_seconds=time.monotonic() - start)
    if error is None:
        record['performance'] = json.loads((root / 'output/performance.json').read_text())
    (root / 'output/cpu_run_receipt.json').write_text(json.dumps(record, indent=2), encoding='utf-8')
