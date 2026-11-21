"""Collect checksum-accepted packages from explicit GitHub or local sources.
从显式指定的 GitHub 或本地来源汇总已验收包；不执行编译或发布。

Provider archives can include only selected packages and exact allowed_extra
metadata members. Accepted bundles contain precisely the manifest's packages.
来源压缩包只允许所选包和 allowed_extra 精确列出的元数据；汇总包只含验收产物。
"""
import argparse
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import urllib.parse
import urllib.request
import zipfile


SHA = re.compile(r'^[0-9a-f]{64}$')
LIMITS = dict(depth_eta_max_m=1e-6, depth_rmse_m=1e-7,
              momentum_tolerance_ratio=1., actual_source_relative_difference=1e-8,
              mass_relative_residual=1e-4)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def safe_name(value):
    """Require a portable canonical relative filename. / 要求可移植的规范相对路径。"""
    if not isinstance(value, str) or not value or '\\' in value or any(ord(c) < 32 for c in value):
        raise ValueError('Invalid artifact path')
    path = PurePosixPath(value)
    if path.is_absolute() or path.as_posix() != value or any(p in ('', '.', '..') for p in value.split('/')):
        raise ValueError('Unsafe artifact path: ' + value)
    for part in path.parts:
        stem = part.split('.')[0].lower()
        if any(c in '<>:"|?*' for c in part) or part.rstrip(' .') != part or stem in ('con', 'prn', 'aux', 'nul') or re.match(r'^(com|lpt)[1-9]$', stem):
            raise ValueError('Nonportable artifact path: ' + value)
    return value


def accepted_entries(manifest):
    """Preflight the complete fixed matrix before any download/output mutation.
    下载及创建输出前检查完整固定矩阵，最终仍执行原有发布关卡。
    """
    if manifest.get('passed') is not True or manifest.get('version') != '0.1.0':
        raise ValueError('Distribution acceptance is pending')
    entries = manifest.get('artifacts', [])
    expected = {(backend, platform, py, fmt)
                for backend in ('cpu', 'cuda12')
                for platform in ('windows-x86_64', 'linux-x86_64')
                for py in ('3.10', '3.11') for fmt in ('wheel', 'conda')}
    try:
        keys = {(e['backend'], e['platform'], e['python'], e['format']) for e in entries}
    except (KeyError, TypeError) as error:
        raise ValueError('Malformed artifact matrix') from error
    if keys != expected or len(entries) != len(expected):
        raise ValueError('Incomplete artifact matrix')
    for row in entries:
        if any(row.get(k) is not True for k in ('clean_install_passed', 'complete_events_passed', 'sources_unchanged', 'exact_station_times')):
            raise ValueError('Missing accepted artifact evidence')
        if not SHA.fullmatch(str(row.get('native_binary_sha256', ''))):
            raise ValueError('Missing native binary checksum')
        for field, limit in LIMITS.items():
            value = row.get(field)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= limit:
                raise ValueError('Numerical acceptance failed: ' + field)
        if sorted(row.get('resolutions_m', [])) != [25, 50, 100, 200] or row.get('duration_s') != 245700:
            raise ValueError('Incomplete numerical coverage')
    source = manifest.get('source_sdist')
    if not isinstance(source, dict) or source.get('build_verified') is not True or source.get('numeric_sources_verified') is not True:
        raise ValueError('Source distribution acceptance is missing')
    result, folded = {}, set()
    for row in entries + [source]:
        name = safe_name(row['file'])
        if name.casefold() in folded or not SHA.fullmatch(str(row.get('sha256', ''))):
            raise ValueError('Duplicate path or invalid accepted checksum')
        folded.add(name.casefold())
        result[name] = row['sha256']
    return result


def zip_members(archive):
    """Validate every member, including metadata that will not be copied.
    检查所有成员，包括不会复制的元数据，拒绝链接、穿越和重复项。
    """
    members, seen = {}, set()
    for info in archive.infolist():
        original = info.orig_filename[:-1] if info.is_dir() and info.orig_filename.endswith('/') else info.orig_filename
        safe_name(original)
        name = info.filename[:-1] if info.is_dir() else info.filename
        safe_name(name)
        if name.casefold() in seen:
            raise ValueError('Duplicate ZIP member: ' + name)
        seen.add(name.casefold())
        mode = stat.S_IFMT(info.external_attr >> 16)
        if info.flag_bits & 1 or mode not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise ValueError('Linked, encrypted or special ZIP member: ' + name)
        if not info.is_dir():
            members[name] = info
    return members


