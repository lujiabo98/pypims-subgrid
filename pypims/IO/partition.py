"""Partition a prepared global finite-volume case without regenerating geometry.
对已准备的总域有限体积案例分区，不重新生成任何水力几何。

Cell IDs increase south-to-north, then west-to-east, as in CartesianFvMesh.
格编号与 CartesianFvMesh 一致：先由南向北，每行由西向东。
"""
import hashlib
import csv
import json
from pathlib import Path
import shutil
import time
import numpy as np


def digest(path):
    """Hash file bytes in bounded memory. / 在有限内存中计算文件字节哈希。"""
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def read_mesh(path):
    """Read the solver's ASCII mesh and its validity rule.
    读取求解器 ASCII 网格，并使用相同的有效格判据。
    """
    with Path(path).open() as stream:
        header = {}
        for _ in range(6):
            key, value = stream.readline().split()
            header[key.lower()] = float(value)
        array = np.loadtxt(stream, ndmin=2)
    shape = (int(header['nrows']), int(header['ncols']))
    if array.shape != shape or not np.isfinite(array).all() or header['cellsize'] <= 0:
        raise ValueError('Invalid Cartesian mesh')
    return array, header


def layout(valid, count, row_cuts=None):
    """Balance physical cells by rows and construct explicit one-row halo maps.
    按行平衡物理格数，并建立显式的一行晕区映射。
    """
    valid = np.asarray(valid, dtype=bool)
    if valid.ndim != 2 or isinstance(count, bool) or int(count) != count or count < 1:
        raise ValueError('Partition count must be a positive integer on a 2-D mesh')
    count = int(count)
    south = valid[::-1]
    row_counts = south.sum(axis=1)
    nonempty = np.flatnonzero(row_counts)
    if len(nonempty) < count:
        raise ValueError('Too few nonempty rows for the requested partition count')
    ny, nx = valid.shape
    if row_cuts is None:
        cumulative = row_counts[nonempty].cumsum()
        cuts, previous = [0], 0
        for rank in range(1, count):
            candidates = np.arange(previous + 1, len(nonempty) - (count - rank) + 1)
            index = int(candidates[np.argmin(np.abs(cumulative[candidates - 1] - cumulative[-1] * rank / count))])
            cuts.append(int(nonempty[index]))
            previous = index
        cuts.append(ny)
    else:
        cuts = [0] + list(row_cuts) + [ny]
        if len(cuts) != count + 1 or any(isinstance(v, bool) or int(v) != v for v in cuts):
            raise ValueError('Expected N-1 integer row cuts')
        cuts = [int(v) for v in cuts]
        if any(a >= b for a, b in zip(cuts, cuts[1:])):
            raise ValueError('Row cuts must be strictly increasing inside the mesh')
    ids = np.full(valid.shape, -1, dtype=np.int64)
    ids[south] = np.arange(int(south.sum()))
    owner = np.empty(int(south.sum()), dtype=np.int32)
    partitions = []
    for rank, (lo, hi) in enumerate(zip(cuts, cuts[1:])):
        physical = ids[lo:hi]
        physical = physical[physical >= 0]
        if not len(physical):
            raise ValueError('A partition contains no physical cells')
        owner[physical] = rank
    for rank, (lo, hi) in enumerate(zip(cuts, cuts[1:])):
        lower, upper = max(0, lo - 1), min(ny, hi + 1)
        selected = ids[lower:upper]
        global_ids = selected[selected >= 0]
        owners = owner[global_ids]
        partitions.append(dict(rank=rank, physical_rows=[lo, hi], local_rows=[lower, upper],
                               global_ids=global_ids.tolist(), owners=owners.tolist(),
                               owned_local_ids=np.flatnonzero(owners == rank).tolist(),
                               halo_local_ids=np.flatnonzero(owners != rank).tolist(),
                               neighbors=sorted(set(owners.tolist()) - {rank})))
    local_indices = [{g: j for j, g in enumerate(p['global_ids'])} for p in partitions]
    interfaces = []
    # Only real four-neighbor faces can connect partitions; diagonal contact cannot.
    # 只有真实四邻面可以连接分区，对角接触不视为水力连接。
    for row in range(ny - 1):
        for col in range(nx):
            a, b = int(ids[row, col]), int(ids[row + 1, col])
            if a < 0 or b < 0 or owner[a] == owner[b]:
                continue
            left, right = int(owner[a]), int(owner[b])
            interfaces.append([left, local_indices[left][a], 2, right, local_indices[right][b], 0])
    result = dict(schema='pypims-partitions-v1', global_cells=int(south.sum()), shape=[ny, nx],
                  count=count, row_cuts=cuts, partitions=partitions, interfaces=interfaces)
    validate_layout(result, valid)
    return result


