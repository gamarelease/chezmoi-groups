"""Unit tests for the pure (chezmoi-independent) parts of chezmoi-groups.

Known bugs are marked xfail(strict=True), so fixing one makes its test
fail loudly until the marker is removed.
"""

import importlib.machinery
import importlib.util
from pathlib import Path, PurePath

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / 'chezmoi-groups'
_loader = importlib.machinery.SourceFileLoader('chezmoi_groups', str(SCRIPT))
_spec = importlib.util.spec_from_loader('chezmoi_groups', _loader)
cg = importlib.util.module_from_spec(_spec)
_loader.exec_module(cg)


## Helpers ##

def make_tree(*paths):
    """Return (files, dirs) as chezmoi would list them: every target plus
    every parent directory, all relative to $HOME."""
    files, dirs = set(), set()
    for p in paths:
        p = PurePath(p)
        files.add(p)
        for parent in p.parents:
            if str(parent) != '.':
                dirs.add(parent)
    return files | dirs, dirs


def selected(groups, all_files, dirs):
    """Files (not dirs) that end up installed for the given groups."""
    ignored = cg._inverse_match(groups, all_files, dirs)
    return {str(f) for f in all_files - ignored if f not in dirs}


TREE = make_tree(
    '.profile',
    '.bashrc',
    '.config/git/config',
    '.config/git/ignore',
    '.config/sh/rc',
    '.config/sh/alias/git.sh',
    '.config/sh/alias/posix.sh',
    '.config/vim/vimrc',
    '.config/vim/after/ftplugin/c.vim',
    '.local/bin/git-bigfiles',
    '.local/bin/pandoc-pdf',
    '.local/lib/utils.sh',
)


## Groups file parsing ##

def test_read_groups_file(tmp_path):
    f = tmp_path / '.chezmoigroups'
    f.write_text(
        '# comment\n'
        '}} git {{\n'
        '.config/git/**/*\n'
        '\n'
        '}}profile{{\n'
        '.profile'  # no trailing newline
    )
    assert cg._read_groups_file(f) == {
        'git': ['.config/git/**/*'],
        'profile': ['.profile'],
    }


def test_entry_before_first_header_is_an_error(tmp_path):
    f = tmp_path / '.chezmoigroups'
    f.write_text('.profile\n}} profile {{\n')
    with pytest.raises(Exception, match='before first header'):
        cg._read_groups_file(f)


def test_whitespace_only_line_has_no_effect(tmp_path):
    # Parsed as a pattern, but it matches nothing, so it is harmless.
    f = tmp_path / '.chezmoigroups'
    f.write_text('}} sh {{\n.config/sh/rc\n   \n')
    groups = cg._read_groups_file(f)
    all_files, dirs = make_tree('.config/sh/rc', '.profile')
    assert selected(groups, all_files, dirs) == {'.config/sh/rc'}


@pytest.mark.xfail(strict=True, reason="a repeated header silently discards earlier entries")
def test_repeated_header_extends_group(tmp_path):
    f = tmp_path / '.chezmoigroups'
    f.write_text('}} sh {{\na\n}} sh {{\nb\n')
    assert cg._read_groups_file(f) == {'sh': ['a', 'b']}


## Pattern translation and brace expansion ##

@pytest.mark.parametrize('pat, expected', [
    ('.profile', '.profile'),
    ('a\\*b', 'a[*]b'),
    ('a\\xb', 'axb'),
    ('[^ab]', '[!ab]'),
])
def test_translate_from_doublestar(pat, expected):
    assert cg._translate_from_doublestar(pat) == expected


@pytest.mark.parametrize('pat', ['', 'a{b', 'a}b', 'a\\', '[]'])
def test_bad_patterns(pat):
    with pytest.raises(cg.BadPatternError):
        cg._translate_from_doublestar(pat)


@pytest.mark.xfail(strict=True, raises=IndexError,
                   reason="operator precedence bug in _traverse_character_range")
def test_unterminated_bracket_at_end():
    with pytest.raises(cg.BadPatternError):
        cg._translate_from_doublestar('foo[')


@pytest.mark.parametrize('pat, expected', [
    ('abc', {'abc'}),
    ('{a,b}', {'a', 'b'}),
    ('x/{a,b}/{c,d}', {'x/a/c', 'x/a/d', 'x/b/c', 'x/b/d'}),
    ('{a,{b,c}}', {'a', 'b', 'c'}),
    ('[{]', {'[{]'}),
])
def test_expand_braces(pat, expected):
    assert cg.expand_braces(pat) == expected


