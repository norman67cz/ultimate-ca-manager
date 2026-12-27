"""In HA the per-name DNS TXT lock is a PostgreSQL advisory lock, shared by every node.

Another node is a second PostgreSQL session holding the name's key: a flock on
this node's DATA_DIR would never see it.
"""
import os
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine, text

from models import db
from services.acme import dns_txt_lock
from services.acme.dns_txt_lock import txt_record_lock
from tests.own_thread import on_this_thread

_PG_URL = os.environ.get('UCM_TEST_PG_URL')
NAME = '_acme-challenge.example.com'


@pytest.fixture
def ha(monkeypatch):
    from utils import ha as ha_mod
    monkeypatch.setattr(ha_mod, 'ha_enabled', lambda: True)


@pytest.fixture
def on_postgresql(app):
    """db.engine bound to the PostgreSQL bench; the lock needs no schema."""
    if not _PG_URL:
        pytest.skip('UCM_TEST_PG_URL not set')
    engine = create_engine(_PG_URL, pool_pre_ping=True)
    engines = db._app_engines[app]
    original = engines[None]
    with app.app_context():
        engines[None] = engine
        db.session.remove()
        try:
            yield engine
        finally:
            engines[None] = original
            db.session.remove()
            engine.dispose()


@pytest.fixture
def other_node(on_postgresql):
    conn = on_postgresql.connect().execution_options(isolation_level='AUTOCOMMIT')
    try:
        yield conn
    finally:
        conn.close()


def _enter_in_thread(app, name, entered, release):
    def run():
        with app.app_context(), txt_record_lock(name):
            entered.set()
            release.wait(10)
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


@pytest.mark.postgres
def test_a_name_held_by_another_node_waits_for_it(app, ha, other_node):
    key = dns_txt_lock.advisory_key(NAME)
    other_node.execute(text('SELECT pg_advisory_lock(:k)'), {'k': key})
    entered, release = threading.Event(), threading.Event()
    thread = _enter_in_thread(app, NAME, entered, release)
    try:
        assert not entered.wait(0.5), 'entered while another node held the name'
        other_node.execute(text('SELECT pg_advisory_unlock(:k)'), {'k': key})
        assert entered.wait(5), 'never entered once the other node released the name'
        # Now this node holds it: the other node cannot take it
        assert other_node.execute(text('SELECT pg_try_advisory_lock(:k)'), {'k': key}).scalar() is False
    finally:
        release.set()
        thread.join(5)
    assert other_node.execute(text('SELECT pg_try_advisory_lock(:k)'), {'k': key}).scalar() is True
    other_node.execute(text('SELECT pg_advisory_unlock(:k)'), {'k': key})


@pytest.mark.postgres
def test_the_key_is_the_name_whatever_its_case(app, ha, other_node):
    assert dns_txt_lock.advisory_key(NAME.upper()) == dns_txt_lock.advisory_key(NAME)
    assert dns_txt_lock.advisory_key('_acme-challenge.other.example') != dns_txt_lock.advisory_key(NAME)


@pytest.mark.postgres
def test_another_name_is_not_held_up(app, ha, other_node):
    key = dns_txt_lock.advisory_key(NAME)
    other_node.execute(text('SELECT pg_advisory_lock(:k)'), {'k': key})
    entered, release = threading.Event(), threading.Event()
    thread = _enter_in_thread(app, '_acme-challenge.other.example', entered, release)
    try:
        assert entered.wait(5)
    finally:
        release.set()
        thread.join(5)
        other_node.execute(text('SELECT pg_advisory_unlock(:k)'), {'k': key})


@pytest.mark.postgres
def test_past_the_wait_it_goes_on_unprotected(app, ha, other_node, monkeypatch):
    monkeypatch.setattr(dns_txt_lock, 'LOCK_WAIT_SECONDS', 0.3)
    key = dns_txt_lock.advisory_key(NAME)
    other_node.execute(text('SELECT pg_advisory_lock(:k)'), {'k': key})
    try:
        started = time.monotonic()
        with txt_record_lock(NAME):
            assert time.monotonic() - started >= 0.3
    finally:
        other_node.execute(text('SELECT pg_advisory_unlock(:k)'), {'k': key})


def test_without_ha_the_lock_is_the_host_lock(app, monkeypatch):
    calls = []
    real = dns_txt_lock.process_lock
    monkeypatch.setattr(dns_txt_lock, 'process_lock', lambda *a, **k: calls.append(a[0]) or real(*a, **k))
    with app.app_context(), txt_record_lock(NAME):
        pass
    assert len(calls) == 1


def test_in_ha_on_sqlite_the_lock_is_the_host_lock(app, ha, monkeypatch):
    calls = []
    real = dns_txt_lock.process_lock
    monkeypatch.setattr(dns_txt_lock, 'process_lock', lambda *a, **k: calls.append(a[0]) or real(*a, **k))
    with app.app_context():
        if db.engine.dialect.name != 'sqlite':
            pytest.skip('the application runs on PostgreSQL in this job')
        with txt_record_lock(NAME):
            pass
    assert len(calls) == 1


