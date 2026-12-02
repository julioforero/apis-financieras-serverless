"""Regresiones del preflight con gcloud falso: nunca acceden a GCP."""
import os
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.fixture
def sandbox(tmp_path):
    scripts = tmp_path / 'scripts'
    scripts.mkdir()
    for name in ('env.sh', 'deploy.sh'):
        shutil.copy(Path('scripts') / name, scripts / name)
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    fake = bin_dir / 'gcloud'
    fake.write_text('''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
if 'list' in args:
    if os.environ.get('FAKE_MODE') == 'denied':
        print('PERMISSION_DENIED', file=sys.stderr)
        sys.exit(1)
    if os.environ.get('FAKE_MODE') == 'collision' and 'run' in args:
        print(json.dumps([{'metadata': {'name': 'academico-api'}}]))
    else:
        print('[]')
elif 'describe' in args:
    print('12345')
else:
    print('FAKE_STOP_BEFORE_MUTATION', file=sys.stderr)
    sys.exit(1)
''')
    fake.chmod(0o755)
    env = os.environ | {'PATH': str(bin_dir) + ':' + os.environ['PATH'],
                        'PROJECT_ID': 'transglobal-gcp-pr', 'REGION': 'us-central1'}
    return tmp_path, env


def run(root, env):
    return subprocess.run(['bash', str(root / 'scripts/deploy.sh')], env=env,
                          capture_output=True, text=True, timeout=20)


@pytest.mark.parametrize('mode', ['denied', 'collision'])
def test_preflight_error_does_not_create_manifest(sandbox, mode):
    root, env = sandbox
    result = run(root, env | {'FAKE_MODE': mode})
    assert result.returncode != 0
    assert not (root / '.state/manifest').exists()
    assert not (root / '.state/created').exists()


def test_old_empty_manifest_does_not_block_next_attempt(sandbox):
    root, env = sandbox
    state = root / '.state'
    state.mkdir()
    (state / 'manifest').write_text('transglobal-gcp-pr\nus-central1\n')
    (state / 'created').write_text('')
    result = run(root, env)
    assert 'FAKE_STOP_BEFORE_MUTATION' in result.stderr
    assert (state / 'manifest.previous').exists()
    assert (state / 'created').read_text() == ''


def test_recorded_resources_are_never_overwritten(sandbox):
    root, env = sandbox
    state = root / '.state'
    state.mkdir()
    (state / 'created').write_text('sa:api\n')
    result = run(root, env)
    assert result.returncode != 0
    assert 'recursos registrados' in result.stderr
    assert (state / 'created').read_text() == 'sa:api\n'
