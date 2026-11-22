"""Add the main label to exact conda files already verified in the test channel.
为已在测试频道核对过的 conda 文件添加 main 标签。
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen


OWNER = 'lujiabo98'
SUBDIRS = {'linux-x86_64': 'linux-64', 'windows-x86_64': 'win-64'}
NAMES = {'cpu': 'pypims-subgrid', 'cuda12': 'pypims-subgrid-cuda12'}


def check_download(label, subdir, filename, expected):
    location = '' if label == 'main' else '/label/' + label
    url = f'https://conda.anaconda.org/{OWNER}{location}/{subdir}/{quote(filename, safe="")}'
    digest = hashlib.sha256()
    with urlopen(url, timeout=90) as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise ValueError(f'{label} channel checksum differs for {subdir}/{filename}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', required=True, type=Path)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding='utf-8'))
    if manifest.get('passed') is not True or manifest.get('version') != '0.1.0':
        raise ValueError('Distribution acceptance is pending')
    entries = [e for e in manifest['artifacts'] if e['format'] == 'conda']
    expected = {(b, p, v) for b in NAMES for p in SUBDIRS for v in ('3.10', '3.11')}
    if len(entries) != 8 or {(e['backend'], e['platform'], e['python']) for e in entries} != expected:
        raise ValueError('Expected all eight accepted conda distributions')

    # Check all candidate bytes before applying any label.
    # 给任何文件添加标签前先核对全部候选产物。
    files = []
    for entry in entries:
        subdir = SUBDIRS[entry['platform']]
        package = NAMES[entry['backend']]
        filename = Path(entry['file']).name
        build = 'py' + entry['python'].replace('.', '') + '_' + entry['backend'] + '_0'
        allowed = {f'{package}-0.1.0-{build}{ext}' for ext in ('.conda', '.tar.bz2')}
        if filename not in allowed:
            raise ValueError(f'Unexpected conda filename {filename}')
        check_download('test', subdir, filename, entry['sha256'])
        files.append((package, subdir, filename, entry['sha256']))

    from binstar_client.utils import get_server_api

    token = os.environ['ANACONDA_API_TOKEN']
    if not token:
        raise ValueError('Anaconda authentication is missing')
    api = get_server_api(token=token)
    for package, subdir, filename, checksum in files:
        basename = f'{subdir}/{filename}'
        current = api.distribution(OWNER, package, '0.1.0', basename)
        if 'main' not in current.get('labels', []):
            api.add_channel('main', OWNER, package=package, version='0.1.0', filename=basename)
        check_download('main', subdir, filename, checksum)
        print('Verified main:', basename)


if __name__ == '__main__':
    main()
