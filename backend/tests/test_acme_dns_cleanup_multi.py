"""Cleanup keeps processing independent TXT targets after one local failure."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from services.acme import acme_client_service as module
from services.acme.acme_client_service import AcmeClientService


def order(domains):
    return SimpleNamespace(challenge_type='dns-01', dns_provider_id=7, id=9,
                           challenges_dict={domain: {'dns_txt_name': f'_acme-challenge.{domain}',
                                                     'dns_txt_value': f'value-{domain}'}
                                            for domain in domains})


def test_refusal_does_not_skip_independent_domain(monkeypatch):
    provider = Mock(SINGLE_TXT_VALUE=False)
    provider.single_value_key.side_effect = lambda name: name.lower().rstrip('.')
    provider.delete_txt_record.side_effect = [(False, 'synthetic refusal'), (True, 'ok')]
    monkeypatch.setattr(module.db.session, 'get', lambda *_: SimpleNamespace(provider_type='cloudflare'))
    monkeypatch.setattr(module, 'saved_credentials', lambda *_: {})
    monkeypatch.setattr(module, 'create_provider', lambda *_: provider)
    monkeypatch.setattr(module, 'keep_for_another_order', lambda *_: False)
    result = AcmeClientService.cleanup_dns_challenge(order(['first.invalid', 'second.invalid']))
    assert result[0] is False and 'first.invalid' in result[1]
    assert [call.kwargs['domain'] for call in provider.delete_txt_record.call_args_list] == [
        'first.invalid', 'second.invalid']

@pytest.mark.parametrize('bad,kind', [(0,'refused'), (1,'refused'), (2,'refused'), (0,'exception'), (1,'exception'), (2,'exception')])
def test_local_failure_keeps_other_targets_and_aggregate(monkeypatch, bad, kind):
    provider = Mock(SINGLE_TXT_VALUE=False)
    provider.single_value_key.side_effect = lambda name: name.lower().rstrip('.')
    calls = []
    def delete(**kw):
        calls.append(kw['domain'])
        if len(calls)-1 == bad:
            if kind == 'exception':
                raise RuntimeError('synthetic private provider response')
            return False, 'synthetic refusal'
        return True, 'ok'
    provider.delete_txt_record.side_effect = delete
    monkeypatch.setattr(module.db.session,'get',lambda *_: SimpleNamespace(provider_type='cloudflare'))
    monkeypatch.setattr(module,'saved_credentials',lambda *_: {})
    monkeypatch.setattr(module,'create_provider',lambda *_: provider)
    monkeypatch.setattr(module,'keep_for_another_order',lambda *_: False)
    ok, detail=AcmeClientService.cleanup_dns_challenge(order(['one.invalid','two.invalid','three.invalid']))
    assert not ok and 'synthetic private provider response' not in detail
    assert calls == ['one.invalid','two.invalid','three.invalid']


def test_alias_after_uncertain_delete_is_not_repeated(monkeypatch):
    provider = Mock(SINGLE_TXT_VALUE=False)
    provider.single_value_key.side_effect=lambda name: name.lower().rstrip('.')
    provider.delete_txt_record.side_effect=[(False,'refused'),(True,'ok')]
    monkeypatch.setattr(module.db.session,'get',lambda *_: SimpleNamespace(provider_type='cloudflare'))
    monkeypatch.setattr(module,'saved_credentials',lambda *_: {})
    monkeypatch.setattr(module,'create_provider',lambda *_: provider)
    monkeypatch.setattr(module,'keep_for_another_order',lambda *_: False)
    item=order(['one.invalid','*.one.invalid','other.invalid'])
    item.challenges_dict['*.one.invalid']={'dns_txt_name':'_acme-challenge.one.invalid','dns_txt_value':'value-one.invalid'}
    ok,_=AcmeClientService.cleanup_dns_challenge(item)
    assert not ok
    assert [c.kwargs['domain'] for c in provider.delete_txt_record.call_args_list] == ['one.invalid','other.invalid']


def test_previous_failure_survives_lock_failure(monkeypatch):
    from contextlib import contextmanager
    provider=Mock(SINGLE_TXT_VALUE=False)
    provider.single_value_key.side_effect=lambda n:n.lower().rstrip('.')
    provider.delete_txt_record.return_value=False,'refused'
    monkeypatch.setattr(module.db.session,'get',lambda *_: SimpleNamespace(provider_type='cloudflare'))
    monkeypatch.setattr(module,'saved_credentials',lambda *_: {})
    monkeypatch.setattr(module,'create_provider',lambda *_: provider)
    monkeypatch.setattr(module,'keep_for_another_order',lambda *_: False)
    @contextmanager
    def lock(name,*,required=False):
        assert required
        if name.endswith('two.invalid'):raise RuntimeError('synthetic private lock message')
        yield
    monkeypatch.setattr(module,'txt_record_lock',lock)
    result=AcmeClientService.cleanup_dns_challenge(order(['one.invalid','two.invalid','three.invalid']))
    assert result[0] is False and 'one.invalid' in result[1] and 'lock or order sharing' in result[1]
    assert 'synthetic private lock message' not in result[1]
    assert provider.delete_txt_record.call_count==1


def test_equivalent_name_alias_and_distinct_value(monkeypatch):
    provider=Mock(SINGLE_TXT_VALUE=False)
    provider.single_value_key.side_effect=lambda n:n.lower().rstrip('.')
    provider.delete_txt_record.side_effect=[(False,'refused'),(True,'ok')]
    monkeypatch.setattr(module.db.session,'get',lambda *_: SimpleNamespace(provider_type='cloudflare'))
    monkeypatch.setattr(module,'saved_credentials',lambda *_: {})
    monkeypatch.setattr(module,'create_provider',lambda *_: provider)
    monkeypatch.setattr(module,'keep_for_another_order',lambda *_: False)
    item=order(['one.invalid','alias.invalid','distinct.invalid'])
    item.challenges_dict['alias.invalid']={'dns_txt_name':'_ACME-CHALLENGE.ONE.INVALID.','dns_txt_value':'value-one.invalid'}
    item.challenges_dict['distinct.invalid']={'dns_txt_name':'_ACME-CHALLENGE.ONE.INVALID.','dns_txt_value':'VALUE-one.invalid'}
    assert AcmeClientService.cleanup_dns_challenge(item)[0] is False
    assert [c.kwargs['domain'] for c in provider.delete_txt_record.call_args_list]==['one.invalid','distinct.invalid']


def test_required_local_lock_refuses_contention(monkeypatch, tmp_path):
    import hashlib
    import subprocess
    import sys
    from services.acme import dns_txt_lock
    from utils.process_lock import LockBusyError
    monkeypatch.setattr(dns_txt_lock, '_cluster_wide', lambda: False)
    monkeypatch.setattr(dns_txt_lock.Config, 'DATA_DIR', str(tmp_path))
    monkeypatch.setattr(dns_txt_lock, 'LOCK_WAIT_SECONDS', 0)
    name = '_acme-challenge.example.invalid'
    digest = hashlib.sha256(name.lower().encode()).hexdigest()[:16]
    path = tmp_path / f'.acme_dns_txt-{digest}.lock'
    code = ("import fcntl,sys; f=open(sys.argv[1],'a+'); "
            "fcntl.flock(f,fcntl.LOCK_EX); print('ready',flush=True); sys.stdin.read()")
    child = subprocess.Popen([sys.executable, '-c', code, str(path)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == 'ready'
        with pytest.raises(LockBusyError):
            with dns_txt_lock.txt_record_lock(name, required=True):
                pytest.fail('A held TXT target must not be deleted')
    finally:
        child.stdin.close()
        assert child.wait(timeout=5) == 0
    with dns_txt_lock.txt_record_lock(name, required=True):
        pass


def test_shared_and_missing_value_are_reported_without_delete(monkeypatch):
    provider=Mock(SINGLE_TXT_VALUE=True)
    provider.single_value_key.side_effect=lambda n:n.lower().rstrip('.')
    monkeypatch.setattr(module.db.session,'get',lambda *_: SimpleNamespace(provider_type='duckdns'))
    monkeypatch.setattr(module,'saved_credentials',lambda *_: {})
    monkeypatch.setattr(module,'create_provider',lambda *_: provider)
    monkeypatch.setattr(module,'keep_for_another_order',lambda *_: True)
    item=order(['shared.invalid','missing.invalid'])
    item.challenges_dict['missing.invalid'].pop('dns_txt_value')
    ok,detail=AcmeClientService.cleanup_dns_challenge(item)
    assert ok and '1 left for another order' in detail and '1 without TXT value' in detail
    provider.delete_txt_record.assert_not_called()