def verify_archive(path, mapping, allowed_extra, expected):
    if not isinstance(allowed_extra, list):
        raise ValueError('Metadata whitelist must be an explicit list')
    extras = [safe_name(n) for n in allowed_extra]
    if len(set(n.casefold() for n in extras)) != len(extras):
        raise ValueError('Duplicate metadata whitelist')
    selected = list(mapping.values())
    if len(set(n.casefold() for n in selected)) != len(selected) or set(selected).intersection(extras):
        raise ValueError('Duplicate selected ZIP member')
    with zipfile.ZipFile(path) as archive:
        members = zip_members(archive)
        if set(members) != set(selected) | set(extras):
            raise ValueError('Missing or extra provider ZIP files')
        for target, member in mapping.items():
            if hashlib.sha256(archive.read(members[member])).hexdigest() != expected[target]:
                raise ValueError('Accepted artifact checksum differs: ' + target)


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Never forward repository authorization to storage hosts.
    不向重定向后的存储主机转发 GitHub 认证头。
    """
    def redirect_request(self, request, fp, code, message, headers, new_url):
        redirected = super().redirect_request(request, fp, code, message, headers, new_url)
        if redirected is not None and urllib.parse.urlsplit(request.full_url).netloc != urllib.parse.urlsplit(new_url).netloc:
            redirected.remove_header('Authorization')
        return redirected


def github_source(source, repository, token, cache):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
        raise ValueError('Invalid GitHub repository')
    base = 'https://api.github.com/repos/' + repository
    opener = urllib.request.build_opener(SafeRedirect())
    headers = dict(Authorization='Bearer ' + token, Accept='application/vnd.github+json', **{'User-Agent': 'pypims-accepted-collector'})
    if source['kind'] == 'actions':
        identifier = source.get('artifact_id')
        if isinstance(identifier, bool) or not isinstance(identifier, int) or identifier < 1:
            raise ValueError('A positive Actions artifact_id is required')
        url = base + '/actions/artifacts/%d/zip' % identifier
    elif source['kind'] == 'release':
        tag, asset = source.get('tag'), source.get('asset')
        if not isinstance(tag, str) or not tag or not isinstance(asset, str) or '/' in asset or '\\' in asset:
            raise ValueError('Explicit release tag and asset are required')
        request = urllib.request.Request(base + '/releases/tags/' + urllib.parse.quote(tag, safe=''), headers=headers)
        with opener.open(request, timeout=90) as response:
            release = json.load(response)
        assets = [a for a in release['assets'] if a['name'] == asset]
        if len(assets) != 1:
            raise ValueError('Release asset missing or ambiguous')
        url = base + '/releases/assets/' + str(assets[0]['id'])
        headers['Accept'] = 'application/octet-stream'
    else:
        raise ValueError('Unsupported remote provider')
    target = cache / (source['sha256'] + '.provider')
    if target.exists():
        if target.is_symlink() or digest(target) != source['sha256']:
            raise ValueError('Provider cache checksum differs')
        return target
    temporary = target.with_suffix('.partial')
    if temporary.exists():
        raise FileExistsError('Retain the incomplete provider download: ' + str(temporary))
    with opener.open(urllib.request.Request(url, headers=headers), timeout=90) as response:
        with temporary.open('xb') as stream:
            shutil.copyfileobj(response, stream, 8 * 1024 * 1024)
    if digest(temporary) != source['sha256']:
        raise ValueError('Provider download checksum differs')
    temporary.replace(target)
    return target


def collect(manifest_path, sources, output, cache=None, repository=None, token=None, receipt=None):
    manifest_path = Path(manifest_path).resolve()
    expected = accepted_entries(json.loads(manifest_path.read_text(encoding='utf-8')))
    output, cache = Path(output), None if cache is None else Path(cache)
    if output.exists() or output.is_symlink():
        raise FileExistsError('Use a new accepted artifact directory')
    if cache is not None and cache.is_symlink():
        raise ValueError('Provider cache must not be a symbolic link')
    output, cache = output.resolve(), None if cache is None else cache.resolve()
    if receipt:
        receipt = Path(receipt)
        if receipt.exists() or receipt.is_symlink():
            raise FileExistsError('Use a new collection receipt')
        receipt = receipt.resolve()
        if receipt == output or output in receipt.parents:
            raise ValueError('Receipt must remain outside the upload directory')
    if not isinstance(sources, list) or not sources:
        raise ValueError('Explicit provider sources are required')
    covered, specs = set(), []
    for source in sources:
        if not isinstance(source, dict) or not SHA.fullmatch(str(source.get('sha256', ''))):
            raise ValueError('Every provider needs its exact SHA-256')
        mapping = source.get('members')
        if not isinstance(mapping, dict) or not mapping:
            raise ValueError('Explicit accepted-path to provider-member mapping is required')
        for target, member in mapping.items():
            safe_name(target); safe_name(member)
        if not set(mapping) <= set(expected) or covered.intersection(mapping):
            raise ValueError('Duplicate or unaccepted artifact mapping')
        covered.update(mapping)
        kind, mode = source.get('kind'), source.get('mode', 'zip')
        if kind not in ('local', 'actions', 'release') or mode not in ('zip', 'file'):
            raise ValueError('Invalid provider kind or mode')
        if mode == 'file' and (len(mapping) != 1 or source.get('allowed_extra')):
            raise ValueError('Raw file providers contain exactly one accepted artifact')
        if kind != 'local' and (not repository or not token or cache is None):
            raise ValueError('Remote sources require a cache, repository and runtime GitHub token')
        specs.append(source)
    if covered != set(expected):
        raise ValueError('Providers do not cover the complete accepted matrix')
    # No network or filesystem output mutation occurs before all manifest/spec checks.
    # 完整验收元数据与来源覆盖检查通过前，不下载或创建输出文件。
    prepared = []
    for source in specs:
        if source['kind'] == 'local':
            path = Path(source['path'])
            if path.is_symlink() or not path.is_file() or digest(path) != source['sha256']:
                raise ValueError('Local provider checksum differs')
        else:
            cache.mkdir(parents=True, exist_ok=True)
            path = github_source(source, repository, token, cache)
        if source.get('mode', 'zip') == 'zip':
            verify_archive(path, source['members'], source.get('allowed_extra', []), expected)
        elif digest(path) != expected[next(iter(source['members']))]:
            raise ValueError('Raw accepted artifact checksum differs')
        prepared.append((source, path))
    output.mkdir(parents=True, exist_ok=False)
    for source, path in prepared:
        if source.get('mode', 'zip') == 'zip':
            with zipfile.ZipFile(path) as archive:
                for target, member in source['members'].items():
                    destination = output / target
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(member) as stream, destination.open('xb') as out:
                        shutil.copyfileobj(stream, out, 8 * 1024 * 1024)
        else:
            destination = output / next(iter(source['members']))
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, destination)
    got = {p.relative_to(output).as_posix() for p in output.rglob('*') if p.is_file()}
    if got != set(expected) or any(digest(output / name) != checksum for name, checksum in expected.items()):
        raise RuntimeError('Collected files differ from the accepted matrix')
    # The unchanged publication gate remains the final authority.
    # 最后仍执行未改动的原发布关卡。
    subprocess.run([sys.executable, str(Path(__file__).with_name('release_gate.py')),
                    '--manifest', str(manifest_path), '--artifacts', str(output)], check=True)
    result = dict(passed=True, version='0.1.0', scope='Accepted artifact collection only; no registry upload',
                  manifest_sha256=digest(manifest_path), files=expected,
                  providers=[dict(kind=s['kind'], sha256=s['sha256'], members=s['members'],
                                  allowed_extra=s.get('allowed_extra', []),
                                  reference={k:s[k] for k in ('artifact_id', 'tag', 'asset') if k in s}) for s in specs])
    if receipt:
        with receipt.open('x', encoding='utf-8') as stream:
            stream.write(json.dumps(result, indent=2) + '\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    preflight = commands.add_parser('preflight', help='Check complete acceptance / 检查完整验收元数据')
    preflight.add_argument('--manifest', type=Path, required=True)
    build = commands.add_parser('collect', help='Collect exact accepted files / 汇总精确验收文件')
    for name in ('manifest', 'sources', 'output', 'cache'):
        build.add_argument('--' + name, type=Path, required=True)
    build.add_argument('--receipt', type=Path)
    build.add_argument('--repository')
    bundle = commands.add_parser('verify-bundle', help='Check an exact accepted bundle / 检查精确验收汇总包')
    for name in ('manifest', 'bundle', 'output'):
        bundle.add_argument('--'+name, type=Path, required=True)
    bundle.add_argument('--sha256', required=True)
    bundle.add_argument('--receipt', type=Path)
    args = parser.parse_args()
    if args.command == 'preflight':
        accepted_entries(json.loads(args.manifest.read_text(encoding='utf-8')))
        print('PASS: complete accepted metadata / 完整验收元数据通过')
    elif args.command == 'verify-bundle':
        expected = accepted_entries(json.loads(args.manifest.read_text(encoding='utf-8')))
        source = dict(kind='local', path=str(args.bundle), sha256=args.sha256,
                      members={name:name for name in expected})
        result = collect(args.manifest, [source], args.output, receipt=args.receipt)
        print(json.dumps(dict(passed=result['passed'], files=len(result['files']), scope=result['scope'])))
    else:
        import os
        result = collect(args.manifest, json.loads(args.sources.read_text(encoding='utf-8')),
                         args.output, args.cache, args.repository, os.environ.get('GH_TOKEN'), args.receipt)
        print(json.dumps(dict(passed=result['passed'], files=len(result['files']), scope=result['scope'])))


if __name__ == '__main__':
    main()
