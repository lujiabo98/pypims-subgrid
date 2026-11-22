"""Match local package requirements against the prefix and live virtual packages.
使用实际前缀及当前进程重新探测的虚拟包，逐项核验本地 conda 包依赖。
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tarfile
import tempfile


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for data in iter(lambda:f.read(8*1024*1024),b''):h.update(data)
    return h.hexdigest()


def package_metadata(path):
    """Read either conda archive format without installing it.
    不安装包，读取 tar.bz2 或 .conda 格式的依赖元数据。
    """
    path=Path(path)
    if path.name.endswith('.conda'):
        from conda_package_handling.api import extract
        with tempfile.TemporaryDirectory(prefix='pypims-conda-info-') as tmp:
            extract(str(path),dest_dir=tmp,components='info')
            return json.loads((Path(tmp)/'info/index.json').read_text(encoding='utf-8'))
    with tarfile.open(path) as archive:
        return json.load(archive.extractfile('info/index.json'))


def live_virtual_records():
    """Support the conda 23.x school environment and newer conda versions.
    兼容学校 conda 23.x 与较新版本，拒绝模拟虚拟包的环境变量。
    """
    if any(k.startswith('CONDA_OVERRIDE_') and v for k,v in os.environ.items()):
        raise RuntimeError('Simulated conda virtual packages are forbidden')
    from conda.base.context import context
    from conda.models.records import PackageRecord
    from conda.plugins.manager import get_plugin_manager
    manager=get_plugin_manager()
    if hasattr(manager,'get_virtual_package_records'):
        records=manager.get_virtual_package_records()
        records=list(records.values()) if isinstance(records,dict) else list(records)
    else:
        records=[PackageRecord(name=p.name if p.name.startswith('__') else '__'+p.name,
                               version=str(p.version),build=str(p.build or '0'),build_number=0,
                               channel='@',subdir=context.subdir)
                 for p in manager.get_hook_results('virtual_packages')]
    return records,context.subdir


def check(prefix,package,virtual_info):
    from conda.core.prefix_data import PrefixData
    from conda.models.match_spec import MatchSpec
    metadata=package_metadata(package)
    prefix=Path(prefix).resolve()
    if not (prefix/'conda-meta/history').is_file():raise ValueError('A real conda prefix is required')
    virtual,subdir=live_virtual_records()
    provided={tuple(map(str,p)) for p in virtual_info['virtual_pkgs']}
    actual={(p.name,str(p.version),str(p.build)) for p in virtual}
    if provided!=actual:raise RuntimeError('Recorded virtual packages differ from the live process')
    if virtual_info.get('platform',subdir)!=subdir:
        raise RuntimeError('Recorded platform differs from the live process')
    if metadata.get('subdir') not in (subdir,'noarch'):
        raise RuntimeError('Package platform differs from the real host')
    data=PrefixData(str(prefix));data.reload();installed=list(data.iter_records());records=installed+virtual
    requirements=[]
    for dependency in metadata.get('depends',[]):
        spec=MatchSpec(dependency);matches=[r for r in records if spec.match(r)]
        requirements.append(dict(requirement=dependency,matched=[r.dist_str() for r in matches],passed=bool(matches)))
    if not requirements:raise ValueError('Expected explicit package dependencies')
    prefix_requirements=[]
    for owner in installed:
        for dependency in owner.depends or ():
            spec=MatchSpec(dependency);matches=[r for r in records if spec.match(r)]
            prefix_requirements.append(dict(owner=owner.name,requirement=dependency,
                                            matched=[r.dist_str() for r in matches],passed=bool(matches)))
    return dict(passed=all(r['passed'] for r in requirements+prefix_requirements),prefix=str(prefix),package=str(package),
                package_sha256=sha(package),package_name=metadata['name'],requirements=requirements,
                prefix_requirements=prefix_requirements,
                virtual_packages=sorted(actual),live_virtual_packages_verified=True,
                platform=subdir,solver_solve_verified=False,
                scope='Offline actual-prefix MatchSpec validation; explicit-file installation is not solver acceptance')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('prefix','package','virtual-info','output'):
        p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    result=check(a.prefix,a.package,json.loads(a.virtual_info.read_text(encoding='utf-8')))
    a.output.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    if not result['passed']:raise RuntimeError('Actual prefix does not satisfy every package requirement')
    print('PASS: actual prefix and live virtual package requirements')


if __name__=='__main__':main()
