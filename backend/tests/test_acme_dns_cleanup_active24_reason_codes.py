"""Stable ACTIVE24 cleanup reasons across the client, log, and committed audit."""

import json
import uuid
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
import requests

from models import db
from models.acme_models import AcmeClientOrder, DnsProvider
from models.audit_log import AuditLog
from services.acme import acme_client_service as client_module
from services.acme import order_housekeeping
from services.acme.acme_client_service import AcmeClientService
from services.acme.dns_providers.active24 import Active24DnsProvider
from utils.datetime_utils import utc_now

A = '_acme-challenge.a.example.cz'
B = '_acme-challenge.b.example.cz'
VALUE_A = 'synthetic-a'
VALUE_B = 'synthetic-b'
MARKER = 'SYNTHETIC_PROVIDER_DETAIL_DO_NOT_PROPAGATE'
SUMMARY = 'DNS cleanup summary: 1 processed, 0 left for another order, 0 without TXT value, 1 failed'

# Expected strings are deliberately independent of the production mapping.
CASES = [
    ('still_present', 'TXT_STILL_PRESENT'),
    ('zone_changed', 'ZONE_CHANGED'),
    ('zone_unavailable', 'ZONE_UNAVAILABLE'),
    ('http206', 'INCOMPLETE_LISTING'),
    ('timeout', 'API_TIMEOUT'),
    ('unavailable', 'API_UNAVAILABLE'),
    ('http500', 'API_UNAVAILABLE'),
    ('http502', 'API_UNAVAILABLE'),
    ('http503', 'API_UNAVAILABLE'),
    ('http504', 'API_UNAVAILABLE'),
    ('auth', 'AUTH_FAILED'),
    ('rate', 'RATE_LIMITED'),
    ('http422', None),
]


def _reply(status, payload=None):
    return SimpleNamespace(status_code=status, content=b'' if payload is None else b'{}',
                           json=lambda: payload)


def _transport(provider, monkeypatch, mode, *, name_a=A, name_b=B):
    """Only session.request is replaced; the real provider parses HTTP statuses."""
    calls = []
    service_reads = 0
    a_reads = 0

    def request(method, url, *, headers, json=None, params=None, timeout):
        nonlocal service_reads, a_reads
        path = urlsplit(url).path
        calls.append((method, path, dict(params or {})))
        if path == '/v1/user/self/service':
            service_reads += 1
            if mode == 'zone_unavailable':
                zones = [{'serviceName': 'domain', 'name': 'example.cz', 'id': 7}]
            elif mode == 'zone_changed' and service_reads == 2:
                zones = [{'serviceName': 'domain', 'name': 'example.cz', 'id': 7},
                         {'serviceName': 'domain', 'name': name_a.removeprefix('_acme-challenge.'), 'id': 8}]
            else:
                zones = [{'serviceName': 'domain', 'name': 'example.cz', 'id': 7}]
            return _reply(200, {'items': zones})
        if method == 'DELETE':
            return _reply(404 if path.endswith('/a') else 200)
        assert method == 'GET' and path.endswith('/dns/record')
        name, value = params['filters[name]'], params['filters[content]']
        if value == VALUE_A:
            a_reads += 1
            if a_reads > 1:
                if mode == 'http206':
                    return _reply(206)
                if mode == 'timeout':
                    raise requests.Timeout(MARKER)
                if mode == 'unavailable':
                    raise requests.ConnectionError(MARKER)
                if mode == 'http500':
                    return _reply(500)
                if mode == 'http502':
                    return _reply(502)
                if mode == 'http503':
                    return _reply(503)
                if mode == 'http504':
                    return _reply(504)
                if mode == 'auth':
                    return _reply(401)
                if mode == 'rate':
                    return _reply(429)
                if mode == 'http422':
                    return _reply(422, {'title': MARKER})
                if mode == 'zone_changed':
                    raise AssertionError('zone change must stop before record listing')
                if mode != 'still_present':
                    raise AssertionError(f'unexpected mode {mode}')
            return _reply(200, [{'id': 'a', 'type': 'TXT', 'name': name, 'content': value}])
        assert value == VALUE_B
        return _reply(200, [{'id': 'b', 'type': 'TXT', 'name': name, 'content': value},
                            {'id': 'foreign', 'type': 'TXT', 'name': name, 'content': 'foreign'}])

    monkeypatch.setattr(provider.session, 'request', request)
    return calls


def _order(*, zone_unavailable=False):
    domain_a = 'a.other.cz' if zone_unavailable else 'a.example.cz'
    name_a = '_acme-challenge.a.other.cz' if zone_unavailable else A
    return SimpleNamespace(challenge_type='dns-01', dns_provider_id=7, id=9,
                           challenges_dict={domain_a: {'dns_txt_name': name_a,
                                                        'dns_txt_value': VALUE_A},
                                            'b.example.cz': {'dns_txt_name': B,
                                                             'dns_txt_value': VALUE_B}})


