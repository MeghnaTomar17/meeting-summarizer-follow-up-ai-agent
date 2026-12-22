"""Verify the two-file analytics overlay, exact unchanged images, and release evidence."""
from __future__ import annotations
import csv
import hashlib
import importlib.util
import json
import subprocess
import sys
import tarfile
from pathlib import Path

spec = importlib.util.spec_from_file_location('policy', Path(__file__).with_name('evaluate-security-policy.py'))
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)
AFFECTED = {'converra-meeting:local', 'converra-worker:local'}
FILES = ['backend/meeting-service/app/repositories/analytics_repository.py',
         'backend/meeting-service/app/services/analytics_service.py']
ORIGINAL = '50812ddb287497088eff75e0e29b60c37dc21497'
PARENT = {'converra-meeting:local': 'sha256:c5d63b8d5bd33d6e2780ffbe5d1dd5a22f2c6611c989f642a33ed3d60850d063',
          'converra-worker:local': 'sha256:2fe95dd841a2c863be0b7de9c8645670aaae446f6e1118e524a7cc5cce33154c'}


def run(*args):
    return subprocess.check_output(args).decode().strip()


def inspect(image):
    return json.loads(run('docker', 'image', 'inspect', image))[0]


def ids(path):
    with path.open(newline='') as f:
        rows = list(csv.DictReader(f, delimiter='\t'))
    policy.require(len(rows) == 10 and {r['image'] for r in rows} == policy.IMAGES, 'incomplete image set')
    return {r['image']: r['image_id'] for r in rows}


def runtime(image, *cmd):
    return run('docker', 'run', '--rm', '--network', 'none', '--security-opt', 'no-new-privileges',
               '--entrypoint', cmd[0], image, *cmd[1:])


def verify_loaded(root, revision, create=False):
    old = ids(root/'original/scans/counts.tsv')
    policy.require(all(old[k] == v for k, v in PARENT.items()), 'unexpected approved parents')
    changed = set(run('git', 'diff', '--name-only', ORIGINAL, revision).splitlines())
    policy.require({p for p in changed if not p.startswith(('.github/', 'scripts/','backend/tests/'))} == set(FILES), 'unexpected deployment source changes')
    result = {'revision': revision, 'original_revision': ORIGINAL, 'images': {}, 'source_sha256': {p: policy.sha(Path(p)) for p in FILES}}
    for image, before in sorted(old.items()):
        new = inspect(image)
        after = new['Id']
        if image not in AFFECTED:
            policy.require(after == before, f'unaffected image changed: {image}')
        else:
            parent = inspect(before)
            base_layers = parent['RootFS']['Layers']
            policy.require(after != before and new['RootFS']['Layers'][:-1] == base_layers, 'not a one-layer overlay')
            for field in ('Config', 'Architecture', 'Os', 'Variant'):
                policy.require(new.get(field) == parent.get(field), f'{image} configuration changed: {field}')
            for p in FILES:
                target = '/app/' + p
                policy.require(runtime(before, 'stat', '-c', '%u:%g:%a', target) == runtime(after, 'stat', '-c', '%u:%g:%a', target) == '0:0:644', 'file permissions changed')
                actual = runtime(after, 'sha256sum', target).split()[0]
                policy.require(actual == result['source_sha256'][p], f'{image} wrong file {p}')
            for label, cmd in [('os-packages', ('dpkg-query', '-W')), ('python-packages', ('python', '-m', 'pip', 'freeze', '--all'))]:
                first = runtime(before, *cmd)
                second = runtime(after, *cmd)
                policy.require(first == second, f'{image} {label} changed')
                if create:
                    (root/f'{image.split(":")[0]}.{label}.txt').write_text(second+'\n')
        result['images'][image] = {'before': before, 'after': after}
    path = root/'image-comparison.json'
    if create:
        path.write_text(json.dumps(result, indent=2)+'\n')
    else:
        policy.require(policy.read_json(path) == result, 'loaded image comparison changed')
    return result


def compare(root, scans):
    # Use full raw reports (including lower severities), preserving all original data.
    def findings(directory):
        policy.scan_rows(directory)
        out = {}
        for image, ident in ids(directory/'counts.tsv').items():
            for r in policy.read_json(directory/(ident[7:]+'.json'))['Results']:
                for v in r.get('Vulnerabilities') or []:
                    k = (image, r['Target'], r['Type'], v['VulnerabilityID'], v['PkgName'], v['InstalledVersion'], v['Severity'])
                    out.setdefault(k, set()).add(v.get('FixedVersion',''))
        return out
    old, new = findings(root/'original/scans'), findings(scans)
    def rows(keys, before, after):
        return [dict(zip(('image','target','type','cve','package','installed','severity'), k), before=sorted(before.get(k, [])), after=sorted(after.get(k, []))) for k in sorted(keys)]
    shared = old.keys() & new.keys()
    result = {'unchanged': rows({k for k in shared if old[k]==new[k]},old,new),
              'new': rows(new.keys()-old.keys(),old,new), 'absent': rows(old.keys()-new.keys(),old,new),
              'changed_patch_availability': rows({k for k in shared if old[k]!=new[k]},old,new)}
    (root/'finding-comparison.json').write_text(json.dumps(result, indent=2)+'\n')
    print({k:len(v) for k,v in result.items()})
    policy.require(not any(r['severity'] in policy.THRESHOLD for k in ('new','absent','changed_patch_availability') for r in result[k]), 'HIGH/CRITICAL findings changed; individual review required')


def verify_delta(root, archive):
    expected = {image: info['after'][7:] for image, info in policy.read_json(root/'image-comparison.json')['images'].items() if image in AFFECTED}
    manifest, configs = None, set()
    with tarfile.open(archive, 'r|gz') as tar:
        for member in tar:
            name = member.name.removeprefix('./')
            candidate = Path(name).name.removesuffix('.json')
            if name == 'manifest.json' or candidate in expected.values():
                policy.require(member.isfile() and member.size < 16*1024*1024, 'invalid archive metadata')
                data = tar.extractfile(member).read()
                if name == 'manifest.json':
                    policy.require(manifest is None, 'duplicate manifest')
                    manifest = json.loads(data)
                else:
                    policy.require(hashlib.sha256(data).hexdigest() == candidate, 'bad configuration digest')
                    configs.add(candidate)
    tags = [(tag, Path(row['Config']).name.removesuffix('.json')) for row in manifest for tag in row.get('RepoTags', [])]
    policy.require(len(tags)==2 and dict(tags)==expected and configs==set(expected.values()), 'delta must contain exactly two approved candidate identities')


if __name__ == '__main__':
    action, root, arg = sys.argv[1:]
    root = Path(root)
    if action in {'record-loaded', 'check-loaded'}:
        verify_loaded(root, arg, create=action == 'record-loaded')
    elif action == 'compare':
        compare(root, Path(arg))
    elif action == 'verify-delta':
        verify_delta(root, Path(arg))
    else:
        raise SystemExit('unsupported action')
