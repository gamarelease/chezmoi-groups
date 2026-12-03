"""Integration test against the real chezmoi binary.

Skipped when neither `chezmoi-bin` nor `chezmoi` is on PATH. Builds a
throwaway source state, lets chezmoi-groups write .chezmoiignore.groups,
then asks chezmoi itself which files it would manage.
"""

import importlib.machinery
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / 'chezmoi-groups'
_loader = importlib.machinery.SourceFileLoader('chezmoi_groups_it', str(SCRIPT))
_spec = importlib.util.spec_from_loader('chezmoi_groups_it', _loader)
cg = importlib.util.module_from_spec(_spec)
_loader.exec_module(cg)

BIN = shutil.which('chezmoi-bin') or shutil.which('chezmoi')
pytestmark = pytest.mark.skipif(BIN is None, reason='chezmoi binary not found')

# The wrapper itself may be installed as `chezmoi`; make sure we call the
# real binary (a Go executable, not a Python script).
if BIN and Path(BIN).read_bytes()[:2] == b'#!':
    BIN = shutil.which('chezmoi-bin')
    if BIN is None:
        pytestmark = pytest.mark.skip(reason='only the wrapper is on PATH')

SOURCE_FILES = {
    'dot_profile': '',
    'dot_bashrc': '',
    'dot_config/git/config': '',
    'dot_config/sh/rc': '',
    'dot_config/sh/alias/git.sh': '',
    'dot_config/vim/vimrc': '',
    'dot_config/vim/after/ftplugin/c.vim': '',
    'dot_config/vim/run_once_after_install-plugins.sh': '#!/bin/sh\n',
    'dot_local/bin/executable_git-bigfiles': '',
    'dot_local/lib/utils.sh': '',
}

GROUPS_FILE = """\
}} profile {{
.profile

}} bash {{
.bashrc

}} git {{
.config/git/**/*
.config/sh/alias/git.sh
.local/bin/git-*

}} sh {{
.config/sh/rc

}} vim {{
.config/vim/**/*
"""

IGNORE_FILE = """\
{{ if (joinPath .chezmoi.sourceDir ".chezmoiignore.groups" | glob | and (not (env "CHEZMOIG_DISABLE"))) }}
    {{- include ".chezmoiignore.groups" }}
{{ end }}
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    src, dest, cfg = tmp_path / 'src', tmp_path / 'home', tmp_path / 'chezmoi.json'
    dest.mkdir()
    for name, content in SOURCE_FILES.items():
        p = src / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    (src / '.chezmoigroups').write_text(GROUPS_FILE)
    (src / '.chezmoiignore').write_text(IGNORE_FILE)

    base = ['--source', str(src), '--destination', str(dest), '--config', str(cfg)]

    def set_groups(groups):
        cfg.write_text(json.dumps({'data': {'groups': list(groups)}}))

    def chezmoi(args, disable_chezmoig=False):
        env = None
        if disable_chezmoig:
            import os
            env = dict(os.environ, CHEZMOIG_DISABLE='true')
        out = subprocess.run([BIN, *base, *args.split(' ')], env=env,
                             check=True, capture_output=True, text=True).stdout
        return out.rstrip('\n')

    monkeypatch.setattr(cg, '_chezmoi_command', chezmoi)
    return set_groups, chezmoi


def managed(chezmoi):
    out = chezmoi('managed --path-style relative --include files,scripts')
    return set(out.splitlines()) if out else set()


@pytest.mark.parametrize('groups, expected', [
    (['profile'], {'.profile', '.local/lib/utils.sh'}),
    (['profile', 'git'], {
        '.profile', '.local/lib/utils.sh', '.config/git/config',
        '.config/sh/alias/git.sh', '.local/bin/git-bigfiles',
    }),
    (['vim'], {
        '.local/lib/utils.sh', '.config/vim/vimrc',
        '.config/vim/after/ftplugin/c.vim', '.config/vim/install-plugins.sh',
    }),
])
def test_groups_against_real_chezmoi(env, groups, expected):
    set_groups, chezmoi = env
    set_groups(groups)
    cg.update_chezmoiignore()
    assert managed(chezmoi) == expected


def test_data_exposes_config_file(env):
    # chezmoi-groups writes the groups to this file ('chezmoi groups --enable').
    set_groups, chezmoi = env
    set_groups([])
    data = json.loads(chezmoi('data --format json'))
    assert data['chezmoi'].get('configFile', '').endswith('chezmoi.json')