def validate_layout(plan, valid):
    """Verify ownership, halo sources and every physical four-neighbor relation.
    核对所有权、晕区来源及每个物理格的四邻关系。
    """
    ny, nx = valid.shape
    ids = np.full((ny, nx), -1, dtype=np.int64)
    ids[valid[::-1]] = np.arange(plan['global_cells'])
    seen = np.zeros(plan['global_cells'], dtype=np.int32)
    maps = []
    for part in plan['partitions']:
        gids = np.array(part['global_ids'])
        own = np.array(part['owned_local_ids'])
        seen[gids[own]] += 1
        maps.append({int(g): j for j, g in enumerate(gids)})
    if not np.all(seen == 1):
        raise ValueError('Physical ownership is incomplete or duplicated')
    positions = np.argwhere(ids >= 0)
    for part in plan['partitions']:
        rank = part['rank']
        for j, (g, owner) in enumerate(zip(part['global_ids'], part['owners'])):
            if g not in maps[owner] or plan['partitions'][owner]['owners'][maps[owner][g]] != owner:
                raise ValueError('Halo has no unique physical source')
            if owner != rank:
                continue
            row, col = positions[g]
            for dr, dc in ((-1, 0), (0, 1), (1, 0), (0, -1)):
                rr, cc = row + dr, col + dc
                if 0 <= rr < ny and 0 <= cc < nx and ids[rr, cc] >= 0 and int(ids[rr, cc]) not in maps[rank]:
                    raise ValueError('A physical neighbor is missing from the local halo')
    for a, i, face_a, b, j, face_b in plan['interfaces']:
        ga, gb = plan['partitions'][a]['global_ids'][i], plan['partitions'][b]['global_ids'][j]
        if ga >= gb or face_a != 2 or face_b != 0:
            raise ValueError('Interface owner/orientation differs from global ordering')
    return True


def _slice_field(source, target, global_ids, local_valid, global_count):
    """Keep numeric strings unchanged while mapping cell and boundary IDs.
    映射格号和边界格号时保留原数值字符串，不额外舍入。
    """
    lines = source.read_text().splitlines()
    if not lines or lines[0] != '$Element Number':
        shutil.copy2(str(source), str(target))
        return
    size = int(lines[1])
    if size != global_count:
        raise ValueError('Global field size differs from the mesh: ' + str(source))
    values = {}
    for line in lines[3:3 + size]:
        cell, value = line.split(None, 1)
        if int(cell) in values:
            raise ValueError('Duplicate input cell ID')
        values[int(cell)] = value
    if set(values) != set(range(size)):
        raise ValueError('Global field IDs are incomplete')
    output = ['$Element Number', str(len(global_ids)), '$Element_id  Value']
    output.extend(str(j) + ' ' + values[g] for j, g in enumerate(global_ids))
    rest = lines[3 + size:]
    if rest:
        if rest[0] != '$Boundary Numbers':
            raise ValueError('Unrecognized boundary section')
        boundaries = {int(line.split()[0]): ' '.join(line.split()[1:]) for line in rest[3:3 + int(rest[1])]}
        padded = np.pad(local_valid[::-1], 1)
        interior = padded[1:-1, 1:-1]
        edge = interior & ~(padded[:-2, 1:-1] & padded[2:, 1:-1] & padded[1:-1, :-2] & padded[1:-1, 2:])
        boundary_ids = np.flatnonzero(edge[interior])
        output += ['$Boundary Numbers', str(len(boundary_ids)), '$Element_id  Value']
        for j in boundary_ids:
            # Artificial boundaries surround halo cells only; owned cells keep true boundaries.
            # 人工边界仅位于晕区外缘，物理格保留真实边界定义。
            output.append(str(j) + ' ' + boundaries.get(global_ids[j], '2 0 0'))
    target.write_text('\n'.join(output) + '\n')


