"""Deterministic checks for the HA restore test's file observation window."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.ha import cluster as ha_cluster
from tests.ha import test_restore_files as restore_files


@pytest.fixture
def sample(tmp_path, monkeypatch):
    directory = tmp_path / 'certs'
    directory.mkdir()
    removed_name = 'removed.example.crt'
    kept_name = 'kept.example.crt'
    (directory / kept_name).write_bytes(b'kept')
    (directory / removed_name).write_bytes(b'old')
    wanted = {kept_name: b'kept'}
    reads = []
    queries = []
    monkeypatch.setattr(restore_files, '_cert_names', lambda _cluster: queries.append(1) or dict(wanted))
    return SimpleNamespace(node=SimpleNamespace(data_dir=tmp_path), directory=directory,
                           removed_name=removed_name, kept_name=kept_name,
                           wanted=wanted, reads=reads, queries=queries)


def _match(sample):
    return restore_files._matches(sample.node, object(), sample.removed_name)


def _vanish_on_read(monkeypatch, sample, name):
    original = Path.read_bytes
    vanished = []

    def read(path):
        sample.reads.append(path.name)
        if path.name == name and not vanished:
            vanished.append(path.name)
            path.unlink()
        return original(path)

    monkeypatch.setattr(Path, 'read_bytes', read)
    return vanished


def test_exact_sample_matches_without_retry(sample):
    (sample.directory / sample.removed_name).unlink()
    assert _match(sample) is True
    assert len(sample.queries) == 1


def test_expected_removal_during_read_rejects_sample_and_reads_fresh_data(sample, monkeypatch):
    original_glob = Path.glob
    first_listing = [(sample.directory / sample.kept_name),
                     (sample.directory / sample.removed_name)]
    listings = []

    def glob(path, pattern):
        if path == sample.directory and pattern == '*.crt' and not listings:
            listings.append(1)
            return iter(first_listing)
        return original_glob(path, pattern)

    monkeypatch.setattr(Path, 'glob', glob)
    vanished = _vanish_on_read(monkeypatch, sample, sample.removed_name)
    assert _match(sample) is False
    assert vanished == [sample.removed_name]
    assert sample.queries == []
    # The next sample must read current bytes and current database rows, not partial old data.
    (sample.directory / sample.kept_name).write_bytes(b'wrong PEM')
    assert _match(sample) is False
    sample.wanted[sample.kept_name] = b'wrong PEM'
    assert _match(sample) is True
    assert sample.reads.count(sample.kept_name) == 3
    assert len(sample.queries) == 2


@pytest.mark.parametrize('change', ['removed-stays', 'required-missing', 'content-differs', 'extra-file'])
def test_persistent_mismatch_never_succeeds(sample, change, monkeypatch):
    if change != 'removed-stays':
        (sample.directory / sample.removed_name).unlink()
    if change == 'required-missing':
        (sample.directory / sample.kept_name).unlink()
    elif change == 'content-differs':
        (sample.directory / sample.kept_name).write_bytes(b'wrong PEM')
    elif change == 'extra-file':
        (sample.directory / 'extra.crt').write_bytes(b'extra')
    assert _match(sample) is False
    monkeypatch.setattr(ha_cluster.time, 'monotonic', iter([0, 1]).__next__)
    with pytest.raises(AssertionError, match='not reached'):
        ha_cluster.wait_until(lambda: _match(sample), 0, change)


def test_missing_directory_is_not_an_empty_success(sample):
    for path in sample.directory.iterdir():
        path.unlink()
    sample.directory.rmdir()
    sample.wanted.clear()
    with pytest.raises(FileNotFoundError):
        _match(sample)


def test_unexpected_disappearance_propagates(sample, monkeypatch):
    _vanish_on_read(monkeypatch, sample, sample.kept_name)
    with pytest.raises(FileNotFoundError):
        _match(sample)


@pytest.mark.parametrize('error_type', [PermissionError, OSError])
def test_expected_name_with_other_io_error_propagates(sample, monkeypatch, error_type):
    original = Path.read_bytes

    def denied(path):
        if path.name == sample.removed_name:
            raise error_type(path)
        return original(path)

    monkeypatch.setattr(Path, 'read_bytes', denied)
    with pytest.raises(error_type):
        _match(sample)


def test_database_error_propagates(sample, monkeypatch):
    (sample.directory / sample.removed_name).unlink()

    def fail(_cluster):
        raise RuntimeError('database unavailable')

    monkeypatch.setattr(restore_files, '_cert_names', fail)
    with pytest.raises(RuntimeError, match='database unavailable'):
        _match(sample)


def test_strict_read_outside_wait_still_raises(sample, monkeypatch):
    _vanish_on_read(monkeypatch, sample, sample.removed_name)
    with pytest.raises(FileNotFoundError):
        restore_files._crt_files(sample.node)


def test_shared_symlink_directory_keeps_exact_matching(tmp_path, sample):
    link = tmp_path / 'shared-certs'
    link.symlink_to(sample.directory, target_is_directory=True)
    sample.node.data_dir = tmp_path / 'node'
    sample.node.data_dir.mkdir()
    (sample.node.data_dir / 'certs').symlink_to(link, target_is_directory=True)
    (sample.directory / sample.removed_name).unlink()
    assert _match(sample) is True
