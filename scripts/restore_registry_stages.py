"""Restore successful installation stages from an immutable full registry run on main.
从主分支既有完整测试仓作业的原始附件恢复已通过的安装阶段。
"""
import argparse
import base64
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.request import Request, urlopen
import zipfile

from collect_accepted import accepted_entries, github_source, zip_members


STEPS = {
    'pip': 'Download exact TestPyPI pair, install CPU controls, then import add-on',
    'sdist': 'Install the exact TestPyPI source archive in a separate CPU prefix',
    'conda-cpu': 'Resolve actual conda test-label CPU package (CI target only)',
    'conda-paired': 'Resolve actual conda test-label add-on (simulated CUDA target; no GPU execution)',
}
SOLVES = {'conda-cpu': 'conda-cpu-solve.json', 'conda-paired': 'conda-addon-solve.json'}
PLATFORMS = {'windows-2022': 'windows-x86_64', 'ubuntu-22.04': 'linux-x86_64'}
FULL_NAMES = {'test-registry-%s-py%s' % (os_name, abi) for os_name in PLATFORMS for abi in ('3.10', '3.11')}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def api(repository, token, suffix):
    req = Request('https://api.github.com/repos/'+repository+'/'+suffix,
                  headers={'Authorization': 'Bearer '+token, 'Accept': 'application/vnd.github+json',
                           'User-Agent': 'pypims-registry-stage-restore'})
    with urlopen(req, timeout=60) as response:
        return json.load(response)


def extract_passes(archive, job, platform, abi, manifest_sha, output):
    members = zip_members(archive)
    receipts = {}
    copied = {}
    for stage, title in STEPS.items():
        matching = [step for step in job['steps'] if step['name'] == title]
        require(len(matching) == 1, 'Missing or duplicate source job step: '+title)
        step = matching[0]
        if step['conclusion'] != 'success':
            continue
        require(step['status'] == 'completed', 'Unfinished source step')
        require(stage != 'sdist' or (platform, abi) == ('linux-x86_64', '3.11'), 'Unexpected sdist target')
        key = stage+'/acceptance.json'
        receipt = json.loads(archive.read(members[key]))
        mode = 'conda' if stage in SOLVES else stage
        require(receipt['passed'] is True and receipt['manifest_sha256'] == manifest_sha
                and (receipt['platform'], receipt['python'], receipt['mode'], receipt['route']) ==
                    (platform, abi, mode, mode), 'Mismatched or failed stage receipt: '+stage)
        if stage in SOLVES:
            expected_component = 'cpu' if stage == 'conda-cpu' else 'both'
            require(receipt['component'] == expected_component
                    and json.loads(archive.read(members[SOLVES[stage]]))['success'] is True,
                    'Missing completed conda transaction: '+stage)
        names = [n for n in members if n.startswith(stage+'/')]
        if stage in SOLVES:
            names.append(SOLVES[stage])
        for name in names:
            body = archive.read(members[name])
            target = output/name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as stream:
                stream.write(body)
            copied[name] = sha(body)
        receipts[stage] = {'source_step_number': step['number'], 'source_step_name': title,
                           'source_receipt_sha256': copied[key]}
    return receipts, copied


def write_cpu_spec(receipt, path):
    """Recreate the exact prior CPU prefix only when a new paired install needs it."""
    urls = []
    for record in receipt['dependency_records']:
        url = record['url']
        require(re.fullmatch(r'https://conda\.anaconda\.org/(?:conda-forge|lujiabo98/label/test)/'
                             r'(?:win-64|linux-64|noarch)/[A-Za-z0-9_.+-]+', url) is not None,
                'Unexpected recorded conda dependency URL')
        md5 = record.get('md5')
        require(isinstance(md5, str) and re.fullmatch('[a-f0-9]{32}', md5), 'Missing recorded conda package MD5')
        urls.append(url+'#'+md5)
    require(urls and len(urls) == len(set(urls)), 'Incomplete or duplicate conda records')
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        stream.write('@EXPLICIT\n'+'\n'.join(urls)+'\n')