def partition_case(case_dir, count, devices=None, row_cuts=None):
    """Slice frozen global inputs into N sections, including all SGS table rows.
    将冻结总域输入切片为 N 个分区，包括全部 SGS 水力表行。

    Existing partition manifests are immutable; choose a new case directory.
    已存在的分区清单不可覆盖；重复试验请使用新的案例目录。
    """
    started = time.monotonic()
    if isinstance(count, bool) or int(count) != count or count < 1:
        raise ValueError('Partition count must be a positive integer')
    count = int(count)
    case = Path(case_dir).resolve()
    source = case / 'input'
    if (source / 'partition.json').exists() or any((case / str(i)).exists() for i in range(int(count))):
        raise FileExistsError('Partition destination already exists; use a new case')
    array, header = read_mesh(source / 'mesh/DEM.txt')
    valid = array > header['nodata_value']
    plan = layout(valid, count, row_cuts)
    count = plan['count']
    devices = list(range(count)) if devices is None else np.asarray(devices).reshape(-1).tolist()
    if len(devices) != count or len(set(devices)) != count or any(isinstance(d, bool) or int(d) != d or d < 0 for d in devices):
        raise ValueError('Provide N distinct nonnegative logical CUDA device IDs')
    plan['devices'] = list(map(int, devices))
    plan['global_input_sha256'] = {p.relative_to(source).as_posix(): digest(p) for p in sorted(source.rglob('*')) if p.is_file()}
    global_count = plan['global_cells']
    table_files = sorted((source / 'mesh').glob('SGS_*.dat'))
    levels = None
    table_columns = {}
    for path in table_files:
        if path.stat().st_size % (4 * global_count):
            raise ValueError('Invalid global SGS table size: ' + str(path))
        columns = path.stat().st_size // (4 * global_count)
        if columns != 1:
            if levels is not None and levels != columns:
                raise ValueError('SGS table level counts differ')
            levels = columns
        table_columns[path.name] = columns
    if (source / 'mesh/sgs_ratio.txt').exists() or table_files:
        expected = {'SGS_Cell_' + name + '.dat' for name in
                    ('Vol', 'Z', 'Z_from_Vol', 'Aw', 'Pw', 'MinZ', 'MaxZ', 'MaxVol', 'MaxAw', 'MaxPw')}
        expected.update('SGS_Face' + face + '_' + name + '.dat' for face in 'ENWS'
                        for name in ('Area', 'Width', 'MinZ', 'MaxZ', 'MaxArea', 'MaxWidth'))
        if {p.name for p in table_files} != expected or levels is None or levels < 2:
            raise ValueError('Incomplete global SGS geometry')
        for name, columns in table_columns.items():
            scalar = any(name.endswith('_' + s + '.dat') for s in ('MinZ', 'MaxZ', 'MaxVol', 'MaxAw', 'MaxPw', 'MaxArea', 'MaxWidth'))
            if columns != (1 if scalar else levels):
                raise ValueError('Invalid SGS table dimensions: ' + name)
    plan['table_levels'] = levels
    gauges_path = source / 'field/gauges_pos.dat'
    gauges = np.loadtxt(str(gauges_path), ndmin=2) if gauges_path.exists() and gauges_path.stat().st_size else np.empty((0, 2))
    if gauges.size and (gauges.shape[1] not in (2, 3) or not np.isfinite(gauges).all()):
        raise ValueError('Invalid gauge coordinates')
    positions = np.argwhere(valid[::-1])
    centers = np.column_stack([header['xllcorner'] + (positions[:, 1] + .5) * header['cellsize'],
                               header['yllcorner'] + (positions[:, 0] + .5) * header['cellsize']])
    gauge_cells = [int(np.argmin(np.sqrt(((centers - xy[:2]) ** 2).sum(axis=1)))) for xy in gauges]
    plan['gauge_global_cells'] = gauge_cells
    for name in ('audit_state.bin', 'audit_inflow_cumulative.dat', 'audit_one_step.enabled'):
        if (source / name).exists():
            raise ValueError('Counterfactual audit inputs require a separate single-domain audit: ' + name)
    for part in plan['partitions']:
        rank = part['rank']
        folder = case / str(rank)
        target = folder / 'input'
        (target / 'mesh').mkdir(parents=True)
        (target / 'field').mkdir()
        (folder / 'output').mkdir()
        lower, upper = part['local_rows']
        local = array[array.shape[0] - upper:array.shape[0] - lower]
        local_header = dict(header, nrows=upper - lower, yllcorner=header['yllcorner'] + lower * header['cellsize'])
        with (target / 'mesh/DEM.txt').open('w') as stream:
            for key in ('ncols', 'nrows', 'xllcorner', 'yllcorner', 'cellsize', 'nodata_value'):
                stream.write('{} {:.17g}\n'.format(key, local_header[key]))
            np.savetxt(stream, local, fmt='%.17g')
        for path in sorted(source.iterdir()):
            if path.is_file() and path.name not in ('device_setup.dat', 'audit_local.dat'):
                shutil.copy2(str(path), str(target / path.name))
        (target / 'device_setup.dat').write_text(str(devices[rank]) + '\n')
        for path in sorted((source / 'field').iterdir()):
            if not path.is_file() or path.name == 'gauges_pos.dat':
                continue
            _slice_field(path, target / 'field' / path.name, part['global_ids'], local > header['nodata_value'], global_count)
        owned = {part['global_ids'][j] for j in part['owned_local_ids']}
        diagnostic = source / 'audit_local.dat'
        if diagnostic.exists():
            tokens = diagnostic.read_text().split()
            windows = int(tokens[0])
            selected_ids = [int(v) for v in tokens[1 + 2 * windows:]]
            if any(g < 0 or g >= global_count for g in selected_ids):
                raise ValueError('Invalid global diagnostic cell ID')
            mapping = {g: j for j, g in enumerate(part['global_ids'])}
            local_ids = [mapping[g] for g in selected_ids if g in owned]
            if local_ids:
                (target / 'audit_local.dat').write_text(' '.join(tokens[:1 + 2 * windows]) + '\n' +
                                                       '\n'.join(map(str, local_ids)) + '\n')
        gauge_indices = [j for j, g in enumerate(gauge_cells) if g in owned]
        part['gauge_indices'] = gauge_indices
        (target / 'field/gauges_pos.dat').write_text('\n'.join(' '.join(format(v, '.17g') for v in gauges[j]) for j in gauge_indices))
        gauge_map = {g: j for j, g in enumerate(part['global_ids'])}
        (target / 'field/gauges_cell_ids.dat').write_text('\n'.join(str(gauge_map[gauge_cells[j]]) for j in gauge_indices))
        for path in sorted((source / 'mesh').iterdir()):
            if not path.is_file() or path.name == 'DEM.txt':
                continue
            if path.name in table_columns:
                values = np.memmap(str(path), dtype='<f4', mode='r', shape=(global_count, table_columns[path.name]))
                selected = np.asarray(values[part['global_ids']])
                selected.tofile(str(target / 'mesh' / path.name))
                actual = np.fromfile(str(target / 'mesh' / path.name), dtype='<f4').reshape(selected.shape)
                if not np.array_equal(actual, selected):
                    raise RuntimeError('SGS table slice changed bits')
                del values, selected, actual
            else:
                shutil.copy2(str(path), str(target / 'mesh' / path.name))
        part['input_sha256'] = {p.relative_to(target).as_posix(): digest(p) for p in sorted(target.rglob('*')) if p.is_file()}
    # A simple numeric protocol is parsed independently by the C++ coordinator.
    # 简单的数值协议由 C++ 协调器独立读取，不依赖 JSON 库。
    lines = ['PYPIMS_PARTITIONS_V1', '{} {} {}'.format(count, global_count, len(plan['interfaces']))]
    for part, device in zip(plan['partitions'], devices):
        lines.append('{} {} {}'.format(part['rank'], int(device), len(part['global_ids'])))
        lines.extend('{} {}'.format(g, owner) for g, owner in zip(part['global_ids'], part['owners']))
    lines.extend(' '.join(map(str, face)) for face in plan['interfaces'])
    (source / 'partition.dat').write_text('\n'.join(lines) + '\n')
    plan['protocol_sha256'] = digest(source / 'partition.dat')
    plan['preprocessing_seconds'] = time.monotonic() - started
    (source / 'partition.json').write_text(json.dumps(plan, indent=2), encoding='utf-8')
    return plan