def _holder(other_node, key):
    hi, lo = (key >> 32) & 0xFFFFFFFF, key & 0xFFFFFFFF
    return other_node.execute(text(
        "SELECT pid FROM pg_locks WHERE locktype = 'advisory' AND granted AND objsubid = 1"
        " AND classid::bigint = :hi AND objid::bigint = :lo"), {'hi': hi, 'lo': lo}).scalar()


@pytest.mark.postgres
def test_the_lock_session_ends_with_the_lock(app, ha, other_node):
    """Held on a session of its own, closed on the way out: no pooled session keeps the lock."""
    key = dns_txt_lock.advisory_key(NAME)
    with app.app_context(), txt_record_lock(NAME):
        pid = _holder(other_node, key)
        assert pid is not None
    alive = True
    for _ in range(50):
        alive = other_node.execute(text('SELECT count(*) FROM pg_stat_activity WHERE pid = :p'),
                                   {'p': pid}).scalar() > 0
        if not alive:
            break
        time.sleep(0.1)
    assert not alive, 'the session that held the lock outlived it'


@pytest.mark.postgres
def test_the_lock_session_has_the_server_keepalives(app, ha, on_postgresql):
    """A vanished node's lock is dropped by the server within a minute, not the kernel's two hours."""
    from sqlalchemy import event
    from sqlalchemy.engine import Engine
    ran = []

    @on_this_thread
    def seen(conn, _cursor, statement, *_args):
        ran.append((id(conn.connection.dbapi_connection), statement))
    event.listen(Engine, 'before_cursor_execute', seen)
    try:
        with app.app_context(), txt_record_lock(NAME):
            pass
    finally:
        event.remove(Engine, 'before_cursor_execute', seen)
    locking = {conn for conn, statement in ran if 'pg_try_advisory_lock' in statement}
    assert len(locking) == 1
    assert any(conn in locking and 'tcp_user_timeout' in statement for conn, statement in ran)


@pytest.mark.postgres
def test_keepalives_refused_by_the_server_still_take_the_lock(app, ha, other_node, monkeypatch, caplog):
    """As for the leader lock: missing keepalives are a warning, never a failed publication."""
    from services import scheduler_leader
    monkeypatch.setattr(scheduler_leader, '_SERVER_TIMEOUTS_SQL', text('SELECT ucm_no_such_function()'))
    with caplog.at_level('WARNING', logger=dns_txt_lock.__name__), app.app_context(), \
            txt_record_lock(NAME):
        assert _holder(other_node, dns_txt_lock.advisory_key(NAME)) is not None
    assert any('keepalives' in record.getMessage() for record in caplog.records)


def _client_order(*domains):
    return SimpleNamespace(
        challenge_type='dns-01', dns_provider_id=7, id=9,
        challenges_dict={domain: {
            'dns_txt_name': f'_acme-challenge.{domain}', 'dns_txt_value': f'value-{domain}',
        } for domain in domains},
    )


def _client_provider(monkeypatch, provider):
    from services.acme import acme_client_service as module
    monkeypatch.setattr(module.db.session, 'get', lambda *_: SimpleNamespace(provider_type='cloudflare'))
    monkeypatch.setattr(module, 'saved_credentials', lambda *_: {})
    monkeypatch.setattr(module, 'create_provider', lambda *_: provider)
    sharing = Mock(return_value=False)
    monkeypatch.setattr(module, 'keep_for_another_order', sharing)
    return sharing


@pytest.mark.postgres
def test_client_cleanup_stops_on_held_ha_lock_and_preserves_prior_failure(app, ha, other_node, monkeypatch):
    from services.acme.acme_client_service import AcmeClientService
    provider = Mock(SINGLE_TXT_VALUE=False)
    provider.single_value_key.side_effect = lambda name: name.lower().rstrip('.')
    provider.delete_txt_record.return_value = False, 'synthetic refusal'
    sharing = _client_provider(monkeypatch, provider)
    monkeypatch.setattr(dns_txt_lock, 'LOCK_WAIT_SECONDS', 0.2)
    blocked = '_acme-challenge.b.invalid'
    key = dns_txt_lock.advisory_key(blocked)
    other_node.execute(text('SELECT pg_advisory_lock(:k)'), {'k': key})
    try:
        with app.app_context():
            started = time.monotonic()
            ok, detail = AcmeClientService.cleanup_dns_challenge(
                _client_order('a.invalid', 'b.invalid', 'c.invalid'))
            assert time.monotonic() - started >= 0.2
        assert not ok and 'a.invalid' in detail and 'DNS cleanup stopped' in detail
        assert '0 processed, 0 left for another order, 0 without TXT value, 2 failed' in detail
        assert [c.kwargs['domain'] for c in provider.delete_txt_record.call_args_list] == ['a.invalid']
        assert [c.args[1] for c in sharing.call_args_list] == ['_acme-challenge.a.invalid']
        assert _holder(other_node, dns_txt_lock.advisory_key('_acme-challenge.a.invalid')) is None
    finally:
        other_node.execute(text('SELECT pg_advisory_unlock(:k)'), {'k': key})
    with app.app_context(), txt_record_lock(blocked, required=True):
        assert _holder(other_node, key) is not None


