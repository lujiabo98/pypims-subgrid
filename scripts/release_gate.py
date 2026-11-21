"""Publication requires verified evidence for each artifact, not build success.
发布须逐产物提供已验证证据，构建成功不能代替验收。
"""
import argparse,hashlib,json
from pathlib import Path

def main():
    p=argparse.ArgumentParser();p.add_argument('--manifest',required=True,type=Path)
    p.add_argument('--artifacts',required=True,type=Path);a=p.parse_args()
    m=json.loads(a.manifest.read_text())
    if not m.get('passed') or m.get('version')!='0.1.0':raise SystemExit('Distribution acceptance is pending')
    entries=m['artifacts'];expected={(kind,platform,py,fmt) for kind in ('cpu','cuda12') for platform in ('windows-x86_64','linux-x86_64') for py in ('3.10','3.11') for fmt in ('wheel','conda')}
    keys={(e['backend'],e['platform'],e['python'],e['format']) for e in entries}
    if keys!=expected or len(entries)!=len(expected):raise SystemExit('Incomplete artifact matrix')
    source=m.get('source_sdist')
    if not source or not source.get('build_verified') or not source.get('numeric_sources_verified'):
        raise SystemExit('Source distribution acceptance is missing')
    source_file=(a.artifacts/source['file']).resolve()
    if a.artifacts.resolve() not in source_file.parents or not source_file.is_file() or hashlib.sha256(source_file.read_bytes()).hexdigest()!=source['sha256']:
        raise SystemExit('Source distribution checksum/path mismatch')
    for e in entries:
        path=(a.artifacts/e['file']).resolve()
        if a.artifacts.resolve() not in path.parents or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=e['sha256']:raise SystemExit('Artifact path/hash mismatch: '+str(path))
        if not all(e.get(k) for k in ('clean_install_passed','native_binary_sha256','complete_events_passed','sources_unchanged')):raise SystemExit('Missing artifact evidence')
        for field,limit in [('depth_eta_max_m',1e-6),('depth_rmse_m',1e-7),('momentum_tolerance_ratio',1),('actual_source_relative_difference',1e-8),('mass_relative_residual',1e-4)]:
            if not 0<=e[field]<=limit:raise SystemExit('Numerical gate failed')
        if not e['exact_station_times'] or sorted(e['resolutions_m'])!=[25,50,100,200] or e['duration_s']!=245700:raise SystemExit('Incomplete numerical coverage')
    print('PASS: complete distribution artifact matrix')
if __name__=='__main__':main()