## Group selection ##

GROUPS = {
    'profile': ['.profile'],
    'git': ['.config/git/**/*', '.config/sh/alias/git.sh', '.local/bin/git-*'],
    'sh': ['.config/sh/rc', '.config/sh/alias/posix.sh'],
    'vim': ['.config/vim/**/*'],
    'bash': ['.bashrc'],
}


def with_nogroup(sel):
    all_files, dirs = TREE
    nogroup = cg._inverse_match(GROUPS, all_files, dirs)
    groups = {k: v for k, v in GROUPS.items() if k in sel}
    groups[cg.NOGROUP] = nogroup
    return groups


def test_nogroup_files():
    all_files, dirs = TREE
    nogroup = cg._inverse_match(GROUPS, all_files, dirs)
    assert {str(f) for f in nogroup if f not in dirs} == {
        '.local/bin/pandoc-pdf', '.local/lib/utils.sh',
    }


def test_profile_only():
    assert selected(with_nogroup(['profile']), *TREE) == {
        '.profile', '.local/bin/pandoc-pdf', '.local/lib/utils.sh',
    }


def test_git_group_selects_whole_tree_and_globs():
    got = selected(with_nogroup(['git']), *TREE)
    assert {'.config/git/config', '.config/git/ignore',
            '.config/sh/alias/git.sh', '.local/bin/git-bigfiles'} <= got
    assert '.config/sh/rc' not in got


def test_doublestar_matches_nested_files():
    got = selected(with_nogroup(['vim']), *TREE)
    assert {'.config/vim/vimrc', '.config/vim/after/ftplugin/c.vim'} <= got


def test_parent_dirs_of_selected_files_are_not_ignored():
    all_files, dirs = TREE
    ignored = cg._inverse_match(with_nogroup(['git']), all_files, dirs)
    for d in ('.config', '.config/git', '.config/sh', '.config/sh/alias'):
        assert PurePath(d) not in ignored


def test_dirs_without_selected_files_are_ignored():
    all_files, dirs = TREE
    ignored = cg._inverse_match(with_nogroup(['profile']), all_files, dirs)
    assert PurePath('.config/vim') in ignored


def test_sibling_dir_with_common_prefix_is_not_confused():
    all_files, dirs = make_tree('a/x', 'a-b/y')
    ignored = cg._inverse_match({'g': ['a-b/y']}, all_files, dirs)
    assert PurePath('a') in ignored
    assert PurePath('a-b') not in ignored


def test_doublestar_zero_dirs():
    all_files, dirs = make_tree('a/b/c', 'a/x/b/c')
    got = selected({'g': ['a/**/b/*']}, all_files, dirs)
    assert got == {'a/b/c', 'a/x/b/c'}


def test_glob_patterns_match_from_the_right():
    # Like .gitignore: a pattern with a wildcard is not anchored at $HOME.
    all_files, dirs = make_tree('alias/x.sh', '.config/sh/alias/y.sh')
    assert selected({'g': ['alias/*.sh']}, all_files, dirs) == {
        'alias/x.sh', '.config/sh/alias/y.sh',
    }


def test_literal_dir_pattern_selects_only_the_dir():
    # chezmoi treats directories as entries of their own (with attributes),
    # so a literal directory pattern selects the directory, not its contents.
    all_files, dirs = make_tree('.config/R/profile')
    ignored = cg._inverse_match({'R': ['.config/R']}, all_files, dirs)
    assert PurePath('.config/R') not in ignored
    assert PurePath('.config/R/profile') in ignored


def test_trailing_doublestar_matches_everything_below():
    # Same semantics as doublestar (used by chezmoi) and Bash's globstar.
    all_files, dirs = make_tree('.config/R/profile', '.config/R/sub/x', '.config/Rx')
    assert selected({'R': ['.config/R/**']}, all_files, dirs) == {
        '.config/R/profile', '.config/R/sub/x',
    }


def test_lone_doublestar_matches_everything():
    all_files, dirs = make_tree('a', 'b/c', 'd/e/f')
    assert selected({'all': ['**']}, all_files, dirs) == {'a', 'b/c', 'd/e/f'}
