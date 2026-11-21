"""Inventory, copy and restore-check an archive after serial validation finishes.
串行验收完成后盘点、复制并检查归档恢复；不执行删除。
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from archive_verified import linked,walk_files,within


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--plan',type=Path,required=True)
    p.add_argument('--predecessor-report',nargs='+',type=Path,required=True)
    p.add_argument('--restore-entry',required=True)
    p.add_argument('--restore-target',type=Path,required=True)
    a=p.parse_args()
    for path in a.predecessor_report:
        record=json.loads(path.read_text(encoding='utf-8'))
        if record.get('passed') is not True or record.get('status')!='full_events_passed':
            raise RuntimeError('Predecessor validation failed or is incomplete')
    plan=json.loads(a.plan.read_text(encoding='utf-8'));root=Path(plan['archive_root']).resolve()
    allowed=[Path(x).resolve() for x in plan['allowed_source_roots']]
    status=root/(plan['id']+'-status.json');inventory=root/(plan['id']+'-inventory.json')
    if status.exists() or inventory.exists():raise FileExistsError('Use a new archive plan ID')
    entries=[]
    for entry in plan['entries']:
        path=Path(entry['source'])
        if linked(path):raise ValueError('Linked archive source root')
        source=path.resolve()
        if not any(within(source,r) for r in allowed) or within(root,source):raise ValueError('Invalid archive source')
        count=total=0
        for f in walk_files(source):count+=1;total+=f.stat().st_size
        entries.append(dict(id=entry['id'],absolute_source=str(source),files=count,logical_bytes=total,classification='archive_preserve',symlinks=0))
    ancestor=root
    while not ancestor.exists():ancestor=ancestor.parent
    free=shutil.disk_usage(ancestor).free;upper_bound=sum(x['logical_bytes'] for x in entries)
    if free<upper_bound:raise RuntimeError('Insufficient free space for the conservative archive upper bound')
    root.mkdir(parents=True,exist_ok=True)
    inventory.write_text(json.dumps(dict(deletion_enabled=False,scope='Archive inventory; no deletion',free_bytes_before=free,
                                         conservative_copy_bytes=upper_bound,entries=entries),indent=2)+'\n')
    source=Path(__file__).resolve().parent
    subprocess.run([sys.executable,str(source/'archive_verified.py'),'--plan',str(a.plan)],check=True)
    subprocess.run([sys.executable,str(source/'archive_restore.py'),'--archive-root',str(root),'--status',str(status),
                    '--entry',a.restore_entry,'--target',str(a.restore_target)],check=True)
    print(json.dumps(dict(status='archive_copy_and_restore_passed',deletion_performed=False,
                          archive_status=str(status),restored_entry=a.restore_entry,restored_target=str(a.restore_target))))


if __name__=='__main__':main()
