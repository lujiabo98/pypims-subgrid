"""Replay the 16 accepted physical fixtures with single- and N-GPU execution.
用单卡与 N 卡入口复跑已验收的 16 项物理算例。

Only the environment adapter is replaced; the frozen fixture generator is reused.
仅替换环境适配器，复用冻结的算例生成函数。
"""
import argparse
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import numpy as np
from pypims import IO, flood
from pypims.IO.partition import partition_case, digest
from check_multigpu import compare


def physical_oracle(spec, case):
    """Apply the original analytic/conservation criteria without relaxed tolerances.
    使用原解析解及守恒判据，不放宽容差。
    """
    output = case / 'output'
    name = spec['name']
    end = format(spec['T'], '.6g')
    h = np.loadtxt(str(output / ('h_' + end + '.asc')), skiprows=6)
    initial = np.loadtxt(str(output / 'h_0.asc'), skiprows=6)
    v0 = float(initial.sum() * spec['dx'] ** 2)
    minimum = float('inf')
    with (output / 'mass_balance.csv').open() as stream:
        for row in csv.DictReader(stream):
            minimum = min(minimum, float(row['min_h_after_advection_m']))
    volume = float(row['volume_m3'])
    result = dict(name=name, finite=bool(np.isfinite(h).all()), min_h_before_source=minimum,
                  volume_initial=v0, volume_final=volume,
                  ledger_mass_residual_m3=float(row['cumulative_balance_residual_m3']))
    if name.startswith('friction'):
        hu = np.loadtxt(str(output / ('hUx_' + end + '.asc')), skiprows=6)
        velocity = float((hu / h)[8:12, 8:12].mean())
        u0 = spec['q0'] / spec['h0']
        analytic = u0 / (1 + 9.81 * .055 ** 2 * spec['h0'] ** (-4 / 3) * u0 * spec['T'])
        error = abs(velocity - analytic) / analytic
        result.update(relative_velocity_error=error, central_velocity=velocity, analytic_velocity=analytic, passed=error < .025)
    elif name == 'fall':
        result['passed'] = 0 < volume < v0
    else:
        expected = v0 + spec['rain'] * spec['T'] * (spec['n'] * spec['dx']) ** 2 + (spec['T'] if name.startswith('discharge') else 0.)
        error = abs(volume - expected) / max(expected, 1.)
        result.update(expected_volume=expected, relative_mass_error=error, passed=error <= 1e-6)
        if name in ('lake', 'step_lake', 'stage', 'half_valid'):
            eta = np.loadtxt(str(output / ('eta_' + end + '.asc')), skiprows=6)
            result['max_eta_error'] = float(np.abs(eta - 1.).max())
            result['passed'] &= result['max_eta_error'] < 1e-4
        if name.startswith('head_step'):
            change = float((h - initial)[initial > .3].sum() * spec['dx'] ** 2)
            result['higher_head_half_volume_change_m3'] = change
            result['passed'] &= change < 0
    result['passed'] = bool(result['passed'] and result['finite'] and minimum >= -1e-12)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output')
    parser.add_argument('--run-case')
    parser.add_argument('--multi', action='store_true')
    parser.add_argument('--devices', nargs='+', type=int, default=[0, 1])
    args = parser.parse_args()
    if args.run_case:
        raise SystemExit((flood.run_mgpus if args.multi else flood.run)(args.run_case))
    out = Path(args.output).resolve()
    out.mkdir(parents=True, exist_ok=False)
    audit = Path(__file__).resolve().parents[1] / 'audit'
    if not (audit / 'run_tests.py').exists():
        audit = Path(flood.__file__).resolve().parents[1] / 'audit'
    sys.path.insert(0, str(audit))
    import run_tests as legacy
    legacy.load = lambda label: (np, IO, flood)
    specifications = legacy.prepare('installed-package', out / 'single')
    if len(specifications) != 16:
        raise AssertionError('Frozen fixture count changed')
    report = dict(binary=flood.__file__, binary_sha256=digest(flood.__file__), tests=[], passed=False)
    for spec in specifications:
        single = Path(spec['folder'])
        (single / 'input/device_setup.dat').write_text(str(args.devices[0]) + '\n')
        (single / 'input/precise_output.enabled').touch()
        multi = out / 'multi' / spec['name']
        shutil.copytree(str(single / 'input'), str(multi / 'input'))
        partition_case(multi, len(args.devices), args.devices)
        for case, multi_flag in ((single, False), (multi, True)):
            command = [sys.executable, __file__, '--run-case', str(case)] + (['--multi'] if multi_flag else [])
            with (case / 'solver.log').open('wb') as stream:
                result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, timeout=120)
            if result.returncode:
                raise RuntimeError('Regression failed: ' + str(case / 'solver.log'))
        physical = [physical_oracle(spec, p) for p in (single, multi)]
        agreement = compare(single, multi)
        item = dict(name=spec['name'], physical=physical, agreement=agreement, passed=all(r['passed'] for r in physical))
        report['tests'].append(item)
        report['passed'] = all(r['passed'] for r in report['tests'])
        (out / 'results.json').write_text(json.dumps(report, indent=2))
        print(json.dumps(item), flush=True)
        if not item['passed']:
            raise AssertionError('Original physical acceptance criterion failed')


if __name__ == '__main__':
    main()
