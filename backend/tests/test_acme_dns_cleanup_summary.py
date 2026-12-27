"""The cleanup summary counts completed targets, never inferred DELETE calls."""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from services.acme import acme_client_service as module
from services.acme.acme_client_service import AcmeClientService


def _order(names):
    return SimpleNamespace(
        challenge_type='dns-01', dns_provider_id=7, id=9,
        challenges_dict={name: {
            'dns_txt_name': f'_acme-challenge.{name}',
            'dns_txt_value': f'value-{name}',
        } for name in names},
    )


@pytest.fixture
def setup_cleanup(monkeypatch):
    provider = Mock(SINGLE_TXT_VALUE=False)
    provider.single_value_key.side_effect = lambda name: name.lower().rstrip('.')
    monkeypatch.setattr(module.db.session, 'get', lambda *_: SimpleNamespace(provider_type='cloudflare'))
    monkeypatch.setattr(module, 'saved_credentials', lambda *_: {})
    monkeypatch.setattr(module, 'create_provider', lambda *_: provider)
    monkeypatch.setattr(module, 'keep_for_another_order', lambda *_: False)
    return provider


def test_confirmed_absence_is_processed_not_reported_as_removed(setup_cleanup):
    provider = setup_cleanup
    provider.delete_txt_record.return_value = True, 'TXT record is already absent'
    item = _order(['a.invalid', 'b.invalid'])
    item.challenges_dict['b.invalid'].pop('dns_txt_value')

    ok, detail = AcmeClientService.cleanup_dns_challenge(item)

    assert ok
    assert '1 processed' in detail and '1 without TXT value' in detail
    assert 'removed' not in detail
    provider.delete_txt_record.assert_called_once()


def test_refused_shared_and_missing_keep_all_counts(setup_cleanup, monkeypatch):
    provider = setup_cleanup
    provider.delete_txt_record.return_value = False, 'private provider response'
    monkeypatch.setattr(module, 'keep_for_another_order', lambda _provider, name, _id: name.endswith('b.invalid'))
    item = _order(['a.invalid', 'b.invalid', 'c.invalid'])
    item.challenges_dict['c.invalid'].pop('dns_txt_value')

    ok, detail = AcmeClientService.cleanup_dns_challenge(item)

    assert not ok
    assert detail.startswith('DNS cleanup refused for _acme-challenge.a.invalid')
    assert '0 processed, 1 left for another order, 1 without TXT value, 1 failed' in detail
    assert 'private provider response' not in detail
    provider.delete_txt_record.assert_called_once()


def test_confirmed_absence_then_failure_counts_processed_target(setup_cleanup):
    provider = setup_cleanup
    provider.delete_txt_record.side_effect = [(True, 'already absent'), (False, 'private response')]
    item = _order(['a.invalid', 'b.invalid', 'c.invalid'])
    item.challenges_dict['c.invalid'].pop('dns_txt_value')
    ok, detail = AcmeClientService.cleanup_dns_challenge(item)
    assert not ok
    assert '1 processed, 0 left for another order, 1 without TXT value, 1 failed' in detail
    assert 'private response' not in detail
    assert [call.kwargs['domain'] for call in provider.delete_txt_record.call_args_list] == [
        'a.invalid', 'b.invalid']


@pytest.mark.parametrize('stop_at', ['lock', 'sharing'])
def test_stop_preserves_prior_errors_and_does_not_count_remainder(setup_cleanup, monkeypatch, stop_at):
    provider = setup_cleanup
    provider.delete_txt_record.side_effect = [(False, 'private refusal'), RuntimeError('private exception')]
    item = _order(['a.invalid', 'b.invalid', 'c.invalid', 'd.invalid', 'e.invalid', 'f.invalid'])
    item.challenges_dict['d.invalid'].pop('dns_txt_value')
    # Keep one target before the first failure; stop after two independent failures.
    def keep(_provider, name, _order_id):
        if stop_at == 'sharing' and name.endswith('e.invalid'):
            raise RuntimeError('private sharing detail')
        return name.endswith('a.invalid')

    monkeypatch.setattr(module, 'keep_for_another_order', keep)

    @contextmanager
    def lock(name, *, required=False):
        assert required
        if stop_at == 'lock' and name.endswith('e.invalid'):
            raise RuntimeError('private lock error')
        yield

    monkeypatch.setattr(module, 'txt_record_lock', lock)
    ok, detail = AcmeClientService.cleanup_dns_challenge(item)
    assert not ok
    assert detail.index('DNS cleanup refused for _acme-challenge.b.invalid') < detail.index(
        'DNS cleanup failed for _acme-challenge.c.invalid') < detail.index('DNS cleanup stopped')
    assert '0 processed, 1 left for another order, 1 without TXT value, 3 failed' in detail
    assert 'private' not in detail
    assert [call.kwargs['domain'] for call in provider.delete_txt_record.call_args_list] == [
        'b.invalid', 'c.invalid']


