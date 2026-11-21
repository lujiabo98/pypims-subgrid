"""Content-addressed research archive; this tool never deletes source files.
按内容哈希归档研究文件；本工具不删除源文件。
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import time


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(8*1024*1024),b''):
            h.update(block)
    return h.hexdigest()


def linked(path):
    info=path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info,'st_file_attributes',0)&1024)


def within(path,root):
    try:path.relative_to(root);return True
    except ValueError:return False


def walk_files(source):
    """Inspect reparse points before descending. / 进入目录前检查重解析点。"""
    pending=[source]
    while pending:
        path=pending.pop()
        if linked(path):raise ValueError('Refuse reparse point: '+str(path))
        if path.is_dir():pending.extend(sorted(path.iterdir(),reverse=True))
        elif path.is_file():yield path


def main():
    p=argparse.ArgumentParser();p.add_argument('--plan',type=Path,required=True);a=p.parse_args()
    plan=json.loads(a.plan.read_text());root=Path(plan['archive_root']).resolve()
    allowed=[Path(x).resolve() for x in plan['allowed_source_roots']]
    root.mkdir(parents=True,exist_ok=True)
    manifests=root/'manifests';manifests.mkdir(exist_ok=True)
    status=dict(scope='Verified archive only; no deletion',status='running',entries=[],started_epoch=time.time())
    status_path=root/(plan['id']+'-status.json')
    for entry in plan['entries']:
        source=Path(entry['source'])
        if linked(source):raise ValueError('Linked source root: '+str(source))
        source=source.resolve()
        if not any(within(source,r) for r in allowed) or within(root,source):raise ValueError('Source outside allowed roots')
        identifier=entry['id']
        if Path(identifier).name!=identifier:raise ValueError('Invalid archive ID')
        manifest=manifests/(identifier+'.jsonl')
        if manifest.exists():raise FileExistsError('Archive entry already exists: '+str(manifest))
        files=total=0
        paths=walk_files(source)
        with manifest.open('x',encoding='utf-8') as log:
            for path in paths:
                if linked(path):raise ValueError('Refuse reparse point: '+str(path))
                if not path.is_file():continue
                before=path.stat();digest=sha(path)
                blob=root/'blobs'/digest[:2]/digest;blob.parent.mkdir(parents=True,exist_ok=True)
                if not blob.exists():
                    # Independent copies protect the archive from later source writes.
                    # 使用独立副本，避免原目录后续写入改变归档内容；归档内部按哈希去重。
                    temporary=blob.with_suffix('.copying')
                    shutil.copy2(str(path),str(temporary));temporary.replace(blob)
                if sha(blob)!=digest or path.stat().st_mtime_ns!=before.st_mtime_ns or path.stat().st_size!=before.st_size:
                    raise RuntimeError('Archive/source changed during verification: '+str(path))
                relative=path.name if source.is_file() else path.relative_to(source).as_posix()
                log.write(json.dumps(dict(path=relative,sha256=digest,bytes=before.st_size))+'\n')
                files+=1;total+=before.st_size
                if files%250==0:log.flush();print(identifier,files,total,flush=True)
        status['entries'].append(dict(id=identifier,source=str(source),files=files,bytes=total,manifest_sha256=sha(manifest),verified=True))
        status_path.write_text(json.dumps(status,indent=2)+'\n')
    status.update(status='archive_verified',completed_epoch=time.time())
    status_path.write_text(json.dumps(status,indent=2)+'\n')
    print(json.dumps(status))


if __name__=='__main__':main()
