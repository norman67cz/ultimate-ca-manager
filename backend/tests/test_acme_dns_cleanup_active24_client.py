"""Exercise the real ACTIVE24 provider through the shared ACME cleanup client.

Only its HTTP transport is replaced; no DNS or ACTIVE24 request leaves the test.
"""

from types import SimpleNamespace

import pytest

from services.acme import acme_client_service as module
from services.acme.acme_client_service import AcmeClientService
from services.acme.dns_providers.active24 import Active24DnsProvider, _RecordNotFound


def _order():
    return SimpleNamespace(
        challenge_type='dns-01', dns_provider_id=7, id=9,
        challenges_dict={name: {
            'dns_txt_name': f'_acme-challenge.{name}', 'dns_txt_value': f'value-{name}',
        } for name in ('a.example.cz', 'b.example.cz')},
    )


def _client(monkeypatch, provider):
    monkeypatch.setattr(module.db.session, 'get', lambda *_: SimpleNamespace(provider_type='active24'))
    monkeypatch.setattr(module, 'saved_credentials', lambda *_: {})
    monkeypatch.setattr(module, 'create_provider', lambda *_: provider)
    monkeypatch.setattr(module, 'keep_for_another_order', lambda *_: False)


@pytest.mark.parametrize('first_page', [0, 1])
def test_paged_exact_values_and_independent_domains(monkeypatch, first_page):
    provider = Active24DnsProvider({'api_key': 'synthetic', 'api_secret': 'synthetic'})
    _client(monkeypatch, provider)
    requests, deleted = [], []

    def request(method, path, payload=None, params=None):
        requests.append((method, path, dict(params or {})))
        if path == '/v1/user/self/service':
            return True, {'items': [{'serviceName': 'domain', 'name': 'example.cz', 'id': 7}]}, ''
        if method == 'DELETE':
            deleted.append(path.rsplit('/', 1)[-1])
            return True, None, ''
        name = params['filters[name]']
        value = params['filters[content]']
        records = [
            {'id': f'foreign-{name}', 'type': 'TXT', 'name': name, 'content': 'foreign'},
            {'id': f'target-{name}', 'type': 'TXT', 'name': name, 'content': value},
        ]
        page = params.get('page', first_page)
        return True, {
            'data': [records[page - first_page]], 'currentPage': page,
            'rowsPerPage': 1, 'totalPages': 2, 'totalRecords': 2,
        }, ''

    monkeypatch.setattr(provider, '_request', request)
    assert AcmeClientService.cleanup_dns_challenge(_order()) == (True, 'DNS records cleaned up')
    assert deleted == ['target-_acme-challenge.a', 'target-_acme-challenge.b']
    assert [params.get('page') for method, _, params in requests if method == 'GET' and params] == [
        None, first_page + 1, None, first_page + 1]


def test_absent_record_and_missing_value_do_not_claim_delete(monkeypatch):
    provider = Active24DnsProvider({'api_key': 'synthetic', 'api_secret': 'synthetic'})
    _client(monkeypatch, provider)
    deletes = []

    def request(method, path, payload=None, params=None):
        if path == '/v1/user/self/service':
            return True, {'items': [{'serviceName': 'domain', 'name': 'example.cz', 'id': 7}]}, ''
        if method == 'DELETE':
            deletes.append(path)
        return True, [], ''

    monkeypatch.setattr(provider, '_request', request)
    item = _order()
    item.challenges_dict['b.example.cz'].pop('dns_txt_value')
    ok, detail = AcmeClientService.cleanup_dns_challenge(item)
    assert ok and '1 processed' in detail and 'removed' not in detail
    assert deletes == []


@pytest.mark.parametrize('failure', ['partial', 'invalid', 'duplicate', 'http206'])
def test_unverifiable_first_domain_does_not_prevent_second(monkeypatch, failure):
    provider = Active24DnsProvider({'api_key': 'synthetic', 'api_secret': 'synthetic'})
    _client(monkeypatch, provider)
    deleted = []

    def request(method, path, payload=None, params=None):
        if path == '/v1/user/self/service':
            return True, {'items': [{'serviceName': 'domain', 'name': 'example.cz', 'id': 7}]}, ''
        if method == 'DELETE':
            deleted.append(path.rsplit('/', 1)[-1])
            return True, None, ''
        name = params['filters[name]']
        value = params['filters[content]']
        if name.endswith('.a'):
            if failure == 'http206':
                return False, None, 'Incomplete response from ACTIVE24 API (HTTP 206)'
            if failure == 'invalid':
                return True, {'data': 'invalid'}, ''
            record = {'id': 'same', 'type': 'TXT', 'name': name, 'content': value}
            if failure == 'duplicate':
                return True, [record, record], ''
            return True, {'data': [record], 'currentPage': 0, 'rowsPerPage': 1,
                          'totalPages': 2, 'totalRecords': 2}, ''
        return True, [{'id': 'b', 'type': 'TXT', 'name': name, 'content': value}], ''

    monkeypatch.setattr(provider, '_request', request)
    ok, detail = AcmeClientService.cleanup_dns_challenge(_order())
    assert not ok and 'a.example.cz' in detail and '1 processed' in detail
    assert deleted == ['b']


@pytest.mark.parametrize('outcome', ['confirmed_absent', 'still_present', 'zone_changed', 'partial'])
def test_delete_404_requires_complete_confirmation(monkeypatch, outcome):
    provider = Active24DnsProvider({'api_key': 'synthetic', 'api_secret': 'synthetic'})
    _client(monkeypatch, provider)
    item = _order()
    item.challenges_dict.pop('b.example.cz')
    listings = 0

    def request(method, path, payload=None, params=None):
        nonlocal listings
        if path == '/v1/user/self/service':
            zone = 'other.cz' if outcome == 'zone_changed' and listings else 'example.cz'
            return True, {'items': [{'serviceName': 'domain', 'name': zone, 'id': 7}]}, ''
        if method == 'DELETE':
            raise _RecordNotFound
        listings += 1
        name = params['filters[name]']
        value = params['filters[content]']
        record = {'id': 'a', 'type': 'TXT', 'name': name, 'content': value}
        if listings == 1 or outcome == 'still_present':
            return True, [record], ''
        if outcome == 'partial':
            return False, None, 'Incomplete response from ACTIVE24 API (HTTP 206)'
        return True, [], ''

    monkeypatch.setattr(provider, '_request', request)
    ok, detail = AcmeClientService.cleanup_dns_challenge(item)
    assert ok is (outcome == 'confirmed_absent')
    assert 'removed' not in detail