def validate_case(case_dir):
    """Verify frozen inputs and explicit mappings before creating CUDA workers.
    在创建 CUDA 工作线程前核验冻结输入及显式映射。
    """
    case = Path(case_dir).resolve()
    source = case / 'input'
    if not (source / 'partition.json').exists():
        # N=1 uses the same partitioned entry point and protocol.
        # N=1 同样使用分区入口与相同协议。
        devices = np.loadtxt(str(source / 'device_setup.dat'), ndmin=1).tolist()
        if len(devices) != 1:
            raise ValueError('Missing explicit partition manifest; regenerate global-first inputs')
        partition_case(case, 1, devices)
    plan = json.loads((source / 'partition.json').read_text(encoding='utf-8'))
    if plan['schema'] != 'pypims-partitions-v1':
        raise ValueError('Unsupported partition manifest version')
    if digest(source / 'partition.dat') != plan['protocol_sha256']:
        raise ValueError('Partition protocol hash differs from frozen manifest')
    array, header = read_mesh(source / 'mesh/DEM.txt')
    validate_layout(plan, array > header['nodata_value'])
    for name, expected in plan['global_input_sha256'].items():
        if digest(source / name) != expected:
            raise ValueError('Frozen global input changed: ' + name)
    for part in plan['partitions']:
        local = case / str(part['rank']) / 'input'
        for name, expected in part['input_sha256'].items():
            if digest(local / name) != expected:
                raise ValueError('Frozen partition input changed: {}/{}'.format(part['rank'], name))
        (local.parent / 'output').mkdir(exist_ok=True)
    (case / 'output').mkdir(exist_ok=True)
    return plan