def restore(repository, token, run_id, os_name, abi, manifest, output, spec):
    require(re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository), 'Invalid repository')
    require(re.fullmatch(r'[1-9]\d*', run_id), 'Invalid resume_run_id')
    read = lambda path: api(repository, token, path)
    run = read('actions/runs/'+run_id)
    require(run['id'] == int(run_id) and run['repository']['full_name'] == run['head_repository']['full_name'] == repository
            and run['event'] == 'workflow_dispatch' and run['path'] == '.github/workflows/verify-test-registries.yml'
            and run['status'] == 'completed' and run['head_branch'] == 'main'
            and run_id != os.environ.get('GITHUB_RUN_ID'), 'Invalid origin run, workflow, branch or repository')
    accepted_entries(json.loads(manifest.read_bytes()))
    manifest_sha = sha(manifest.read_bytes())
    source_manifest = read('contents/packaging/acceptance.json?ref='+run['head_sha'])
    require(source_manifest['encoding'] == 'base64' and sha(base64.b64decode(source_manifest['content'])) == manifest_sha,
            'Source run manifest differs')
    api_root = 'actions/runs/'+run_id
    artifacts = read(api_root+'/artifacts?per_page=100')
    rows = artifacts['artifacts']
    require(len(rows) == artifacts['total_count'] and rows and all(a['name'] in FULL_NAMES for a in rows),
            'Source must be a full registry workflow with matrix artifact identities')
    artifact_name = 'test-registry-%s-py%s' % (os_name, abi)
    candidates = [a for a in rows if a['name'] == artifact_name and not a['expired']]
    wanted_job = 'install (%s, %s)' % (os_name, abi)
    stages, hashes = {}, {}
    origin = {'repository': repository, 'run_id': int(run_id), 'head_sha': run['head_sha'],
              'manifest_sha256': manifest_sha, 'expected_job': wanted_job}
    if candidates:
        for attempt in range(run['run_attempt'], 0, -1):
            response = read(api_root+'/attempts/%d/jobs?per_page=100' % attempt)
            require(len(response['jobs']) == response['total_count'], 'Incomplete source job inventory')
            matches = [j for j in response['jobs'] if j['name'] == wanted_job]
            require(len(matches) <= 1, 'Ambiguous source matrix job')
            if not matches:
                continue
            job = matches[0]
            require(job['status'] == 'completed' and job['head_sha'] == run['head_sha']
                    and job['run_attempt'] == attempt and job['run_id'] == run['id'], 'Source job identity differs')
            timestamp = lambda text: datetime.fromisoformat(text.replace('Z', '+00:00'))
            options = [a for a in candidates if timestamp(job['started_at']) <= timestamp(a['created_at']) <= timestamp(job['completed_at'])]
            if not options:
                continue
            require(len(options) == 1, 'Ambiguous artifact for source job attempt')
            artifact = options[0]
            require(artifact['workflow_run']['id'] == run['id'] and artifact['workflow_run']['head_sha'] == run['head_sha']
                    and re.fullmatch(r'sha256:[0-9a-f]{64}', artifact['digest']), 'Source artifact provenance differs')
            checksum = artifact['digest'][7:]
            with tempfile.TemporaryDirectory() as tmp:
                package = github_source(dict(kind='actions', artifact_id=artifact['id'], sha256=checksum),
                                        repository, token, Path(tmp))
                require(package.stat().st_size == artifact['size_in_bytes'], 'Source artifact size differs')
                with zipfile.ZipFile(package) as archive:
                    stages, hashes = extract_passes(archive, job, PLATFORMS[os_name], abi, manifest_sha, output)
            origin.update(run_attempt=attempt, job_id=job['id'], artifact_id=artifact['id'],
                          artifact_name=artifact_name, artifact_sha256=checksum)
            break
        else:
            raise ValueError('No source job attempt matches the available matrix artifact')
    if 'conda-cpu' in stages and 'conda-paired' not in stages:
        write_cpu_spec(json.loads((output/'conda-cpu/acceptance.json').read_bytes()), spec)
    origin.update(restored_stages=stages, original_member_sha256=hashes)
    with (output/'restored-stages.json').open('x', encoding='utf-8') as stream:
        json.dump(origin, stream, indent=2)
        stream.write('\n')
    return stages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--os', choices=PLATFORMS, required=True)
    parser.add_argument('--python', choices=('3.10','3.11'), required=True)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cpu-spec', type=Path, required=True)
    args = parser.parse_args()
    stages = restore(os.environ['GITHUB_REPOSITORY'], os.environ['GH_TOKEN'], args.run_id,
                     args.os, args.python, args.manifest, args.output, args.cpu_spec)
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as stream:
        for key in STEPS:
            stream.write(key.replace('-','_')+'='+str(key in stages).lower()+'\n')


if __name__ == '__main__':
    main()
