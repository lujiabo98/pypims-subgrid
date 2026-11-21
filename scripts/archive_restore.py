"""Restore one verified content-addressed entry into a new directory.
从已核验的内容寻址归档恢复一个条目到新目录，不覆盖原结果。
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for data in iter(lambda:stream.read(8*1024*1024),b''):h.update(data)
    return h.hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive-root',type=Path,required=True)
    p.add_argument('--status',type=Path,required=True)
    p.add_argument('--entry',required=True)
    p.add_argument('--target',type=Path,required=True)
    a=p.parse_args();root=a.archive_root.resolve();target=a.target.resolve()
    if a.target.exists() or a.target.is_symlink():raise FileExistsError(a.target)
    if target==root or root in target.parents:raise ValueError('Restore outside the archive')
    status=json.loads(a.status.read_text(encoding='utf-8'))
    if status['status']!='archive_verified':raise ValueError('Archive copy/verification is incomplete')
    matches=[e for e in status['entries'] if e['id']==a.entry and e.get('verified') is True]
    if len(matches)!=1 or Path(a.entry).name!=a.entry:raise ValueError('Unknown verified entry')
    manifest=root/'manifests'/(a.entry+'.jsonl')
    if digest(manifest)!=matches[0]['manifest_sha256']:raise ValueError('Archive manifest checksum differs')
    rows=[json.loads(line) for line in manifest.read_text(encoding='utf-8').splitlines()]
    if len(rows)!=matches[0]['files'] or sum(r['bytes'] for r in rows)!=matches[0]['bytes']:
        raise ValueError('Archive count or size differs')
    names=set()
    for row in rows:
        relative=Path(row['path']);destination=(target/relative).resolve();sha=row['sha256']
        if relative.is_absolute() or '..' in relative.parts or target not in destination.parents or row['path'] in names:
            raise ValueError('Unsafe or duplicate archive path')
        if len(sha)!=64 or any(c not in '0123456789abcdef' for c in sha):raise ValueError('Invalid content hash')
        names.add(row['path']);blob=root/'blobs'/sha[:2]/sha
        if blob.is_symlink() or blob.stat().st_size!=row['bytes'] or digest(blob)!=sha:
            raise ValueError('Archive content checksum differs: '+row['path'])
    target.mkdir(parents=True,exist_ok=False)
    for row in rows:
        sha=row['sha256'];destination=target/row['path'];destination.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(root/'blobs'/sha[:2]/sha,destination)
        if digest(destination)!=sha:raise RuntimeError('Restored content checksum differs')
    print(json.dumps(dict(status='restored_verified',entry=a.entry,target=str(target),files=len(rows),bytes=matches[0]['bytes'])))


if __name__=='__main__':main()
