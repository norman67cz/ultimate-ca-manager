"""Persisted order purge and audit across SQLite and the PostgreSQL app profile."""

import json
import uuid
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import Mock

from models import db
from models.acme_models import AcmeClientOrder, DnsProvider
from models.audit_log import AuditLog
from services.acme import acme_client_service as module
from services.acme import order_housekeeping
from utils.datetime_utils import utc_now


def test_purge_keeps_prior_error_stop_reason_and_summary_in_committed_audit(app, monkeypatch):
    with app.app_context():
        suffix = uuid.uuid4().hex[:8]
        provider_row = DnsProvider(name=f'cleanup-audit-{suffix}', provider_type='duckdns', credentials='{}')
        db.session.add(provider_row)
        db.session.flush()
        names = [f'{letter}.{suffix}.invalid' for letter in 'abcd']
        stale = AcmeClientOrder(
            domains=json.dumps(names), challenge_type='dns-01', dns_provider_id=provider_row.id,
            status='pending', created_at=utc_now() - timedelta(days=8),
            expires_at=utc_now() - timedelta(days=1),
        )
        stale.set_challenges_dict({name: {
            'dns_txt_name': f'_acme-challenge.{name}', 'dns_txt_value': f'value-{name}',
        } for name in names})
        # A separate, still-live order needs B's single-value TXT target.
        shared = AcmeClientOrder(domains=json.dumps([names[1]]), challenge_type='dns-01',
                                 dns_provider_id=provider_row.id, status='pending')
        db.session.add_all((stale, shared))
        db.session.commit()
        stale_id, shared_id, provider_id = stale.id, shared.id, provider_row.id

        provider = Mock(SINGLE_TXT_VALUE=True)
        provider.PROVIDER_NAME = 'Synthetic DNS'
        provider.single_value_key.side_effect = lambda name: name.lower().rstrip('.')
        provider.delete_txt_record.return_value = False, 'synthetic refusal'
        monkeypatch.setattr(module, 'create_provider', lambda *_: provider)

        @contextmanager
        def lock(name, *, required=False):
            assert required
            if name.endswith(names[3]):
                raise RuntimeError('private lock detail')
            yield

        monkeypatch.setattr(module, 'txt_record_lock', lock)
        assert order_housekeeping.purge_stale_pending_orders() >= 1
        db.session.remove()  # Read the committed row through a new session.
        assert db.session.get(AcmeClientOrder, stale_id) is None
        assert db.session.get(AcmeClientOrder, shared_id) is not None
        entry = AuditLog.query.filter_by(action='acme_order_cancel', resource_id=str(stale_id)).one()
        assert entry.resource_name == names[0]
        assert 'DNS cleanup refused for _acme-challenge.' + names[0] in entry.details
        assert 'DNS cleanup stopped: TXT lock or order sharing check failed' in entry.details
        assert '0 processed, 1 left for another order, 0 without TXT value, 3 failed' in entry.details
        assert 'private lock detail' not in entry.details
        assert [c.kwargs['domain'] for c in provider.delete_txt_record.call_args_list] == [names[0], names[2]]

        db.session.delete(db.session.get(AcmeClientOrder, shared_id))
        db.session.delete(db.session.get(DnsProvider, provider_id))
        db.session.commit()
