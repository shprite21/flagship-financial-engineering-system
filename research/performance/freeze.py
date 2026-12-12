"""Preserve source/configuration/result bytes before performance research edits.

The private content-addressed archive excludes datasets and credentials. The public
manifest contains hashes only; repeated invocation never replaces an existing freeze.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[2]


def main():
    destination = ROOT / '.data' / 'performance-baseline-v1'
    destination.mkdir(parents=True, exist_ok=True)
    manifest_path = Path(__file__).with_name('baseline-manifest.json')
    if manifest_path.exists():
        raise SystemExit('Baseline already frozen; refusing overwrite')
    roots = ['apps/engine/qresearch', 'apps/engine/evidence', 'apps/engine/paper',
             'research/validation', 'research/execution', 'research/allocation', 'docs/modules']
    paths = []
    for root in roots:
        paths.extend(p for p in (ROOT / root).rglob('*') if p.is_file()
                     and p.suffix in {'.py', '.json', '.csv', '.md', '.cpp', '.hpp'}
                     and '__pycache__' not in p.parts)
    paths.extend(ROOT / p for p in ['apps/engine/requirements.lock.txt', 'apps/engine/pyproject.toml'])
    hashes = {}
    with zipfile.ZipFile(destination / 'source-and-results.zip', 'x', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(set(paths)):
            name = path.relative_to(ROOT).as_posix()
            content = path.read_bytes()
            hashes[name] = hashlib.sha256(content).hexdigest()
            archive.writestr(name, content)
    git = lambda *args: subprocess.check_output(['git', *args], cwd=ROOT).decode().strip()
    manifest = dict(schema=1, baseline='pre-performance-upgrade-working-tree',
                    commit=git('rev-parse', 'HEAD'), branch=git('branch', '--show-current'),
                    dirty=True, files=hashes,
                    archive_sha256=hashlib.sha256((destination / 'source-and-results.zip').read_bytes()).hexdigest(),
                    historical_evidence_status='previously inspected; development evidence only')
    manifest_path.write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    print(f'Frozen {len(hashes)} files; private archive: {destination}')


if __name__ == '__main__':
    main()
