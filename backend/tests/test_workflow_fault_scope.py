"""The fault scenarios run on a push of dev only when a path they test changed (impact.sh against the
commit before the push), and always elsewhere: fault-scenario-paths.txt must name everything they and
the conftest import and every repository file their harness reads."""
import ast
import os
import pathlib
import shutil
import subprocess
import sys

import pytest

from tests.path_lists import closure, conftest_imports, covered, globs, module_file, rules
from tests.workflow_support import evaluate, github_context, load, render

ROOT = pathlib.Path(__file__).resolve().parents[2]
BACKEND = ROOT / 'backend'
CI = ROOT / 'scripts' / 'ci'
PATHS = CI / 'fault-scenario-paths.txt'
IMPACT = CI / 'impact.sh'
HARNESS = 'tests.test_package_leftover_archive'
FAULTS = 'test-backend-faults'


def _patterns(path=PATHS):
    return [l.strip() for l in path.read_text().splitlines() if l.strip() and not l.lstrip().startswith('#')]


def _covered(relative):
    return covered(relative, rules(PATHS))


def _fault_files():
    globs = _patterns(CI / 'fault-scenario-tests.txt')
    return sorted({f for g in globs for f in BACKEND.glob(g)})


def _root_path(node):
    """'a/b' for ROOT / 'a' / 'b'; None for another expression; '?' when a part is not a literal."""
    parts = []
    while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        parts.append(node.right)
        node = node.left
    if not (isinstance(node, ast.Name) and node.id == 'ROOT') or not parts:
        return None
    if not all(isinstance(p, ast.Constant) and isinstance(p.value, str) for p in parts):
        return '?'
    return '/'.join(p.value for p in reversed(parts))


def _harness_reads():
    """The ROOT paths of the harness definitions the scenarios reach, from what they import of it."""
    harness = module_file(HARNESS)
    tree = ast.parse(harness.read_text())
    defs = {}
    for node in tree.body:
        targets = [node.name] if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else \
            [t.id for t in getattr(node, 'targets', []) if isinstance(t, ast.Name)]
        for name in targets:
            defs[name] = node
    wanted = set()
    for f in closure(_fault_files()) - {harness}:
        for node in ast.walk(ast.parse(f.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module == HARNESS:
                wanted |= {a.name for a in node.names}
    reached, todo = set(), sorted(wanted)
    while todo:
        name = todo.pop()
        if name in reached or name not in defs:
            continue
        reached.add(name)
        todo += [n.id for n in ast.walk(defs[name]) if isinstance(n, ast.Name)]
    out = set()
    for name in reached:
        nodes = list(ast.walk(defs[name]))
        # Only whole paths: ROOT / 'a' is the left side of ROOT / 'a' / 'b'
        inner = {id(n.left) for n in nodes if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)}
        out |= {p for n in nodes if id(n) not in inner and (p := _root_path(n))}
    return out


def test_the_list_names_every_module_the_scenarios_import():
    # What the conftest imports at its module level and in its autouse fixtures runs for every scenario
    files = closure(set(_fault_files()) | conftest_imports())
    assert len(files) > len(_fault_files())
    assert {BACKEND / 'tests' / 'pg_app_harness.py', BACKEND / 'security' / 'encryption.py',
            BACKEND / 'websocket' / 'events.py', BACKEND / 'services' / 'scep' / 'intune_client.py'} <= files
    missing = [str(f.relative_to(ROOT)) for f in sorted(files) if not _covered(str(f.relative_to(ROOT)))]
    assert missing == []


def test_the_list_names_every_file_the_harness_reads_for_them():
    reads = _harness_reads()
    assert 'packaging/scripts/archive-leftovers.sh' in reads
    assert '?' not in reads, 'a harness path the scenarios reach is not a literal: name it in the list'
    # The backend is linked into each box's home; the scenarios' boxes never run it (next test)
    assert [p for p in sorted(reads - {'backend'}) if not _covered(p)] == []


def test_a_scenario_box_runs_a_stub_never_the_backend(tmp_path):
    from tests.package_leftover_chaos import LAYOUTS, _chaos_box
    box, _data, _config = _chaos_box(tmp_path, next(iter(LAYOUTS)))
    interpreter = (box.home / 'venv' / 'bin' / 'python').read_text()
    assert sys.executable not in interpreter and 'exit 4' in interpreter, interpreter


def test_every_pattern_matches_a_file():
    tracked = []
    for top, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in ('.git', 'node_modules', '__pycache__')]
        tracked += [os.path.relpath(os.path.join(top, f), ROOT) for f in files]
    assert [p for p in globs(PATHS) if not any(pathlib.PurePosixPath(t).full_match(p) for t in tracked)] == []


# --- impact.sh, in a repository of its own

def _git_env():
    # Under a git hook GIT_DIR and friends point at the real repository: never inherit them
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.invalid', GIT_COMMITTER_NAME='t',
               GIT_COMMITTER_EMAIL='t@example.invalid', GIT_CONFIG_NOSYSTEM='1', HOME=os.environ.get('HOME', '/tmp'))
    return env


