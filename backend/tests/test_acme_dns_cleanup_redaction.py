"""Cleanup diagnostics retain the stage and target without arbitrary provider text."""

import json
import uuid
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from models import db
from models.acme_models import AcmeClientOrder, DnsProvider
from models.audit_log import AuditLog
from services.acme import acme_client_service as module
from services.acme import order_housekeeping
from services.acme.acme_client_service import AcmeClientService
from utils.datetime_utils import utc_now

MARKER = 'SYNTHETIC_PRIVATE_DETAIL_DO_NOT_PROPAGATE'
NAME = '_acme-challenge.a.invalid'


def _order():
    return SimpleNamespace(challenge_type='dns-01', dns_provider_id=7, id=9,
                           challenges_dict={'a.invalid': {'dns_txt_name': NAME,
                                                          'dns_txt_value': 'synthetic-txt'}})


def _wire(monkeypatch, provider=None, *, failure=None):
    monkeypatch.setattr(module.db.session, 'get', lambda *_: SimpleNamespace(provider_type='cloudflare', id=7))
    monkeypatch.setattr(module, 'saved_credentials', lambda *_: {})
    if failure:
        def fail(*_args):
            raise ValueError(f'{MARKER}: {failure}')
        monkeypatch.setattr(module, 'create_provider', fail)
    else:
        monkeypatch.setattr(module, 'create_provider', lambda *_: provider)
    monkeypatch.setattr(module, 'keep_for_another_order', lambda *_: False)


def _clean_logs(caplog):
    assert MARKER not in '\n'.join(record.getMessage() for record in caplog.records)


def test_single_provider_refusal_is_safe_in_return_and_log(monkeypatch, caplog):
    provider = Mock(SINGLE_TXT_VALUE=False)
    provider.delete_txt_record.return_value = False, MARKER
    _wire(monkeypatch, provider)
    ok, detail = AcmeClientService.cleanup_dns_challenge(_order())
    assert not ok and detail == f'DNS cleanup refused for {NAME}'
    assert MARKER not in detail
    _clean_logs(caplog)
    provider.delete_txt_record.assert_called_once()


def test_provider_lookup_exception_is_controlled_without_deletion(monkeypatch, caplog):
    provider = Mock(SINGLE_TXT_VALUE=False)
    def fail(*_args):
        raise RuntimeError(MARKER)
    monkeypatch.setattr(module.db.session, 'get', fail)
    ok, detail = AcmeClientService.cleanup_dns_challenge(_order())
    assert (ok, detail) == (False, 'DNS provider lookup failed')
    provider.delete_txt_record.assert_not_called()
    _clean_logs(caplog)


def test_missing_or_manual_provider_keeps_existing_result(monkeypatch):
    for value in (None, SimpleNamespace(provider_type='manual', id=7)):
        monkeypatch.setattr(module.db.session, 'get', lambda *_, value=value: value)
        assert AcmeClientService.cleanup_dns_challenge(_order()) == (True, 'Manual cleanup required')


def test_provider_initialization_error_is_safe_in_return_and_log(monkeypatch, caplog):
    _wire(monkeypatch, failure='provider construction')
    ok, detail = AcmeClientService.cleanup_dns_challenge(_order())
    assert not ok and detail == 'DNS provider initialization failed'
    _clean_logs(caplog)


def test_credential_read_error_is_distinguished_without_raw_text(monkeypatch, caplog):
    _wire(monkeypatch)
    def fail(_model):
        raise ValueError(MARKER)
    monkeypatch.setattr(module, 'saved_credentials', fail)
    ok, detail = AcmeClientService.cleanup_dns_challenge(_order())
    assert not ok and detail == 'DNS provider credentials could not be loaded'
    _clean_logs(caplog)


def test_unreadable_secret_names_provider_without_raw_exception(monkeypatch, caplog):
    from utils.encryption import SecretUnreadable

    _wire(monkeypatch)
    def fail(_model):
        raise SecretUnreadable(MARKER)
    monkeypatch.setattr(module, 'saved_credentials', fail)
    ok, detail = AcmeClientService.cleanup_dns_challenge(_order())
    assert not ok and detail == 'DNS provider 7 credentials cannot be decrypted'
    _clean_logs(caplog)


def test_delete_exception_is_safe_in_return_and_log(monkeypatch, caplog):
    provider = Mock(SINGLE_TXT_VALUE=False)
    provider.delete_txt_record.side_effect = RuntimeError(MARKER)
    _wire(monkeypatch, provider)
    ok, detail = AcmeClientService.cleanup_dns_challenge(_order())
    assert not ok and detail == f'DNS cleanup failed for {NAME}'
    _clean_logs(caplog)


