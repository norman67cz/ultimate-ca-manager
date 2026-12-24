"""Shared-client cleanup with real multi-value and single-value provider classes."""

from types import SimpleNamespace

from services.acme import acme_client_service as module
from services.acme.acme_client_service import AcmeClientService
from services.acme.dns_providers.cloudflare import CloudflareDnsProvider
from services.acme.dns_providers.duckdns import DuckDnsDnsProvider


def _wire(monkeypatch, provider, provider_type):
    monkeypatch.setattr(module.db.session, 'get', lambda *_: SimpleNamespace(provider_type=provider_type))
    monkeypatch.setattr(module, 'saved_credentials', lambda *_: {})
    monkeypatch.setattr(module, 'create_provider', lambda *_: provider)
    monkeypatch.setattr(module, 'keep_for_another_order', lambda *_: False)


def _order(items):
    return SimpleNamespace(challenge_type='dns-01', dns_provider_id=7, id=9,
                           challenges_dict={domain: {'dns_txt_name': name, 'dns_txt_value': value}
                                            for domain, name, value in items})


def test_cloudflare_keeps_foreign_value_and_processes_distinct_values(monkeypatch):
    provider = CloudflareDnsProvider({'api_token': 'synthetic'})
    provider._zone_cache['example.cz'] = 'zone'
    _wire(monkeypatch, provider, 'cloudflare')
    deleted = []

    def request(method, path, data=None, params=None):
        if method == 'DELETE':
            deleted.append(path.rsplit('/', 1)[-1])
            return True, {}
        value = 'a' if len(deleted) == 0 else 'B'
        return True, [
            {'id': 'foreign', 'content': 'foreign'},
            {'id': value, 'content': value},
        ]

    monkeypatch.setattr(provider, '_request', request)
    name = '_acme-challenge.example.cz'
    item = _order([('example.cz', name, 'a'), ('*.example.cz', name, 'B')])
    ok, detail = AcmeClientService.cleanup_dns_challenge(item)
    assert ok and detail == 'DNS records cleaned up'
    assert deleted == ['a', 'B']


def test_duckdns_alias_cleared_once_and_wildcard_stripped(monkeypatch):
    from services.acme.dns_providers import duckdns

    provider = DuckDnsDnsProvider({'token': 'synthetic'})
    _wire(monkeypatch, provider, 'duckdns')
    calls = []

    def get(_url, *, params, timeout):
        calls.append((dict(params), timeout))
        return SimpleNamespace(text='OK')

    monkeypatch.setattr(duckdns.requests, 'get', get)
    name = '_acme-challenge.foo.duckdns.org'
    item = _order([('foo.duckdns.org', name, 'a'), ('*.foo.duckdns.org', name, 'b')])
    ok, detail = AcmeClientService.cleanup_dns_challenge(item)
    assert ok and detail == 'DNS records cleaned up'
    assert len(calls) == 1 and calls[0][0]['domains'] == 'foo'
    assert calls[0][0]['txt'] == '' and calls[0][0]['clear'] == 'true'


def test_manual_provider_requires_no_automatic_cleanup(monkeypatch):
    monkeypatch.setattr(module.db.session, 'get', lambda *_: SimpleNamespace(provider_type='manual'))
    assert AcmeClientService.cleanup_dns_challenge(_order([(
        'example.cz', '_acme-challenge.example.cz', 'synthetic')])) == (True, 'Manual cleanup required')


def test_provider_initialization_failure_does_not_attempt_delete(monkeypatch):
    monkeypatch.setattr(module.db.session, 'get', lambda *_: SimpleNamespace(provider_type='cloudflare'))
    monkeypatch.setattr(module, 'saved_credentials', lambda *_: {})

    def fail(_type, _credentials):
        raise ValueError('synthetic invalid provider configuration')

    monkeypatch.setattr(module, 'create_provider', fail)
    delete_calls = []
    monkeypatch.setattr(CloudflareDnsProvider, 'delete_txt_record',
                        lambda *_args, **_kwargs: delete_calls.append(True))
    ok, detail = AcmeClientService.cleanup_dns_challenge(_order([(
        'example.cz', '_acme-challenge.example.cz', 'synthetic')]))
    assert (ok, detail) == (False, 'DNS provider initialization failed')
    assert delete_calls == []