def _wire(monkeypatch, provider, *, provider_type='active24'):
    monkeypatch.setattr(client_module.db.session, 'get',
                        lambda *_: SimpleNamespace(provider_type=provider_type, id=7))
    monkeypatch.setattr(client_module, 'saved_credentials', lambda *_: {})
    monkeypatch.setattr(client_module, 'create_provider', lambda *_: provider)
    monkeypatch.setattr(client_module, 'keep_for_another_order', lambda *_: False)


@pytest.mark.parametrize('mode,code', CASES)
def test_actual_active24_transport_classifies_two_independent_targets(monkeypatch, caplog, mode, code):
    provider = Active24DnsProvider({'api_key': 'synthetic', 'api_secret': 'synthetic'})
    _wire(monkeypatch, provider)
    calls = _transport(provider, monkeypatch, mode)
    order = _order(zone_unavailable=mode == 'zone_unavailable')
    ok, detail = AcmeClientService.cleanup_dns_challenge(order)
    name_a = order.challenges_dict[next(iter(order.challenges_dict))]['dns_txt_name']
    reason = f'DNS cleanup refused for {name_a}'
    if code is not None:
        reason += f': ACTIVE24 {code}'
    assert (ok, detail) == (False, f'{reason}; {SUMMARY}')
    client_logs = [r.getMessage() for r in caplog.records if r.name == client_module.logger.name]
    assert reason in client_logs
    assert MARKER not in detail and all(MARKER not in line for line in client_logs)
    deletes = [path for method, path, _ in calls if method == 'DELETE']
    assert deletes == ([] if mode == 'zone_unavailable' else ['/v2/service/7/dns/record/a']) + [
        '/v2/service/7/dns/record/b']
    assert deletes.count('/v2/service/7/dns/record/a') <= 1
    assert deletes.count('/v2/service/7/dns/record/b') == 1
    assert [params['filters[content]'] for method, _, params in calls if method == 'GET' and 'filters[content]' in params][-1] == VALUE_B


@pytest.mark.parametrize('raw', ['unknown ' + MARKER,
                                 'ACTIVE24 API timeout ' + MARKER,
                                 'ACTIVE24 API error (HTTP 422): ' + MARKER,
                                 '', None, ['ACTIVE24 API timeout']])
def test_unknown_reason_never_uses_provider_text(monkeypatch, caplog, raw):
    provider = Active24DnsProvider({'api_key': 'synthetic', 'api_secret': 'synthetic'})
    _wire(monkeypatch, provider)
    calls = []

    def delete(domain, record_name, record_value):
        calls.append((domain, record_name, record_value))
        return (False, raw) if domain.startswith('a.') else (True, 'deleted')

    monkeypatch.setattr(provider, 'delete_txt_record', delete)
    ok, detail = AcmeClientService.cleanup_dns_challenge(_order())
    reason = f'DNS cleanup refused for {A}'
    assert (ok, detail) == (False, f'{reason}; {SUMMARY}')
    assert calls == [('a.example.cz', A, VALUE_A), ('b.example.cz', B, VALUE_B)]
    assert MARKER not in detail
    assert reason in [r.getMessage() for r in caplog.records if r.name == client_module.logger.name]


