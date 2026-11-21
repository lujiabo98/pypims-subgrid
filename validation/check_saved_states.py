"""Check every saved binary64 state without executing the solver.
不重新运行求解器，逐一核验保存的双精度状态。
"""
import argparse
from array import array
import csv
import hashlib
import json
import math
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    results = []
    for index in sorted(root.rglob('state_index.csv')):
        digest, frames, minimum = hashlib.sha256(), 0, float('inf')
        with index.open() as stream:
            for row in csv.DictReader(stream):
                if not math.isfinite(float(row['time_s'])) or int(row['columns']) != 4:
                    raise AssertionError('Invalid state schema: ' + str(index))
                file = index.parent / row['file']
                data = file.read_bytes()
                if len(data) != 8 * 4 * int(row['cells']):
                    raise AssertionError('Incomplete state: ' + str(file))
                values = array('d')
                values.frombytes(data)
                if sys.byteorder != 'little':
                    values.byteswap()
                if not all(math.isfinite(v) for v in values):
                    raise AssertionError('Non-finite state: ' + str(file))
                minimum = min(minimum, min(values[::4]))
                if minimum < -1e-12:
                    raise AssertionError('Unexplained negative depth: ' + str(file))
                digest.update(row['file'].encode('utf-8'))
                digest.update(hashlib.sha256(data).digest())
                frames += 1
        if not frames:
            raise AssertionError('Empty state index: ' + str(index))
        results.append(dict(index=index.relative_to(root).as_posix(), frames=frames,
                            minimum_depth_m=minimum, aggregate_state_sha256=digest.hexdigest(), passed=True))
    if not results:
        raise AssertionError('No exact state output found')
    report = dict(passed=True, root=str(root), cases=len(results), frames=sum(x['frames'] for x in results), results=results)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2)
    print(json.dumps({k: v for k, v in report.items() if k != 'results'}))


if __name__ == '__main__':
    main()