def test_outer_cleanup_exception_is_safe_in_return_and_log(monkeypatch, caplog):
    provider = Mock(SINGLE_TXT_VALUE=False)
    _wire(monkeypatch, provider)
    class BrokenOrder:
        challenge_type = 'dns-01'
        dns_provider_id = 7
        @property
        def challenges_dict(self):
            raise ValueError(MARKER)
    ok, detail = AcmeClientService.cleanup_dns_challenge(BrokenOrder())
    assert not ok and detail == 'DNS cleanup failed unexpectedly'
    _clean_logs(caplog)


@pytest.mark.parametrize('failure', ['refusal', 'initialization', 'outer'])
def test_purge_commits_only_safe_cleanup_detail(app, monkeypatch, caplog, failure):
    """The actual order and audit row are read from a new SQLite/PG16 session."""
    with app.app_context():
        suffix = uuid.uuid4().hex[:8]
        provider_row = DnsProvider(name=f'redaction-{suffix}', provider_type='cloudflare', credentials='{}')
        db.session.add(provider_row)
        db.session.flush()
        domain = f'a.{suffix}.invalid'
        stale = AcmeClientOrder(domains=json.dumps([domain]), challenge_type='dns-01',
                                dns_provider_id=provider_row.id, status='pending',
                                created_at=utc_now() - timedelta(days=8),
                                expires_at=utc_now() - timedelta(days=1))
        stale.set_challenges_dict({domain: {'dns_txt_name': f'_acme-challenge.{domain}',
                                           'dns_txt_value': 'synthetic-txt'}})
        db.session.add(stale)
        db.session.commit()
        order_id, provider_id = stale.id, provider_row.id
        monkeypatch.setattr(module, 'saved_credentials', lambda *_: {})
        if failure == 'outer':
            def fail(_order):
                raise RuntimeError(MARKER)
            monkeypatch.setattr(AcmeClientService, 'cleanup_dns_challenge', fail)
            expected = 'DNS cleanup failed during ACME order removal'
        elif failure == 'initialization':
            def fail(*_args):
                raise RuntimeError(MARKER)
            monkeypatch.setattr(module, 'create_provider', fail)
            expected = 'DNS provider initialization failed'
        else:
            provider = Mock(SINGLE_TXT_VALUE=False)
            provider.delete_txt_record.return_value = False, MARKER
            monkeypatch.setattr(module, 'create_provider', lambda *_: provider)
            expected = f'DNS cleanup refused for _acme-challenge.{domain}'
        assert order_housekeeping.purge_stale_pending_orders() >= 1
        db.session.remove()
        assert db.session.get(AcmeClientOrder, order_id) is None
        row = AuditLog.query.filter_by(action='acme_order_cancel', resource_id=str(order_id)).one()
        assert expected in row.details and MARKER not in row.details
        assert f'Removed ACME order {order_id}' in row.details
        _clean_logs(caplog)
        db.session.delete(db.session.get(DnsProvider, provider_id))
        db.session.commit()


def test_combined_refusal_and_stop_keep_safe_ordered_summary(monkeypatch, caplog):
    from contextlib import contextmanager

    provider = Mock(SINGLE_TXT_VALUE=False)
    provider.delete_txt_record.return_value = False, MARKER
    _wire(monkeypatch, provider)
    monkeypatch.setattr(module, 'keep_for_another_order',
                        lambda _provider, name, _id: name.endswith('.b.invalid'))

    @contextmanager
    def lock(name, *, required=False):
        assert required
        if name.endswith('.d.invalid'):
            raise PermissionError(MARKER)
        yield

    monkeypatch.setattr(module, 'txt_record_lock', lock)
    item = _order()
    item.challenges_dict['b.invalid'] = {'dns_txt_name': '_acme-challenge.b.invalid',
                                          'dns_txt_value': 'synthetic-b'}
    item.challenges_dict['c.invalid'] = {'dns_txt_name': '_acme-challenge.c.invalid'}
    item.challenges_dict['d.invalid'] = {'dns_txt_name': '_acme-challenge.d.invalid',
                                          'dns_txt_value': 'synthetic-d'}
    item.challenges_dict['e.invalid'] = {'dns_txt_name': '_acme-challenge.e.invalid',
                                          'dns_txt_value': 'synthetic-e'}
    ok, detail = AcmeClientService.cleanup_dns_challenge(item)
    assert not ok
    assert detail == ('DNS cleanup refused for _acme-challenge.a.invalid; '
                      'DNS cleanup stopped: TXT lock or order sharing check failed; '
                      'DNS cleanup summary: 0 processed, 1 left for another order, '
                      '1 without TXT value, 2 failed')
    assert MARKER not in detail
    _clean_logs(caplog)
    provider.delete_txt_record.assert_called_once()
