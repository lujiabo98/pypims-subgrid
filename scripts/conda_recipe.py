"""Wrap an accepted wheel without rebuilding its native solver.
包装已验收 wheel，保持原生求解器二进制不变。
"""
import argparse,hashlib,re,zipfile
from pathlib import Path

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
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    sha=hashlib.sha256(w.read_bytes()).hexdigest()
    with zipfile.ZipFile(w) as archive:
        licenses=[n for n in archive.namelist() if '.dist-info/' in n and n.endswith('/LICENSE.txt')]
    if len(licenses)!=1:raise ValueError('Expected the original GPL license in the wheel')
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
            '  license_file: '+licenses[0],
            '  summary: Explicit CPU and CUDA SGS flood modelling']
    # Wheel sources are downloaded as files rather than extracted source trees.
    # wheel 来源作为文件下载，不当作源码目录解压。
    lines.insert(6,'  fn: '+w.name)
    (out/'meta.yaml').write_text('\n'.join(lines)+'\n')
    print(out/'meta.yaml')
if __name__=='__main__':main()
