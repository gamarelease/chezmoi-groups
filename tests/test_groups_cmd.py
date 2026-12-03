"""Tests for the 'chezmoi groups' subcommand and group validation."""

import importlib.machinery
import importlib.util
import sys
from pathlib import Path, PurePath

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / 'chezmoi-groups'
_loader = importlib.machinery.SourceFileLoader('chezmoi_groups_cmd', str(SCRIPT))
_spec = importlib.util.spec_from_loader('chezmoi_groups_cmd', _loader)
cg = importlib.util.module_from_spec(_spec)
_loader.exec_module(cg)

GROUPS_FILE = """\
}} git {{
.config/git/**/*
.local/bin/git-*

}} vim {{
.config/vim/**/*

}} zsh {{
.config/zsh/**/*
"""

TARGETS = [
    '.profile',
    '.config/git/config',
    '.config/vim/vimrc',
    '.config/zsh/dot_zshrc',
    '.local/bin/git-bigfiles',
]

CONFIG = """\
umask = 0o022

[data]
# Groups to install besides the core (see .chezmoigroups in the source dir).
groups = {groups}
"""


@pytest.fixture
def setup(tmp_path, monkeypatch):
    src = tmp_path / 'src'
    src.mkdir()
    (src / '.chezmoigroups').write_text(GROUPS_FILE)
    config = tmp_path / 'chezmoi.toml'

    def run(argv, enabled=('git',), config_text=None):
        config.write_text(config_text if config_text is not None else
                          CONFIG.format(groups=cg.json.dumps(list(enabled))))
        chezmoi = {'sourceDir': str(src), 'configFile': str(config)}
        monkeypatch.setattr(cg, '_get_chezmoi_data',
                            lambda: (chezmoi, list(enabled)))
        files, dirs = set(), set()
        for t in TARGETS:
            p = PurePath(t)
            files.add(p)
            dirs.update(d for d in p.parents if str(d) != '.')
        monkeypatch.setattr(cg, '_get_managed_files',
                            lambda: (files | dirs, dirs))
        monkeypatch.setattr(sys, 'argv', ['chezmoi', 'groups', *argv])
        with pytest.raises(SystemExit) as exc:
            cg.main()
        return exc.value.code

    return run, config


def test_list_enabled(setup, capsys):
    run, _ = setup
    assert run([], enabled=['vim', 'git']) == 0
    assert capsys.readouterr().out.split() == ['vim', 'git']


def test_list_all_marks_enabled(setup, capsys):
    run, _ = setup
    assert run(['-l']) == 0
    assert capsys.readouterr().out.splitlines() == ['* git', '  vim', '  zsh']


def test_files_of_group(setup, capsys):
    run, _ = setup
    assert run(['git']) == 0
    assert capsys.readouterr().out.split() == [
        '.config/git/config', '.local/bin/git-bigfiles']


@pytest.mark.parametrize('argv', [['nope'], ['--enable', 'nope'],
                                  ['--disable', 'nope']])
def test_unknown_group_is_an_error(setup, capsys, argv):
    run, _ = setup
    code = run(argv)
    assert code != 0 and 'no such group' in str(code)


def test_enable(setup, capsys):
    run, config = setup
    assert run(['--enable', 'vim', 'zsh']) == 0
    assert 'groups = ["git", "vim", "zsh"]' in config.read_text()
    assert '# Groups to install' in config.read_text()  # rest untouched
    assert "chezmoi apply" in capsys.readouterr().err


def test_enable_already_enabled_warns(setup, capsys):
    run, config = setup
    before = CONFIG.format(groups='["git"]')
    assert run(['--enable', 'git'], config_text=before) == 0
    assert "already enabled" in capsys.readouterr().err
    assert config.read_text() == before


def test_disable(setup, capsys):
    run, config = setup
    assert run(['--disable', 'git'], enabled=['git', 'vim']) == 0
    assert 'groups = ["vim"]' in config.read_text()
    assert "left in place" in capsys.readouterr().err


def test_disable_already_disabled_warns(setup, capsys):
    run, _ = setup
    assert run(['--disable', 'vim']) == 0
    assert "already disabled" in capsys.readouterr().err


def test_disable_removes_stale_unknown_group(setup, capsys):
    run, config = setup
    assert run(['--disable', 'profile'], enabled=['profile', 'git']) == 0
    assert 'groups = ["git"]' in config.read_text()
    assert "removed unknown group 'profile'" in capsys.readouterr().err


def test_stale_unknown_group_is_reported(setup, capsys):
    run, _ = setup
    assert run([], enabled=['git', 'sh']) == 1
    out, err = capsys.readouterr()
    assert out.split() == ['git']
    assert "unknown group 'sh'" in err


@pytest.mark.parametrize('argv', [['--enable'], ['-l', 'git'],
                                  ['--enable', '--disable', 'git']])
def test_usage_errors(setup, argv):
    run, _ = setup
    assert run(argv) == 2


## Config rewriting ##

@pytest.mark.parametrize('before, after', [
    ('[data]\ngroups = []\n', '[data]\ngroups = ["a", "b"]\n'),
    ('[data]\n  groups=["x"]  # comment\n', '[data]\n  groups=["a", "b"]  # comment\n'),
    ('umask = 0o022\n\n[data]\nfoo = 1\n', 'umask = 0o022\n\n[data]\ngroups = ["a", "b"]\nfoo = 1\n'),
    ('umask = 0o022', 'umask = 0o022\n\n[data]\ngroups = ["a", "b"]\n'),
])
def test_write_config_groups(tmp_path, before, after):
    f = tmp_path / 'chezmoi.toml'
    f.write_text(before)
    cg._write_config_groups(str(f), ['a', 'b'])
    assert f.read_text() == after


def test_write_config_groups_rejects_multiline_array(tmp_path):
    f = tmp_path / 'chezmoi.toml'
    f.write_text('[data]\ngroups = [\n  "a",\n]\n')
    with pytest.raises(cg.GroupsError, match='single-line array'):
        cg._write_config_groups(str(f), ['b'])


def test_write_config_groups_rejects_non_toml(tmp_path):
    with pytest.raises(cg.GroupsError, match='only TOML'):
        cg._write_config_groups(str(tmp_path / 'chezmoi.yaml'), ['a'])


## Validation on regular commands ##

def test_update_chezmoiignore_rejects_unknown_group(tmp_path, monkeypatch):
    (tmp_path / '.chezmoigroups').write_text(GROUPS_FILE)
    monkeypatch.setattr(cg, '_get_chezmoi_data',
                        lambda: ({'sourceDir': str(tmp_path)}, ['git', 'gti']))
    with pytest.raises(cg.GroupsError, match='unknown group.*gti'):
        cg.update_chezmoiignore()
