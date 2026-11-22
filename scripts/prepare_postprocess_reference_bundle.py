"""Freeze a private, portable saved-snapshot postprocess bundle; never run a solver.
冻结私有、可移植的保存时刻后处理数据包；不运行求解器。
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import time
import zipfile


SCHEMA = 'pypims-postprocess-reference-bundle-v1'
TIMES = list(range(0, 245701, 900))
COMMON_BASELINE = ('maximum_metrics.json', 'dynamic_metrics.csv', 'point_hydrographs.csv',
                   'point_peaks.csv', 'summary.csv', 'maxima.npz')
OBS_BASELINE = ('observation_metrics.json', 'observation_hydrographs.csv')


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def encoded(value):
    return (json.dumps(value, indent=2, ensure_ascii=True, sort_keys=True) + '\n').encode('utf-8')


def safe_member(value):
    """Use portable relative ZIP names only. / ZIP 成员仅使用可移植相对路径。"""
    path = PurePosixPath(value)
    if (not value or '\\' in value or path.is_absolute() or ':' in value or
            any(part in ('', '.', '..') for part in value.split('/'))):
        raise ValueError('Unsafe bundle member: ' + value)
    return path.as_posix()


def resolved_source(path, roots):
    """Constrain inputs to explicit roots and reject linked source paths.
    约束输入在显式根目录内，并拒绝经过链接的源路径。
    """
    path = Path(path).absolute()
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError('Linked input is not accepted: ' + str(path))
    real = path.resolve(strict=True)
    if not real.is_file() or not any(real == root or root in real.parents for root in roots):
        raise ValueError('Input outside allowed roots: ' + str(path))
    return real


def prepare(plan):
    """Verify accepted hashes first, then stream only the required files into a new ZIP.
    先验证已验收哈希，再把所需文件流式写入全新 ZIP。
    """
    roots = [Path(p).resolve(strict=True) for p in plan['allowed_source_roots']]
    output = Path(plan['output']).absolute()
    if output.exists():
        raise FileExistsError('Refuse existing bundle output: ' + str(output))
    documents = {}
    provenance = []
    for item in plan['accepted_documents']:
        path = resolved_source(item['path'], roots)
        if path.stat().st_size != item['bytes'] or digest(path) != item['sha256']:
            raise ValueError('Accepted document differs: ' + str(path))
        if item['role'] in documents:
            raise ValueError('Duplicate accepted-document role')
        documents[item['role']] = json.loads(path.read_text(encoding='utf-8'))
        provenance.append({k: item[k] for k in ('role', 'sha256', 'bytes')})
    required = {'receipt', 'source_manifest', 'reference_manifest', 'observations_manifest',
                'protocol_with', 'protocol_without'}
    if set(documents) != required:
        raise ValueError('Accepted C12 document set differs')
    receipt = documents['receipt']
    if (receipt.get('passed') is not True or receipt.get('status') != 'postprocess_and_recovery_passed' or
            receipt.get('postprocess_sha256') != plan['expected_postprocess_sha256']):
        raise ValueError('Frozen C12 receipt is not accepted')
    sources = documents['source_manifest']
    reference = documents['reference_manifest']
    observations = documents['observations_manifest']
    if sources['references'] != reference or sources['observations'] != observations:
        raise ValueError('C12 source/reference/observation manifests disagree')
    source_rows = sources['source_files']
    if len(source_rows) != 1 + 4 * len(TIMES):
        raise ValueError('C12 source manifest must cover index and all four snapshot grids')
    source_map = {}
    for row in source_rows:
        path = resolved_source(row['path'], roots)
        key = os.path.normcase(str(path))
        if key in source_map:
            raise ValueError('Duplicate accepted source path')
        source_map[key] = row
    index_row = source_rows[0]
    if Path(index_row['path']).name != 'results.json':
        raise ValueError('Expected accepted canonical results index')
    index_path = resolved_source(index_row['path'], roots)
    if digest(index_path) != index_row['sha256'] or index_path.stat().st_size != index_row['bytes']:
        raise ValueError('Canonical index differs from accepted C12 manifest')
    run_rows = json.loads(index_path.read_text(encoding='utf-8'))
    if sorted(row['dx'] for row in run_rows) != [25, 50, 100, 200]:
        raise ValueError('Canonical index must have four resolutions')
    if any(row['exit_code'] or row['time_s'] != 245700 for row in run_rows):
        raise ValueError('Canonical event is incomplete')
    if len(reference['hf_frames']) != len(TIMES) or sorted(r['time_s'] for r in reference['hf_frames']) != TIMES:
        raise ValueError('HF timestamps differ from the accepted 274-frame contract')
    if (set(observations['series']) != {'Sheepmount', 'Botcherby Bridge', 'Denton Holme'} or
            observations['time_zero'] != '2005-01-07 00:00:00' or
            observations['datum_offsets_m'] != {'Sheepmount': 6.934, 'Botcherby Bridge': 12.612, 'Denton Holme': 13.326}):
        raise ValueError('Frozen observation assumptions differ')

    specs = []
    members = set()
    def add(row, member, role):
        member = safe_member(member)
        if member.casefold() in members:
            raise ValueError('Duplicate or case-colliding bundle member')
        members.add(member.casefold())
        path = resolved_source(row['path'], roots)
        if path.stat().st_size != row['bytes'] or digest(path) != row['sha256']:
            raise ValueError('Input differs from accepted C12 hash: ' + str(path))
        specs.append(dict(source=path, path=member, sha256=row['sha256'], bytes=row['bytes'], role=role))
        return {k: v for k, v in dict(path=member[len('payload/'):], sha256=row['sha256'], bytes=row['bytes']).items()}

    portable_ref = dict(dem=add(reference['dem'], 'payload/data/geometry/dem.asc', 'fine_dem'),
                        points=add(reference['points'], 'payload/data/geometry/points.csv', 'validation_18_points'),
                        hf_frames=[])
    for row in sorted(reference['hf_frames'], key=lambda r: r['time_s']):
        frozen = add(row, 'payload/data/hf/h_%d.asc' % row['time_s'], 'hf_snapshot')
        frozen['time_s'] = row['time_s']; portable_ref['hf_frames'].append(frozen)
    portable_runs = []
    used_sources = {os.path.normcase(str(index_path))}
    for row in sorted(run_rows, key=lambda r: r['dx']):
        case = Path(row['case']); relative = 'data/sg/Coarse_%dm' % row['dx']
        for t in TIMES:
            filename = 'h_0.asc' if t == 0 else 'eta_%d.asc' % t
            source = resolved_source(case / 'output' / filename, roots)
            key = os.path.normcase(str(source))
            if key not in source_map:
                raise ValueError('Snapshot missing from accepted C12 source manifest')
            add(source_map[key], 'payload/' + relative + '/output/' + filename, 'sg_snapshot')
            used_sources.add(key)
        portable = {k: row[k] for k in ('dx', 'exit_code', 'time_s', 'mass_residual_m3',
                                       'boundary_in_m3', 'rain_m3')}
        for name in ('relative_mass_residual', 'clipping_m3', 'actual_sources', 'backend'):
            if name in row:
                portable[name] = row[name]
        portable['case'] = relative; portable_runs.append(portable)
    if used_sources != set(source_map):
        raise ValueError('Unused or unrecognized accepted source inputs')
    portable_obs = dict(stations=add(observations['stations'], 'payload/data/observations/stations.csv', 'observation_stations'),
                        series={}, time_zero=observations['time_zero'], datum_offsets_m=observations['datum_offsets_m'])
    for name, row in sorted(observations['series'].items()):
        portable_obs['series'][name] = add(row, 'payload/data/observations/' + name.replace(' ', '-') + '.csv', 'observation_series')
    for mode, doc_role in (('without-observations', 'protocol_without'), ('with-observations', 'protocol_with')):
        protocol = documents[doc_role]
        if protocol.get('passed') is not True or protocol['runs_index_sha256'] != index_row['sha256']:
            raise ValueError('C12 baseline protocol is not accepted')
        names = COMMON_BASELINE + (OBS_BASELINE if mode == 'with-observations' else ())
        for name in names:
            path = Path(plan['accepted_output']) / mode / name
            frozen = dict(path=str(path), sha256=protocol['data_sha256'][name], bytes=path.stat().st_size)
            add(frozen, 'payload/baseline/' + mode + '/' + name, 'accepted_c12_baseline')
        document = next(d for d in plan['accepted_documents'] if d['role'] == doc_role)
        add(document, 'payload/baseline/' + mode + '/evaluation_protocol.json', 'accepted_c12_protocol')

    generated = {'payload/reference.json': encoded(portable_ref),
                 'payload/observations.json': encoded(portable_obs),
                 'payload/runs-index.json': encoded(portable_runs)}
    file_rows = [{k: row[k] for k in ('path', 'sha256', 'bytes', 'role')} for row in specs]
    for name, data in generated.items():
        if name.casefold() in members:
            raise ValueError('Generated bundle member collides')
        file_rows.append(dict(path=name, sha256=hashlib.sha256(data).hexdigest(), bytes=len(data), role='portable_manifest'))
    manifest = dict(schema=SCHEMA, scope='Private saved-snapshot postprocessing only; not complete solver inputs or native trajectory acceptance',
                    expected_postprocess_sha256=plan['expected_postprocess_sha256'],
                    source_event_label=plan['event_label'], source_documents=provenance,
                    contract=dict(frames=274, resolutions_m=[25, 50, 100, 200], observation_records_per_group=273,
                                  absolute_tolerance=1e-12, relative_tolerance=1e-12), files=sorted(file_rows, key=lambda r: r['path']))
    output.mkdir(parents=True, exist_ok=False)
    archive = output / 'postprocess-reference.zip'
    started = time.monotonic()
    def info(name):
        item = zipfile.ZipInfo(name, date_time=(2000, 1, 1, 0, 0, 0)); item.compress_type = zipfile.ZIP_DEFLATED
        item.create_system = 3; item.external_attr = (stat.S_IFREG | 0o600) << 16
        return item
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as bundle:
        for row in sorted(specs, key=lambda r: r['path']):
            h = hashlib.sha256(); size = 0
            with row['source'].open('rb') as stream, bundle.open(info(row['path']), 'w', force_zip64=True) as target:
                for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b''):
                    h.update(chunk); size += len(chunk); target.write(chunk)
            if size != row['bytes'] or h.hexdigest() != row['sha256']:
                raise ValueError('Source changed while packing: ' + str(row['source']))
        for name, data in sorted(generated.items()):
            bundle.writestr(info(name), data)
        bundle.writestr(info('bundle-manifest.json'), encoded(manifest))
    receipt = dict(passed=True, status='private_postprocess_bundle_prepared',
                   archive_path=str(archive), archive_sha256=digest(archive), archive_bytes=archive.stat().st_size,
                   files=len(file_rows), logical_bytes=sum(r['bytes'] for r in file_rows),
                   bundle_manifest_sha256=hashlib.sha256(encoded(manifest)).hexdigest(),
                   source_documents=provenance, wall_seconds=time.monotonic()-started,
                   scope=manifest['scope'], solver_run=False)
    (output / 'bundle-preparation.json').write_bytes(encoded(receipt))
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', required=True)
    args = parser.parse_args()
    result = prepare(json.loads(Path(args.plan).read_text(encoding='utf-8')))
    print(json.dumps(result, indent=2, ensure_ascii=True))


if __name__ == '__main__':
    main()
