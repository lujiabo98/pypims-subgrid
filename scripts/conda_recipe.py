"""Wrap an accepted wheel without rebuilding its native solver.
包装已验收 wheel，保持原生求解器二进制不变。
"""
import argparse,hashlib,json,re,stat,zipfile
from pathlib import Path


def collect_license_files(wheel, distribution):
    """Collect one owner for every source notice using its actual wheel path.
    按 wheel 实际路径收集全部源码声明，每份声明只允许一个归属位置。
    """
    source=Path(__file__).resolve().parents[1]
    required={'LICENSE.txt','authors.md','THIRD_PARTY.md'}
    required.update(p.name for p in (source/'licenses').iterdir() if p.is_file())
    metadata={'METADATA','WHEEL','RECORD','entry_points.txt','top_level.txt','DELVEWHEEL'}
    owner=distribution+'-0.1.0.dist-info'
    found={};seen=set();files=set();directories=set();metadata_found=set()
    with zipfile.ZipFile(wheel) as archive:
        for member in archive.infolist():
            raw=member.orig_filename
            parts=raw.rstrip('/').split('/')
            # Inspect the original ZIP spelling before any platform normalization.
            # 先检查 ZIP 原始路径，避免平台规范化掩盖反斜杠或空字符。
            if (not raw or raw!=member.filename or raw.startswith('/') or '\\' in raw
                    or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-/' for c in raw)
                    or any(p in ('','.','..') for p in parts)):
                raise ValueError('Unsafe wheel path / 不安全的 wheel 路径: '+repr(raw))
            key=raw.rstrip('/').casefold()
            if key in seen:raise ValueError('Duplicate wheel path / 重复的 wheel 路径: '+raw)
            seen.add(key)
            kind=stat.S_IFMT(member.external_attr>>16)
            if member.flag_bits&1 or kind not in (0,stat.S_IFREG,stat.S_IFDIR):
                raise ValueError('Unsupported wheel member / 不支持的 wheel 成员: '+raw)
            (directories if member.is_dir() else files).add(key)
            owners=[p for p in parts if p.casefold().endswith('.dist-info')]
            if not owners:continue
            if owners!=[owner] or parts[0]!=owner:
                raise ValueError('Unexpected distribution owner / 发行包归属不符: '+raw)
            tail=parts[1:]
            if member.is_dir():
                if any(p!='licenses' for p in tail) or len(tail)>2:
                    raise ValueError('Unknown metadata directory / 未知元数据目录: '+raw)
                continue
            if len(tail)==1 and tail[0] in metadata:
                metadata_found.add(tail[0]);continue
            if (not tail or tail[-1] not in required or len(tail)>3
                    or any(p!='licenses' for p in tail[:-1])):
                raise ValueError('Unknown wheel metadata / 未知 wheel 元数据: '+raw)
            name=tail[-1]
            if name in found:raise ValueError('Duplicate notice ownership / 声明归属重复: '+name)
            if not member.file_size:raise ValueError('Empty notice / 声明文件为空: '+raw)
            found[name]=raw
    if any('/'.join(path.split('/')[:i]) in files for path in files|directories
           for i in range(1,len(path.split('/')))):
        raise ValueError('Wheel file/directory conflict / wheel 文件与目录冲突')
    missing=required-found.keys()
    if missing:raise ValueError('Missing wheel notices / wheel 缺少声明: '+', '.join(sorted(missing)))
    if not {'METADATA','WHEEL','RECORD'}<=metadata_found:
        raise ValueError('Missing wheel metadata / wheel 缺少必要元数据')
    return sorted(found.values())


def main():
    p=argparse.ArgumentParser();p.add_argument('--wheel',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--cuda-min',help='Verified toolkit/driver virtual CUDA requirement / 已验证 CUDA 下限')
    a=p.parse_args();w=a.wheel.resolve();match=re.search(r'-cp(310|311)-',w.name)
    if not match:raise ValueError('Only Python 3.10/3.11 first-release wheels')
    cuda=w.name.startswith('pypims_subgrid_cuda12-')
    if cuda and not a.cuda_min:raise ValueError('CUDA recipe requires an explicitly verified --cuda-min')
    py='3.'+match[1][1:];name='pypims-subgrid-cuda12' if cuda else 'pypims-subgrid'
    requirements=['python >='+py+',<'+('3.11' if py=='3.10' else '3.12')]
    requirements+=['pypims-subgrid ==0.1.0','__cuda >='+a.cuda_min] if cuda else ['numpy >=1.18,<2','scipy >=1.4,<1.12','pandas >=1.0,<2','matplotlib-base >=3.2,<3.9','rasterio <1.4.4','pillow <12.3','fiona','imageio','pyshp']
    out=a.output.resolve()
    sha=hashlib.sha256(w.read_bytes()).hexdigest()
    licenses=collect_license_files(w,'pypims_subgrid_cuda12' if cuda else 'pypims_subgrid')
    source_url=w.as_uri()
    lines=['package:','  name: '+name,'  version: 0.1.0','source:','  url: '+source_url,'  sha256: '+sha,
           'build:','  number: 0','  binary_relocation: false','  string: py'+match[1]+'_'+('cuda12' if cuda else 'cpu')+'_0',
           '  script: "{{ PYTHON }} -m pip install --no-deps --no-index --no-build-isolation '+w.name+'"',
           'requirements:','  host:','    - python '+py,'    - pip','  run:']
    lines+=['    - '+s for s in requirements]
    if not cuda:
        pos=lines.index('requirements:')
        lines[pos:pos]=['  entry_points:','    - pypims-subgrid = pypims.cli:main']
    lines+=['test:','  imports:','    - '+('pypims_subgrid_cuda' if cuda else 'pypims'),
            '  commands:', '    - python -c "from pypims import flood; assert flood.backend_info(\''+('cuda' if cuda else 'cpu')+'\')[\'available\']"',
            '    - pypims-subgrid info',
            'about:','  home: https://github.com/lujiabo98/pypims-subgrid','  license: GPL-3.0-only',
            '  license_file:']
    # Preserve all original notices in conda's standard license inventory too.
    # 同时将全部原始声明保留在 conda 标准许可清单中。
    lines+=['    - '+json.dumps(path) for path in licenses]
    lines+=['  summary: Explicit CPU and CUDA SGS flood modelling']
    # Wheel sources are downloaded as files rather than extracted source trees.
    # wheel 来源作为文件下载，不当作源码目录解压。
    lines.insert(6,'  fn: '+w.name)
    out.mkdir(parents=True,exist_ok=False)
    (out/'meta.yaml').write_text('\n'.join(lines)+'\n')
    print(out/'meta.yaml')
if __name__=='__main__':main()