@pytest.mark.postgres
def test_client_cleanup_waits_for_ha_lock_then_releases_after_provider_error(app, ha, on_postgresql,
                                                                             other_node, monkeypatch):
    from services.acme.acme_client_service import AcmeClientService
    provider = Mock(SINGLE_TXT_VALUE=False)
    provider.single_value_key.side_effect = lambda name: name.lower().rstrip('.')
    provider.delete_txt_record.side_effect = RuntimeError('private provider exception')
    _client_provider(monkeypatch, provider)
    monkeypatch.setattr(dns_txt_lock, 'LOCK_WAIT_SECONDS', 3)
    name = '_acme-challenge.a.invalid'
    key = dns_txt_lock.advisory_key(name)
    ready = threading.Event()
    released = threading.Event()

    def holder():
        with on_postgresql.connect().execution_options(isolation_level='AUTOCOMMIT') as conn:
            conn.execute(text('SELECT pg_advisory_lock(:k)'), {'k': key})
            ready.set()
            time.sleep(0.35)
            conn.execute(text('SELECT pg_advisory_unlock(:k)'), {'k': key})
            released.set()

    thread = threading.Thread(target=holder, daemon=True)
    thread.start()
    assert ready.wait(5)
    try:
        with app.app_context():
            started = time.monotonic()
            ok, detail = AcmeClientService.cleanup_dns_challenge(_client_order('a.invalid'))
            assert time.monotonic() - started >= 0.3
        assert released.wait(5) and not ok and detail == 'DNS cleanup failed for ' + name
        provider.delete_txt_record.assert_called_once()
        assert other_node.execute(text('SELECT pg_try_advisory_lock(:k)'), {'k': key}).scalar() is True
        other_node.execute(text('SELECT pg_advisory_unlock(:k)'), {'k': key})
    finally:
        thread.join(5)


@pytest.mark.postgres
@pytest.mark.parametrize('provider_raises', [False, True])
def test_client_holds_new_ha_lock_during_provider_call(app, ha, on_postgresql, other_node,
                                                       monkeypatch, provider_raises):
    """Observe the new holder from another session while the provider call is paused."""
    from services.acme.acme_client_service import AcmeClientService

    provider = Mock(SINGLE_TXT_VALUE=False)
    provider.single_value_key.side_effect = lambda name: name.lower().rstrip('.')
    _client_provider(monkeypatch, provider)
    name = '_acme-challenge.a.invalid'
    key = dns_txt_lock.advisory_key(name)
    first_holder_ready = threading.Event()
    release_first = threading.Event()
    provider_entered = threading.Event()
    resume_provider = threading.Event()
    result = []
    observations = []

    def first_holder():
        with on_postgresql.connect().execution_options(isolation_level='AUTOCOMMIT') as conn:
            conn.execute(text('SELECT pg_advisory_lock(:k)'), {'k': key})
            first_holder_ready.set()
            assert release_first.wait(5)
            conn.execute(text('SELECT pg_advisory_unlock(:k)'), {'k': key})

    def delete(**_kwargs):
        provider_entered.set()
        assert resume_provider.wait(5)
        if provider_raises:
            raise RuntimeError('synthetic provider failure')
        return True, 'deleted'

    provider.delete_txt_record.side_effect = delete

    def cleanup():
        with app.app_context():
            result.append(AcmeClientService.cleanup_dns_challenge(_client_order('a.invalid')))

    first_thread = threading.Thread(target=first_holder, daemon=True)
    cleanup_thread = threading.Thread(target=cleanup, daemon=True)
    monkeypatch.setattr(dns_txt_lock, 'LOCK_WAIT_SECONDS', 3)
    first_thread.start()
    assert first_holder_ready.wait(5)
    original_pid = _holder(other_node, key)
    assert original_pid is not None
    cleanup_thread.start()
    try:
        assert not provider_entered.wait(0.15)
        release_first.set()
        assert provider_entered.wait(5)
        new_pid = _holder(other_node, key)
        observations.append((original_pid, new_pid,
                             other_node.execute(text('SELECT pg_try_advisory_lock(:k)'), {'k': key}).scalar()))
        assert new_pid is not None and new_pid != original_pid
        assert observations[-1][2] is False
    finally:
        release_first.set()
        resume_provider.set()
        first_thread.join(5)
        cleanup_thread.join(5)
    assert not first_thread.is_alive() and not cleanup_thread.is_alive()
    assert result and result[0][0] is not provider_raises
    provider.delete_txt_record.assert_called_once()
    assert _holder(other_node, key) is None
    assert other_node.execute(text('SELECT pg_try_advisory_lock(:k)'), {'k': key}).scalar() is True
    other_node.execute(text('SELECT pg_advisory_unlock(:k)'), {'k': key})