def test_cloudflare_alias_exception_case_and_foreign_value(monkeypatch):
    provider = CloudflareDnsProvider({'api_token': 'synthetic'})
    provider._zone_cache.update({'example.cz': 'zone', 'alias.example.cz': 'zone', 'b.example.cz': 'zone'})
    _wire(monkeypatch, provider, 'cloudflare')
    calls = []
    name = '_acme-challenge.example.cz'
    alias = '_ACME-CHALLENGE.EXAMPLE.CZ.'

    def request(method, path, data=None, params=None):
        calls.append((method, path, dict(params or {})))
        if method == 'GET':
            assert params['type'] == 'TXT'
            if params['name'] == name:
                return True, [{'id': 'foreign', 'content': 'foreign'},
                              {'id': 'a', 'content': 'a'}]
            if params['name'] == alias:
                return True, [{'id': 'foreign-alias', 'content': 'foreign'},
                              {'id': 'A', 'content': 'A'}]
            assert params['name'] == '_acme-challenge.b.example.cz'
            return True, [{'id': 'b', 'content': 'b'}, {'id': 'other-b', 'content': 'other'}]
        assert method == 'DELETE'
        if path.endswith('/a'):
            raise RuntimeError('synthetic transport exception')
        return True, {}

    monkeypatch.setattr(provider, '_request', request)
    item = _order([('example.cz', name, 'a'), ('*.example.cz', alias, 'a'),
                   ('alias.example.cz', alias, 'A'),
                   ('b.example.cz', '_acme-challenge.b.example.cz', 'b')])
    ok, detail = AcmeClientService.cleanup_dns_challenge(item)
    assert (ok, detail) == (False,
        'DNS cleanup failed for _acme-challenge.example.cz; '
        'DNS cleanup summary: 2 processed, 0 left for another order, '
        '0 without TXT value, 1 failed')
    assert [p for m, p, _ in calls if m == 'DELETE'] == [
        '/zones/zone/dns_records/a', '/zones/zone/dns_records/A', '/zones/zone/dns_records/b']
    assert len([1 for m, _, params in calls if m == 'GET' and params.get('name') == name]) == 1
    assert 'foreign' not in [p.rsplit('/', 1)[-1] for m, p, _ in calls if m == 'DELETE']


def test_duckdns_alias_and_independent_domain_after_transport_failure(monkeypatch):
    from services.acme.dns_providers import duckdns
    import requests

    provider = DuckDnsDnsProvider({'token': 'synthetic'})
    _wire(monkeypatch, provider, 'duckdns')
    calls = []

    def get(_url, *, params, timeout):
        calls.append((dict(params), timeout))
        if params['domains'] == 'foo':
            raise requests.Timeout('synthetic transport exception')
        assert params['domains'] == 'bar'
        return SimpleNamespace(text='OK')

    monkeypatch.setattr(duckdns.requests, 'get', get)
    item = _order([('foo.duckdns.org', '_acme-challenge.foo.duckdns.org', 'a'),
                   ('*.foo.duckdns.org', '_ACME-CHALLENGE.FOO.DUCKDNS.ORG.', 'A'),
                   ('bar.duckdns.org', '_acme-challenge.bar.duckdns.org', 'b')])
    ok, detail = AcmeClientService.cleanup_dns_challenge(item)
    assert (ok, detail) == (False,
        'DNS cleanup refused for _acme-challenge.foo.duckdns.org; '
        'DNS cleanup summary: 1 processed, 0 left for another order, '
        '0 without TXT value, 1 failed')
    assert [params['domains'] for params, _ in calls] == ['foo', 'bar']
    assert all(params['clear'] == 'true' and params['txt'] == '' and timeout == 30
               for params, timeout in calls)
    assert DuckDnsDnsProvider.single_value_key('_ACME-CHALLENGE.FOO.DUCKDNS.ORG.') == 'foo'