def _write_ascii(path, packed, valid, header):
    """Write the solver's six-decimal raster format, preserving global NoData.
    使用求解器六位小数栅格格式，保留总域 NoData。
    """
    south = np.full(valid.shape, header['nodata_value'])
    south[valid[::-1]] = packed
    with path.open('w') as stream:
        for key in ('ncols', 'nrows', 'xllcorner', 'yllcorner', 'cellsize', 'nodata_value'):
            stream.write('{} {:.17g}\n'.format(key, header[key]))
        np.savetxt(stream, south[::-1], fmt='%.6f')


def merge_outputs(case_dir):
    """Join owned cells, gauges, backups and budgets without counting halos.
    按物理格所有权拼接栅格、测站、备份及水量账本，不重复统计晕区。
    """
    started = time.monotonic()
    case = Path(case_dir).resolve()
    plan = json.loads((case / 'input/partition.json').read_text(encoding='utf-8'))
    parts = plan['partitions']
    folders = [case / str(p['rank']) / 'output' for p in parts]
    out = case / 'output'
    out.mkdir(exist_ok=True)
    array, header = read_mesh(case / 'input/mesh/DEM.txt')
    valid = array > header['nodata_value']
    size = plan['global_cells']
    indices = [np.asarray(p['owned_local_ids'], dtype=int) for p in parts]
    global_ids = [np.asarray(p['global_ids'], dtype=int)[j] for p, j in zip(parts, indices)]

    def join(values):
        shape = (size,) + values[0].shape[1:]
        result = np.empty(shape, dtype=values[0].dtype)
        seen = np.zeros(size, dtype=int)
        for data, owned, gids, p in zip(values, indices, global_ids, parts):
            if data.shape[0] != len(p['global_ids']):
                raise ValueError('Output cell count differs from explicit map')
            result[gids] = data[owned]
            seen[gids] += 1
        if not np.all(seen == 1) or not np.isfinite(result).all():
            raise ValueError('Output has duplicated/missing cells or non-finite values')
        return result

    rows = []
    for folder in folders:
        with (folder / 'state_index.csv').open() as stream:
            rows.append(list(csv.DictReader(stream)))
    if any(len(x) != len(rows[0]) for x in rows):
        raise ValueError('Partitions have different output counts')
    merged_index = []
    for sequence, ref in enumerate(rows[0]):
        values = []
        for records, folder, part in zip(rows, folders, parts):
            record = records[sequence]
            if any(record[key] != ref[key] for key in ('sequence', 'time_s', 'columns', 'file')):
                raise ValueError('Partitions have different output times or schema')
            if int(record['cells']) != len(part['global_ids']) or record['columns'] != '4':
                raise ValueError('Invalid exact output shape')
            values.append(np.fromfile(str(folder / record['file']), dtype='<f8').reshape(-1, 4))
        join(values).tofile(str(out / ref['file']))
        merged_index.append(dict(ref, cells=str(size)))
    with (out / 'state_index.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=('sequence', 'time_s', 'cells', 'columns', 'file'))
        writer.writeheader()
        writer.writerows(merged_index)
    maximum = join([np.fromfile(str(f / 'maximum_depth.bin'), dtype='<f8') for f in folders])
    maximum.tofile(str(out / 'maximum_depth.bin'))
    metadata = json.loads((folders[0] / 'precise_output.json').read_text())
    metadata['cells'] = size
    (out / 'precise_output.json').write_text(json.dumps(metadata, indent=2))

    # The raw record supplies numbers; existing names retain the public raster API.
    # 数值取自无损记录；文件名保持公开栅格输出接口。
    names = {p.name for p in folders[0].glob('*.asc')}
    if any({p.name for p in f.glob('*.asc')} != names for f in folders):
        raise ValueError('Partition raster file sets differ')
    record_by_time = {format(float(r['time_s']), '.6g'): r for r in merged_index}
    for name in sorted(names):
        stem = Path(name).stem
        if stem.startswith('h_max_'):
            values = maximum
        else:
            field, time_text = stem.rsplit('_', 1)
            if field not in ('h', 'eta', 'hUx', 'hUy') or time_text not in record_by_time:
                raise ValueError('Raster has no matching exact state record: ' + name)
            record = record_by_time[time_text]
            values = np.fromfile(str(out / record['file']), dtype='<f8').reshape(size, 4)[:, ('h', 'eta', 'hUx', 'hUy').index(field)]
        _write_ascii(out / name, values, valid, header)

    gauge_count = len(plan['gauge_global_cells'])
    for name, width in (('h_gauges.dat', 1), ('eta_gauges.dat', 1), ('hU_gauges.dat', 2)):
        times, result = None, None
        seen = np.zeros(gauge_count, dtype=int)
        for part, folder in zip(parts, folders):
            selection = part['gauge_indices']
            if not selection:
                if (folder / name).exists() and (folder / name).stat().st_size:
                    raise ValueError('An empty gauge partition wrote phantom stations')
                continue
            data = np.loadtxt(str(folder / name), ndmin=2)
            if data.shape[1] != 1 + width * len(selection):
                raise ValueError('Gauge component count differs')
            if times is None:
                times = data[:, 0]
                result = np.empty((len(times), gauge_count, width))
            if not np.array_equal(times, data[:, 0]):
                raise ValueError('Partition gauge timestamps differ')
            result[:, selection, :] = data[:, 1:].reshape(len(times), len(selection), width)
            seen[selection] += 1
        if gauge_count and not np.all(seen == 1):
            raise ValueError('Gauge ownership is incomplete or duplicated')
        if times is None:
            (out / name).write_text('')
        else:
            np.savetxt(str(out / name), np.column_stack([times, result.reshape(len(times), -1)]), fmt='%.17g')

    backup_names = {p.name for p in folders[0].glob('*backup*.dat')}
    if any({p.name for p in f.glob('*backup*.dat')} != backup_names for f in folders):
        raise ValueError('Partition backup timestamps differ')
    for name in sorted(backup_names):
        values = []
        for folder, part in zip(folders, parts):
            lines = (folder / name).read_text().splitlines()
            count = int(lines[1])
            if count != len(part['global_ids']):
                raise ValueError('Invalid backup cell count')
            data = [line.split() for line in lines[3:3 + count]]
            if [int(v[0]) for v in data] != list(range(count)):
                raise ValueError('Invalid backup local IDs')
            values.append(np.asarray([v[1:] for v in data], dtype=float))
        merged = join(values)
        template = (case / 'input/field' / ('hU.dat' if name.startswith('hU_') else 'h.dat')).read_text().splitlines()
        boundary = template[3 + size:]
        lines = ['$Element Number', str(size), '$Element_id  Value']
        lines += [str(j) + ' ' + ' '.join(format(v, '.20e') for v in row) for j, row in enumerate(merged)]
        (out / name).write_text('\n'.join(lines + boundary) + '\n')

    mass_files = [f / 'mass_balance.csv' for f in folders]
    if any(p.exists() for p in mass_files):
        if not all(p.exists() for p in mass_files):
            raise ValueError('Mass diagnostics must be enabled on all partitions')
        # Stream complete step ledgers to keep full events bounded in memory.
        # 逐行汇总完整时间步账本，控制全事件的内存占用。
        import contextlib
        with contextlib.ExitStack() as stack:
            readers = [csv.DictReader(stack.enter_context(p.open())) for p in mass_files]
            fields = list(readers[0].fieldnames)
            fields += sorted(set().union(*(r.fieldnames for r in readers)) - set(fields))
            stream = stack.enter_context((out / 'mass_balance.csv').open('w', newline=''))
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            while True:
                records = [next(r, None) for r in readers]
                if all(r is None for r in records):
                    break
                if any(r is None for r in records):
                    raise ValueError('Partition budget lengths differ')
                row = {}
                for key in fields:
                    values = [float(r.get(key, 0)) for r in records]
                    if key in ('step', 'time_s', 'dt_s'):
                        if len(set(values)) != 1:
                            raise ValueError('Partition budget timestamps differ')
                        row[key] = records[0][key]
                    elif key in ('min_h_after_advection_m', 'min_draining_factor'):
                        row[key] = format(min(values), '.17g')
                    else:
                        row[key] = format(sum(values), '.17g')
                writer.writerow(row)
    report = dict(schema='pypims-output-merge-v1', passed=True, physical_cells=size,
                  partitions=len(parts), outputs=len(merged_index), gauges=gauge_count,
                  merge_seconds=time.monotonic() - started,
                  partition_protocol_sha256=plan['protocol_sha256'],
                  performance=[json.loads((f / 'performance.json').read_text()) for f in folders])
    (out / 'merge_report.json').write_text(json.dumps(report, indent=2))
    return report