def test_actual_success_and_all_shared(setup_cleanup, monkeypatch):
    provider = setup_cleanup
    provider.delete_txt_record.return_value = True, 'deleted'
    assert AcmeClientService.cleanup_dns_challenge(_order(['a.invalid', 'b.invalid'])) == (
        True, 'DNS records cleaned up')
    monkeypatch.setattr(module, 'keep_for_another_order', lambda *_: True)
    provider.delete_txt_record.reset_mock()
    ok, detail = AcmeClientService.cleanup_dns_challenge(_order(['a.invalid', 'b.invalid']))
    assert ok and '0 processed, 2 left for another order' in detail
    provider.delete_txt_record.assert_not_called()


def test_alias_after_provider_exception_is_not_retried(setup_cleanup):
    provider = setup_cleanup
    provider.delete_txt_record.side_effect = [RuntimeError('private exception'), (True, 'ok')]
    item = _order(['a.invalid', 'alias.invalid', 'b.invalid'])
    item.challenges_dict['alias.invalid'] = {
        'dns_txt_name': '_ACME-CHALLENGE.A.INVALID.', 'dns_txt_value': 'value-a.invalid'}
    ok, detail = AcmeClientService.cleanup_dns_challenge(item)
    assert not ok and '1 processed' in detail and '1 failed' in detail
    assert [call.kwargs['domain'] for call in provider.delete_txt_record.call_args_list] == [
        'a.invalid', 'b.invalid']


def test_required_local_lock_waits_for_other_process_then_recovers(monkeypatch, tmp_path):
    import hashlib
    import subprocess
    import sys
    import time

    from services.acme import dns_txt_lock

    monkeypatch.setattr(dns_txt_lock, '_cluster_wide', lambda: False)
    monkeypatch.setattr(dns_txt_lock.Config, 'DATA_DIR', str(tmp_path))
    monkeypatch.setattr(dns_txt_lock, 'LOCK_WAIT_SECONDS', 2)
    name = '_acme-challenge.release.invalid'
    digest = hashlib.sha256(name.lower().encode()).hexdigest()[:16]
    path = tmp_path / f'.acme_dns_txt-{digest}.lock'
    code = ("import fcntl,sys,time; f=open(sys.argv[1],'a+'); "
            "fcntl.flock(f,fcntl.LOCK_EX); print('ready',flush=True); time.sleep(.35)")
    child = subprocess.Popen([sys.executable, '-c', code, str(path)], stdout=subprocess.PIPE,
                             text=True)
    try:
        assert child.stdout.readline().strip() == 'ready'
        started = time.monotonic()
        with dns_txt_lock.txt_record_lock(name, required=True):
            assert time.monotonic() - started >= .25
        assert child.wait(timeout=5) == 0
        with pytest.raises(RuntimeError, match='synthetic callback'):
            with dns_txt_lock.txt_record_lock(name, required=True):
                raise RuntimeError('synthetic callback')
        with dns_txt_lock.txt_record_lock(name, required=True):
            pass
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=5)


def test_required_local_lock_propagates_system_error(monkeypatch):
    from services.acme import dns_txt_lock

    monkeypatch.setattr(dns_txt_lock, '_cluster_wide', lambda: False)

    @contextmanager
    def broken_lock(*_args, **_kwargs):
        raise PermissionError('synthetic inaccessible lock path')
        yield

    monkeypatch.setattr(dns_txt_lock, 'process_lock', broken_lock)
    with pytest.raises(PermissionError):
        with dns_txt_lock.txt_record_lock('_acme-challenge.invalid', required=True):
            pytest.fail('A system error cannot enter the protected section')


def test_client_stops_before_sharing_check_when_local_lock_is_held(setup_cleanup, monkeypatch, tmp_path):
    import hashlib
    import subprocess
    import sys

    from services.acme import dns_txt_lock

    provider = setup_cleanup
    provider.delete_txt_record.return_value = False, 'synthetic refusal'
    sharing = Mock(return_value=False)
    monkeypatch.setattr(module, 'keep_for_another_order', sharing)
    monkeypatch.setattr(dns_txt_lock, '_cluster_wide', lambda: False)
    monkeypatch.setattr(dns_txt_lock.Config, 'DATA_DIR', str(tmp_path))
    monkeypatch.setattr(dns_txt_lock, 'LOCK_WAIT_SECONDS', .1)
    name = '_acme-challenge.b.invalid'
    digest = hashlib.sha256(name.lower().encode()).hexdigest()[:16]
    path = tmp_path / f'.acme_dns_txt-{digest}.lock'
    code = ("import fcntl,sys; f=open(sys.argv[1],'a+'); "
            "fcntl.flock(f,fcntl.LOCK_EX); print('ready',flush=True); sys.stdin.read()")
    child = subprocess.Popen([sys.executable, '-c', code, str(path)], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == 'ready'
        ok, detail = AcmeClientService.cleanup_dns_challenge(_order([
            'a.invalid', 'b.invalid', 'c.invalid']))
        assert not ok and 'a.invalid' in detail and 'DNS cleanup stopped' in detail
        assert '0 processed, 0 left for another order, 0 without TXT value, 2 failed' in detail
        assert [c.kwargs['domain'] for c in provider.delete_txt_record.call_args_list] == ['a.invalid']
        assert [c.args[1] for c in sharing.call_args_list] == ['_acme-challenge.a.invalid']
    finally:
        child.stdin.close()
        assert child.wait(timeout=5) == 0
