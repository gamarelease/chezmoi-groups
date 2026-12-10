"""Tests for command dispatch: what passes through, what gets the groups."""

import importlib.machinery
import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / 'chezmoi-groups'
_loader = importlib.machinery.SourceFileLoader('chezmoi_groups_dispatch', str(SCRIPT))
_spec = importlib.util.spec_from_loader('chezmoi_groups_dispatch', _loader)
cg = importlib.util.module_from_spec(_spec)
_loader.exec_module(cg)


def d(cmdline):
    return cg.dispatch(['chezmoi', *cmdline.split()])


@pytest.mark.parametrize('cmdline', [
    'apply', 'diff', 'status', 'add .bashrc', 'managed', 'ignored',
    'destroy foo', 'unmanaged', 'update',
    '-v apply', '-n -v apply', '--force apply',   # boolean global flags
    'manage .bashrc',                             # chezmoi's own alias
    'some-future-command',
])
def test_wrapped(cmdline):
    assert d(cmdline) == 'wrap'


@pytest.mark.parametrize('cmdline', [
    '', '-v', '--version', '--help', '-h',
    'init', 'init leogama', 'cd', 'git -- log', 'edit-config', 'help apply',
    'doctor', 'completion zsh', '__complete apply ""',
    'apply --help', 'diff -h',
    'git -- -c foo',        # not a location option: belongs to git
])
def test_passthrough(cmdline):
    assert d(cmdline) == 'passthrough'


@pytest.mark.parametrize('cmdline', [
    '--source /tmp/x apply', '-S /tmp/x apply', '-S/tmp/x apply',
    '--source=/tmp/x apply', '-c other.toml diff', '--config=x.toml status',
    '-D /tmp/home apply', 'apply --destination /tmp/home',
    '-w /tmp/tree apply', '--working-tree=/tmp/tree status',
])
def test_unsupported_location_options(cmdline):
    assert d(cmdline) == 'unsupported'


@pytest.mark.parametrize('cmdline', ['--source /tmp/x cd', '--color off cd',
                                     '-o out.txt --mode file edit-config'])
def test_option_values_are_not_taken_for_the_subcommand(cmdline):
    assert d(cmdline) == 'passthrough'


@pytest.mark.parametrize('cmdline', ['groups', 'groups -l', '-v groups --enable git',
                                     'groups -h'])
def test_groups(cmdline):
    assert d(cmdline) == 'groups'


def test_find_subcommand():
    assert cg.find_subcommand(['chezmoi', '-v', '-n', 'apply', 'x']) == (3, 'apply')
    assert cg.find_subcommand(['chezmoi', '-v']) == (None, None)
    assert cg.find_subcommand(['chezmoi', '-S', '/x', 'cd']) == (3, 'cd')
    assert cg.find_subcommand(['chezmoi', '--source=/x', 'cd']) == (2, 'cd')


## Target path expansion ##

@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(cg.Path, 'home', staticmethod(lambda: tmp_path))
    (tmp_path / '.bashrc').write_text('')
    return tmp_path


def test_path_expanded_for_path_subcommands(home):
    assert cg._expand_target_path(['add', '.bashrc'], 'add') == [
        'add', str(home / '.bashrc')]


@pytest.mark.parametrize('args, subcmd', [
    (['git', '--', 'log', '.bashrc'], 'git'),     # not a path subcommand
    (['add', '.zshrc'], 'add'),                   # doesn't exist in $HOME
    (['apply', '--verbose'], 'apply'),            # last arg is an option
])
def test_path_not_expanded(home, args, subcmd):
    assert cg._expand_target_path(args, subcmd) == args


## main() ##

def test_main_regenerates_then_execs(monkeypatch, home):
    calls = []
    monkeypatch.setattr(cg, 'update_chezmoiignore', lambda: calls.append('update'))
    monkeypatch.setattr(cg.os, 'execvp',
                        lambda cmd, argv: calls.append(('exec', cmd, argv)))
    monkeypatch.setattr(sys, 'argv', ['chezmoi', '-v', 'add', '.bashrc'])
    cg.main()
    assert calls == ['update',
                     ('exec', cg.CMD, ['chezmoi', '-v', 'add', str(home / '.bashrc')])]


def test_main_stops_on_groups_error(monkeypatch):
    def fail():
        raise cg.GroupsError("unknown group(s) enabled in the config: gti")
    monkeypatch.setattr(cg, 'update_chezmoiignore', fail)
    monkeypatch.setattr(cg.os, 'execvp', lambda *a: pytest.fail("must not exec"))
    monkeypatch.setattr(sys, 'argv', ['chezmoi', 'apply'])
    with pytest.raises(SystemExit, match='gti'):
        cg.main()
