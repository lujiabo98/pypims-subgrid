"""Stage only checksum-accepted artifacts for one publication target.
只暂存验收清单中哈希一致的产物，避免上传额外文件或错误项目。
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil


def stage(manifest,artifacts,output,component):
    data=json.loads(Path(manifest).read_text(encoding='utf-8'))
    if not data.get('passed'):raise ValueError('Acceptance has not passed')
    root=Path(artifacts).resolve();out=Path(output).resolve();out.mkdir(parents=True,exist_ok=False)
    entries=[e for e in data['artifacts'] if (e['format']=='conda' if component=='conda' else e['format']=='wheel' and e['backend']==component)]
    if component=='cpu':entries.append(data['source_sdist'])
    if not entries:raise ValueError('No accepted publication artifacts')
    staged=[]
    for entry in entries:
        source=(root/entry['file']).resolve()
        if root not in source.parents:raise ValueError('Artifact path outside accepted root')
        if hashlib.sha256(source.read_bytes()).hexdigest()!=entry['sha256']:raise ValueError('Artifact checksum differs')
        relative=Path(entry['platform'])/source.name if component=='conda' else Path(source.name)
        destination=out/relative;destination.parent.mkdir(parents=True,exist_ok=True)
        if destination.exists():raise ValueError('Duplicate publication filename: '+str(relative))
        shutil.copy2(source,destination);staged.append(str(relative))
    return staged


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('manifest','artifacts','output'):p.add_argument('--'+name,required=True,type=Path)
    p.add_argument('--component',choices=['cpu','cuda12','conda'],required=True)
    a=p.parse_args();print(json.dumps(stage(a.manifest,a.artifacts,a.output,a.component)))


if __name__=='__main__':main()
