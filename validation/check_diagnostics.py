"""Verify that optional diagnostics do not change single/N-GPU predictions.
验证可选诊断不改变单卡/N 卡预测状态。
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import numpy as np
from pypims import flood
from pypims.IO.partition import partition_case


def snapshots(folder):
    with (folder / 'output/state_index.csv').open() as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        yield float(row['time_s']), np.fromfile(str(folder / 'output' / row['file']), dtype='<f8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixtures', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--devices', nargs='+', type=int, default=[0, 1])
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    results = []
    for name in ('heterogeneous-flow', 'dam-break', 'source-sink', 'limited-step'):
        reference = None
        for mode, diagnostics in (('single', True), ('single', False), ('multi', True), ('multi', False)):
            case = args.output / name / (mode + ('-on' if diagnostics else '-off'))
            shutil.copytree(str(args.fixtures / name / 'single/input'), str(case / 'input'))
            (case / 'output').mkdir()
            (case / 'input/device_setup.dat').write_text(str(args.devices[0]) + '\n')
            if not diagnostics:
                for filename in ('audit_mass_balance.enabled', 'audit_local.dat'):
                    (case / 'input' / filename).unlink()
            if mode == 'multi':
                partition_case(case, len(args.devices), args.devices)
            (flood.run_mgpus if mode == 'multi' else flood.run)(str(case))
            data = list(snapshots(case))
            if reference is None:
                reference = case
                baseline = data
            if len(baseline) != len(data):
                raise AssertionError('Diagnostic switch changed output coverage')
            for (t, a), (u, b) in zip(baseline, data):
                if t != u or not np.isfinite(a).all() or not np.isfinite(b).all():
                    raise AssertionError('Invalid or inconsistent output')
                np.testing.assert_array_equal(a, b)
            for field in ('h', 'eta', 'hU'):
                a = np.loadtxt(str(reference / 'output' / (field + '_gauges.dat')), ndmin=2)
                b = np.loadtxt(str(case / 'output' / (field + '_gauges.dat')), ndmin=2)
                np.testing.assert_array_equal(a, b)
            for folder in ([case] if mode == 'single' else [case / str(rank) for rank in range(len(args.devices))]):
                if (folder / 'output/mass_balance.csv').exists() != diagnostics:
                    raise AssertionError('Diagnostic switch was not honored')
                if (folder / 'output/local_steps.bin').exists() != diagnostics:
                    raise AssertionError('Local diagnostic switch was not honored')
            results.append(dict(case=name, mode=mode, diagnostics=diagnostics, frames=len(data),
                                bitwise_equal=True, passed=True))
    binary=flood.backend_info('cuda')['path']
    report = dict(passed=True, binary=binary,
                  binary_sha256=hashlib.sha256(Path(binary).read_bytes()).hexdigest(),
                  devices=args.devices, tests=results,
                  scope='Mass/local diagnostics on/off; precise output retained in every case for comparison')
    (args.output / 'results.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
