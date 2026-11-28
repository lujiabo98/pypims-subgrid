"""Resolve accepted release files through the public TestPyPI Simple JSON API."""
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


TEST_INDEX = 'https://test.pypi.org/simple/'
PYPI_INDEX = 'https://pypi.org/simple/'
PROJECTS = {'cpu': 'pypims-subgrid', 'cuda12': 'pypims-subgrid-cuda12'}
SDIST_NAME = 'pypims_subgrid-0.1.0.tar.gz'


def normalized(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def file_url(url, filename, host):
    parsed = urlsplit(url)
    pattern = r'/packages/[0-9a-f]{2}/[0-9a-f]{2}/[0-9a-f]{60}/' + re.escape(filename)
    if (parsed.scheme != 'https' or parsed.netloc != host or parsed.query or parsed.fragment
            or re.fullmatch(pattern, parsed.path) is None):
        raise ValueError('Unexpected package host or path: ' + filename)
    return url


def listing_record(listing, project, row):
    if project not in PROJECTS.values() or normalized(listing['name']) != project:
        raise ValueError('TestPyPI project name differs')
    filename = Path(row['file']).name
    matches = [f for f in listing['files'] if f['filename'] == filename]
    if len(matches) != 1:
        raise ValueError('Missing or ambiguous TestPyPI file: ' + filename)
    item = matches[0]
    if (item.get('yanked', False) is not False or item['hashes']['sha256'] != row['sha256']
            or item['size'] != row['bytes']):
        raise ValueError('TestPyPI file SHA, size, or yanked status differs')
    return dict(project=project, index_url=TEST_INDEX+project+'/', file=filename,
                url=file_url(item['url'], filename, 'test-files.pythonhosted.org'),
                bytes=item['size'], sha256=item['hashes']['sha256'])


def download(output, project, row):
    index = TEST_INDEX + project + '/'
    request = Request(index, headers={'Accept': 'application/vnd.pypi.simple.v1+json'})
    with urlopen(request, timeout=90) as response:
        if response.geturl() != index:
            raise ValueError('TestPyPI index redirected')
        raw = response.read()
    (output / (project+'.simple.json')).write_bytes(raw)
    record = listing_record(json.loads(raw), project, row)
    target = output/'downloads'/record['file']
    digest = hashlib.sha256()
    count = 0
    with urlopen(record['url'], timeout=90) as response, target.open('xb') as stream:
        if response.geturl() != record['url']:
            raise ValueError('TestPyPI file redirected')
        for block in iter(lambda: response.read(1024 * 1024), b''):
            count += len(block)
            if count > record['bytes']:
                raise ValueError('TestPyPI download exceeds accepted size')
            stream.write(block)
            digest.update(block)
    if count != record['bytes'] or digest.hexdigest() != record['sha256']:
        raise ValueError('TestPyPI download size or SHA differs')
    return record


def pypi_dependency_report(report):
    """Check each downloaded build or scientific wheel came from normal PyPI."""
    if report.get('version') != '1' or not report.get('install'):
        raise ValueError('Missing PyPI dependency install report')
    for item in report['install']:
        name = normalized(item['metadata']['name'])
        info = item['download_info']
        filename = urlsplit(info['url']).path.split('/')[-1]
        if (name.startswith('pypims') or not filename.endswith('.whl')
                or not re.fullmatch(r'[0-9a-f]{64}', info['archive_info']['hashes']['sha256'])):
            raise ValueError('Unexpected PyPI dependency file')
        file_url(info['url'], filename, 'files.pythonhosted.org')