def _git(repo, *args):
    return subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *args],
                          cwd=repo, env=_git_env(), capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / 'repo'
    (r / 'scripts' / 'ci').mkdir(parents=True)
    (r / 'watched').mkdir()
    shutil.copy(IMPACT, r / 'scripts' / 'ci' / 'impact.sh')
    (r / 'list.txt').write_text('# watched\nwatched/**/*.sh\nother.txt\n')
    (r / 'watched' / 'a.sh').write_text('a\n')
    (r / 'other.txt').write_text('o\n')
    (r / 'unrelated.txt').write_text('u\n')
    _git(r, 'init', '-q', '-b', 'main')
    _git(r, 'add', '-A')
    _git(r, 'commit', '-q', '-m', 'base')
    return r


def _impact(repo, *args, list_='list.txt'):
    return subprocess.run(['sh', 'scripts/ci/impact.sh', list_, *args], cwd=repo, env=_git_env(),
                          capture_output=True, text=True)


def _commit(repo, path, text):
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', path)
    return _git(repo, 'rev-parse', 'HEAD')


def test_impact_is_none_when_only_other_paths_changed(repo):
    base = _git(repo, 'rev-parse', 'HEAD')
    head = _commit(repo, 'unrelated.txt', 'v\n')
    out = _impact(repo, base, head)
    assert out.returncode == 1, out.stdout + out.stderr


@pytest.mark.parametrize('path', ['watched/a.sh', 'watched/deep/er/b.sh', 'other.txt'])
def test_impact_names_a_watched_path_changed_between_two_commits(repo, path):
    base = _git(repo, 'rev-parse', 'HEAD')
    head = _commit(repo, path, 'changed\n')
    out = _impact(repo, base, head)
    assert out.returncode == 0 and path in out.stdout, out.stdout + out.stderr


def test_impact_sees_the_working_tree_and_untracked_files(repo):
    base = _git(repo, 'rev-parse', 'HEAD')
    assert _impact(repo, base).returncode == 1
    (repo / 'watched' / 'new.sh').write_text('n\n')
    out = _impact(repo, base)
    assert out.returncode == 0 and 'watched/new.sh' in out.stdout, out.stdout
    (repo / 'watched' / 'new.sh').unlink()
    (repo / 'other.txt').write_text('edited\n')
    assert _impact(repo, base).returncode == 0


def test_an_unknown_base_runs_everything(repo):
    out = _impact(repo, '0' * 40, 'HEAD')
    assert out.returncode == 0 and 'everything runs' in out.stdout, out.stdout


@pytest.mark.parametrize('content', ['# nothing\n', 'watched/a.sh\ngone/*.py\n'])
def test_an_empty_list_or_a_pattern_without_a_file_is_refused(repo, content):
    (repo / 'bad.txt').write_text(content)
    assert _impact(repo, 'HEAD', 'HEAD', list_='bad.txt').returncode == 2


# A line's `!glob` words exclude paths from that line's glob only
EXCLUDING = 'watched/** !watched/skip/**\nwatched/skip/kept/**\n'


@pytest.mark.parametrize('path, runs', [('watched/a.sh', True), ('watched/x.txt', True), ('watched/skip/b.sh', False),
                                        ('watched/skip/kept/c.sh', True), ('unrelated.txt', False)])
def test_an_exclude_leaves_out_its_paths_from_its_own_line_only(repo, path, runs):
    (repo / 'watched' / 'skip' / 'kept').mkdir(parents=True)
    for rel in ('watched/skip/b.sh', 'watched/skip/kept/c.sh'):
        (repo / rel).write_text('x\n')
    (repo / 'excl.txt').write_text(EXCLUDING)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'excl')
    base = _git(repo, 'rev-parse', 'HEAD')
    head = _commit(repo, path, 'changed\n')
    out = _impact(repo, base, head, list_='excl.txt')
    assert out.returncode == (0 if runs else 1), out.stdout + out.stderr
    (repo / path).write_text('again\n')
    assert _impact(repo, head, list_='excl.txt').returncode == (0 if runs else 1)


@pytest.mark.parametrize('content', ['!watched/**\n', 'watched/** !gone/**\n'])
def test_a_line_that_starts_with_an_exclude_or_excludes_nothing_is_refused(repo, content):
    (repo / 'bad.txt').write_text(content)
    assert _impact(repo, 'HEAD', 'HEAD', list_='bad.txt').returncode == 2


# The old dev-only impact optimization is replaced by the shared fail-closed profile.
@pytest.mark.parametrize('level,runs', [('L1', False), ('L2', False), ('L3', True)])
def test_faults_follow_the_complete_regression_profile(level, runs):
    job = load('tests.yml')['jobs']['test-backend-faults']
    ctx = {'needs': {'scope': {'outputs': {'level': level, 'sha': 'a' * 40}}}}
    assert bool(evaluate(job['if'], ctx)) is runs
    checkout = next(s for s in job['steps'] if 'actions/checkout' in s.get('uses', ''))
    assert render(checkout['with']['ref'], ctx) == 'a' * 40
    assert not any('impact.sh' in s.get('run', '') for s in job['steps'])