def test_non_active24_provider_cannot_claim_active24_category(monkeypatch, caplog):
    provider = Active24DnsProvider({'api_key': 'synthetic', 'api_secret': 'synthetic'})
    _wire(monkeypatch, provider, provider_type='cloudflare')
    monkeypatch.setattr(provider, 'delete_txt_record',
                        lambda **_: (False, 'ACTIVE24 API timeout'))
    ok, detail = AcmeClientService.cleanup_dns_challenge(_order())
    assert (ok, detail) == (False, f'DNS cleanup refused for {A}; DNS cleanup refused for {B}; '
                                   'DNS cleanup summary: 0 processed, 0 left for another order, '
                                   '0 without TXT value, 2 failed')
    assert all('ACTIVE24 API_TIMEOUT' not in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize('mode,code', CASES)
def test_housekeeping_persists_active24_category(app, monkeypatch, caplog, mode, code):
    with app.app_context():
        suffix = uuid.uuid4().hex[:8]
        provider_row = DnsProvider(name=f'h07-{suffix}', provider_type='active24', credentials='{}')
        db.session.add(provider_row)
        db.session.flush()
        domain = f'a.{suffix}.other.cz' if mode == 'zone_unavailable' else f'a.{suffix}.example.cz'
        name = f'_acme-challenge.{domain}'
        stale = AcmeClientOrder(domains=json.dumps([domain]), challenge_type='dns-01',
                                dns_provider_id=provider_row.id, status='pending',
                                created_at=utc_now() - timedelta(days=8),
                                expires_at=utc_now() - timedelta(days=1))
        stale.set_challenges_dict({domain: {'dns_txt_name': name, 'dns_txt_value': VALUE_A}})
        db.session.add(stale)
        db.session.commit()
        order_id, provider_id = stale.id, provider_row.id
        provider = Active24DnsProvider({'api_key': 'synthetic', 'api_secret': 'synthetic'})
        monkeypatch.setattr(client_module, 'saved_credentials', lambda *_: {})
        monkeypatch.setattr(client_module, 'create_provider', lambda *_: provider)
        _transport(provider, monkeypatch, mode, name_a=name)
        assert order_housekeeping.purge_stale_pending_orders() >= 1
        db.session.remove()
        assert db.session.get(AcmeClientOrder, order_id) is None
        row = AuditLog.query.filter_by(action='acme_order_cancel', resource_id=str(order_id)).one()
        reason = f'DNS cleanup refused for {name}'
        if code is not None:
            reason += f': ACTIVE24 {code}'
        assert reason in row.details and MARKER not in row.details
        assert f'Removed ACME order {order_id}' in row.details
        assert reason in [r.getMessage() for r in caplog.records if r.name == client_module.logger.name]
        assert all(MARKER not in r.getMessage() for r in caplog.records
                   if r.name in (client_module.logger.name, order_housekeeping.logger.name))
        db.session.delete(db.session.get(DnsProvider, provider_id))
        db.session.commit()


def test_active24_mixed_reasons_keep_skip_and_stop_remain_ordered(monkeypatch, caplog):
    from contextlib import contextmanager

    provider = Active24DnsProvider({'api_key': 'synthetic', 'api_secret': 'synthetic'})
    _wire(monkeypatch, provider)
    calls = []

    def delete(domain, record_name, record_value):
        calls.append((domain, record_name, record_value))
        if record_name == A:
            return False, 'ACTIVE24 API timeout'
        if record_name == B:
            return False, 'Invalid ACTIVE24 credentials'
        return True, 'TXT record deleted'

    @contextmanager
    def lock(name, *, required=False):
        assert required
        if name == '_acme-challenge.e.example.cz':
            raise PermissionError(MARKER)
        yield

    monkeypatch.setattr(provider, 'delete_txt_record', delete)
    monkeypatch.setattr(client_module, 'txt_record_lock', lock)
    monkeypatch.setattr(client_module, 'keep_for_another_order',
                        lambda _provider, name, _id: name == '_acme-challenge.c.example.cz')
    item = _order()
    item.challenges_dict['*.a.example.cz'] = {'dns_txt_name': A.upper() + '.',
                                               'dns_txt_value': VALUE_A}
    item.challenges_dict['c.example.cz'] = {'dns_txt_name': '_acme-challenge.c.example.cz',
                                            'dns_txt_value': 'synthetic-c'}
    item.challenges_dict['d.example.cz'] = {'dns_txt_name': '_acme-challenge.d.example.cz'}
    item.challenges_dict['g.example.cz'] = {'dns_txt_name': '_acme-challenge.g.example.cz',
                                            'dns_txt_value': 'synthetic-g'}
    item.challenges_dict['e.example.cz'] = {'dns_txt_name': '_acme-challenge.e.example.cz',
                                            'dns_txt_value': 'synthetic-e'}
    item.challenges_dict['f.example.cz'] = {'dns_txt_name': '_acme-challenge.f.example.cz',
                                            'dns_txt_value': 'synthetic-f'}
    ok, detail = AcmeClientService.cleanup_dns_challenge(item)
    assert (ok, detail) == (False,
        f'DNS cleanup refused for {A}: ACTIVE24 API_TIMEOUT; '
        f'DNS cleanup refused for {B}: ACTIVE24 AUTH_FAILED; '
        'DNS cleanup stopped: TXT lock or order sharing check failed; '
        'DNS cleanup summary: 1 processed, 1 left for another order, '
        '1 without TXT value, 3 failed')
    assert calls == [('a.example.cz', A, VALUE_A), ('b.example.cz', B, VALUE_B),
                     ('g.example.cz', '_acme-challenge.g.example.cz', 'synthetic-g')]
    client_logs = [r.getMessage() for r in caplog.records if r.name == client_module.logger.name]
    assert f'DNS cleanup refused for {A}: ACTIVE24 API_TIMEOUT' in client_logs
    assert f'DNS cleanup refused for {B}: ACTIVE24 AUTH_FAILED' in client_logs
    assert MARKER not in detail and all(MARKER not in line for line in client_logs)


def test_active24_single_refusal_has_category_without_summary(monkeypatch, caplog):
    provider = Active24DnsProvider({'api_key': 'synthetic', 'api_secret': 'synthetic'})
    _wire(monkeypatch, provider)
    monkeypatch.setattr(provider, 'delete_txt_record',
                        lambda **_: (False, 'ACTIVE24 API rate limit reached'))
    item = _order()
    item.challenges_dict.pop('b.example.cz')
    ok, detail = AcmeClientService.cleanup_dns_challenge(item)
    reason = f'DNS cleanup refused for {A}: ACTIVE24 RATE_LIMITED'
    assert (ok, detail) == (False, reason)
    assert [r.getMessage() for r in caplog.records if r.name == client_module.logger.name] == [reason]


def test_active24_mixed_cleanup_is_persisted_without_provider_details(app, monkeypatch, caplog):
    """KEEP, SKIP, aliases and a later lock failure retain ordered reasons in committed audit."""
    from contextlib import contextmanager

    with app.app_context():
        suffix = uuid.uuid4().hex[:8]
        provider_row = DnsProvider(name=f'g08-mixed-{suffix}', provider_type='active24', credentials='{}')
        db.session.add(provider_row)
        db.session.flush()
        stale = AcmeClientOrder(domains=json.dumps(['a.example.cz']), challenge_type='dns-01',
                                dns_provider_id=provider_row.id, status='pending',
                                created_at=utc_now() - timedelta(days=8),
                                expires_at=utc_now() - timedelta(days=1))
        stale.set_challenges_dict({
            'a.example.cz': {'dns_txt_name': A, 'dns_txt_value': VALUE_A},
            '*.a.example.cz': {'dns_txt_name': A.upper() + '.', 'dns_txt_value': VALUE_A},
            'b.example.cz': {'dns_txt_name': B, 'dns_txt_value': VALUE_B},
            'c.example.cz': {'dns_txt_name': '_acme-challenge.c.example.cz', 'dns_txt_value': 'synthetic-c'},
            'd.example.cz': {'dns_txt_name': '_acme-challenge.d.example.cz'},
            'g.example.cz': {'dns_txt_name': '_acme-challenge.g.example.cz', 'dns_txt_value': 'synthetic-g'},
            'e.example.cz': {'dns_txt_name': '_acme-challenge.e.example.cz', 'dns_txt_value': 'synthetic-e'},
            'f.example.cz': {'dns_txt_name': '_acme-challenge.f.example.cz', 'dns_txt_value': 'synthetic-f'},
        })
        db.session.add(stale)
        db.session.commit()
        order_id, provider_id = stale.id, provider_row.id
        provider = Active24DnsProvider({'api_key': 'synthetic', 'api_secret': 'synthetic'})
        calls = []

        def delete(domain, record_name, record_value):
            calls.append((domain, record_name, record_value))
            if record_name == A:
                return False, 'ACTIVE24 API timeout'
            if record_name == B:
                return False, 'ACTIVE24 API rate limit reached'
            return True, 'TXT record deleted'

        @contextmanager
        def lock(name, *, required=False):
            assert required
            if name == '_acme-challenge.e.example.cz':
                raise PermissionError(MARKER)
            yield

        monkeypatch.setattr(provider, 'delete_txt_record', delete)
        monkeypatch.setattr(client_module, 'saved_credentials', lambda *_: {})
        monkeypatch.setattr(client_module, 'create_provider', lambda *_: provider)
        monkeypatch.setattr(client_module, 'txt_record_lock', lock)
        monkeypatch.setattr(client_module, 'keep_for_another_order',
                            lambda _provider, name, _id: name == '_acme-challenge.c.example.cz')
        assert order_housekeeping.purge_stale_pending_orders() >= 1
        db.session.remove()
        assert db.session.get(AcmeClientOrder, order_id) is None
        audit = AuditLog.query.filter_by(action='acme_order_cancel', resource_id=str(order_id)).one()
        expected = [f'DNS cleanup refused for {A}: ACTIVE24 API_TIMEOUT',
                    f'DNS cleanup refused for {B}: ACTIVE24 RATE_LIMITED',
                    'DNS cleanup stopped: TXT lock or order sharing check failed',
                    'DNS cleanup summary: 1 processed, 1 left for another order, 1 without TXT value, 3 failed']
        positions = [audit.details.index(part) for part in expected]
        assert positions == sorted(positions) and len(positions) == len(set(positions))
        assert calls == [('a.example.cz', A, VALUE_A), ('b.example.cz', B, VALUE_B),
                         ('g.example.cz', '_acme-challenge.g.example.cz', 'synthetic-g')]
        assert all(MARKER not in record.getMessage() for record in caplog.records
                   if record.name.startswith('services.acme'))
        assert MARKER not in audit.details and VALUE_A not in audit.details and VALUE_B not in audit.details
        db.session.delete(db.session.get(DnsProvider, provider_id))
        db.session.commit()
