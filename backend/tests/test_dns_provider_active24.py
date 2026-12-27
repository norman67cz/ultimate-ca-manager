import base64
import hashlib
import hmac
from unittest.mock import Mock

import pytest
import requests

from services.acme.dns_providers.active24 import Active24DnsProvider


class Response:
    def __init__(self, status=200, data=None, content=True):
        self.status_code = status
        self._data = data
        self.content = b"x" if content else b""

    def json(self):
        if isinstance(self._data, Exception):
            raise self._data
        return self._data


@pytest.fixture
def provider():
    return Active24DnsProvider({"api_key": "identifier", "api_secret": "super-secret"})


def test_schema_and_required_credentials():
    schema = Active24DnsProvider.get_credential_schema()
    assert [(x["label"], x["type"]) for x in schema[:2]] == [("API Key", "text"), ("API Secret", "password")]
    with pytest.raises(ValueError):
        Active24DnsProvider({"api_secret": "x"})
    with pytest.raises(ValueError):
        Active24DnsProvider({"api_key": "x"})


def test_signing_uses_utc_and_path_without_query(provider):
    timestamp = 1784720000
    assert provider._canonical_string("GET", "/v2/check?ignored=true", timestamp) == "GET /v2/check 1784720000"
    headers = provider._headers("POST", "/v2/service/7/dns/record?x=1", timestamp)
    canonical = "POST /v2/service/7/dns/record 1784720000"
    signature = hmac.new(b"super-secret", canonical.encode(), hashlib.sha1).hexdigest()
    assert hmac.compare_digest(
        base64.b64decode(headers["Authorization"].split()[1]).decode(),
        f"identifier:{signature}",
    )
    assert headers["Date"] == "20260722T113320Z"


def test_longest_suffix_and_substring_protection(provider, monkeypatch):
    calls = []
    def request(method, path, payload=None, params=None):
        calls.append(path)
        if path == "/v1/user/self/service":
            return True, {"items": [{"serviceName": "domain", "name": "example.cz", "id": 7}, {"serviceName": "domain", "name": "sub.example.cz", "id": 9}]}, ""
        return False, None, "unexpected"
    monkeypatch.setattr(provider, "_request", request)
    assert provider.get_zone_for_domain("host.sub.example.cz") == "sub.example.cz"
    assert provider.get_zone_for_domain("notexample.cz") is None


def test_create_and_exact_cleanup(provider, monkeypatch):
    records = [
        {"id": 1, "type": "TXT", "name": "_acme-challenge", "content": "token-A"},
        {"id": 2, "type": "TXT", "name": "_acme-challenge", "content": "token-B"},
        {"id": 3, "type": "TXT", "name": "_acme-challenge", "content": "permanent"},
    ]
    deleted = []
    def request(method, path, payload=None, params=None):
        if path == "/v1/user/self/service":
            return True, {"items": [{"serviceName": "domain", "name": "example.cz", "id": 7}]}, ""
        if path == "/v2/service/7/dns/record" and method == "GET":
            return True, [record for record in records if record["content"] == params.get("filters[content]")], ""
        if method == "DELETE":
            deleted.append(path.rsplit("/", 1)[1])
            return True, None, ""
        return True, {}, ""
    monkeypatch.setattr(provider, "_request", request)
    assert provider.delete_txt_record("example.cz", "_acme-challenge.example.cz", "token-A")[0]
    assert deleted == ["1"]
    assert provider.delete_txt_record("example.cz", "_acme-challenge.example.cz", "missing") == (True, "TXT record is already absent")


@pytest.mark.parametrize(("reply", "error"), [
    (Response(500, {}), "ACTIVE24 API error (HTTP 500)"),
    (requests.Timeout(), "ACTIVE24 API timeout"),
    (requests.ConnectionError(), "ACTIVE24 API is unavailable"),
    (Response(200, ValueError()), "Invalid response from ACTIVE24 API"),
    (Response(200, {}), "Invalid response from ACTIVE24 API"),
    (Response(200, {"items": [{"serviceName": "domain", "name": "example.cz"}]}),
     "Invalid response from ACTIVE24 API"),
    (Response(200, {"items": []}), "No ACTIVE24 DNS zone is available for this domain"),
])
def test_cleanup_cannot_confirm_absence_without_resolving_zone(provider, reply, error):
    provider.session.request = Mock(side_effect=[reply])
    result = provider.delete_txt_record("example.cz", "_acme-challenge.example.cz", "challenge")
    assert result == (False, error)
    assert provider.session.request.call_count == 1


@pytest.mark.parametrize("body", [
    None,
    {},
    {"records": None},
    [{"type": "TXT", "name": "_acme-challenge"}],
])
def test_cleanup_rejects_incomplete_record_listing(provider, body):
    provider.session.request = Mock(side_effect=[
        Response(200, {"items": [{"serviceName": "domain", "name": "example.cz", "id": 7}]}),
        Response(200, body),
    ])
    result = provider.delete_txt_record("example.cz", "_acme-challenge.example.cz", "challenge")
    assert result == (False, "Invalid response from ACTIVE24 API")
    assert provider.session.request.call_count == 2


def test_cleanup_is_idempotent_after_a_complete_empty_listing(provider):
    provider.session.request = Mock(side_effect=[
        Response(200, {"items": [{"serviceName": "domain", "name": "example.cz", "id": 7}]}),
        Response(200, {"records": []}),
        Response(200, {"records": []}),
    ])
    for _ in range(2):
        result = provider.delete_txt_record("example.cz", "_acme-challenge.example.cz", "challenge")
        assert result == (True, "TXT record is already absent")
    assert provider.session.request.call_count == 3


@pytest.mark.parametrize("status,message", [(401, "Invalid ACTIVE24 credentials"), (403, "Invalid ACTIVE24 credentials"),
                                             (429, "ACTIVE24 API rate limit reached"), (500, "ACTIVE24 API error")])
def test_http_errors_are_safe(provider, monkeypatch, status, message):
    provider.session.request = Mock(return_value=Response(status, {}))
    ok, _, result = provider._request("GET", "/v2/check")
    assert not ok and message in result


def test_timeout_and_invalid_json(provider, monkeypatch):
    provider.session.request = Mock(side_effect=requests.Timeout())
    assert provider._request("GET", "/v2/check")[2] == "ACTIVE24 API timeout"
    provider.session.request = Mock(return_value=Response(200, ValueError()))
    assert provider._request("GET", "/v2/check")[2] == "Invalid response from ACTIVE24 API"


def test_connection(provider, monkeypatch):
    def request(method, path, payload=None, params=None):
        if path == "/v2/check":
            return True, {"verified": True}, ""
        return True, {"items": [{"serviceName": "domain", "name": "example.cz", "id": 7}]}, ""
    monkeypatch.setattr(provider, "_request", request)
    assert provider.test_connection() == (True, "Connected successfully to Active24 API")


def test_create_preserves_existing_txt_value_and_uses_active24_payload(provider, monkeypatch):
    records = [{"id": 1, "type": "TXT", "name": "_acme-challenge", "content": "value-A"}]
    requests_seen = []

    def request(method, path, payload=None, params=None):
        if path == "/v1/user/self/service":
            return True, {"items": [{"serviceName": "domain", "name": "example.cz", "id": 7}]}, ""
        if method == "GET" and path == "/v2/service/7/dns/record":
            return True, [record for record in records if record["content"] == params.get("filters[content]")], ""
        if method == "POST":
            requests_seen.append((path, payload))
            return True, None, ""
        return False, None, "unexpected"

    monkeypatch.setattr(provider, "_request", request)
    assert provider.create_txt_record(
        "example.cz", "_acme-challenge.example.cz", "value-B", ttl=300
    ) == (True, "TXT record created")
    assert records == [{"id": 1, "type": "TXT", "name": "_acme-challenge", "content": "value-A"}]
    assert requests_seen == [(
        "/v2/service/7/dns/record",
        {"type": "TXT", "name": "_acme-challenge", "content": "value-B", "ttl": 300},
    )]


def test_connection_rejects_account_without_domain_services(provider, monkeypatch):
    monkeypatch.setattr(provider, "_request", lambda *_: (True, {"items": []}, ""))
    assert provider.test_connection() == (False, "ACTIVE24 account has no available DNS zones")


@pytest.mark.active24_live
@pytest.mark.skipif(
    not all(__import__("os").environ.get(name) for name in (
        "ACTIVE24_API_KEY", "ACTIVE24_API_SECRET", "ACTIVE24_TEST_ZONE"
    )),
    reason="requires explicitly supplied Active24 test credentials and zone",
)
def test_active24_live_create_and_cleanup():
    import os
    import uuid

    zone = os.environ["ACTIVE24_TEST_ZONE"].rstrip(".")
    provider = Active24DnsProvider({
        "api_key": os.environ["ACTIVE24_API_KEY"],
        "api_secret": os.environ["ACTIVE24_API_SECRET"],
    })
    label = f"_ucm-test-{uuid.uuid4().hex[:12]}"
    record_name = f"{label}.{zone}"
    value = f"ucm-{uuid.uuid4().hex}"
    try:
        success, message = provider.create_txt_record(zone, record_name, value)
        assert success, message
        resolved, message = provider._resolve(zone)
        assert resolved is not None, message
        records, message = provider._records(resolved[1])
        assert records is not None, message
        assert any(record.get("name") == label and provider._value(record) == value for record in records)
    finally:
        provider.delete_txt_record(zone, record_name, value)


@pytest.mark.parametrize('value', [None, ''])
def test_cleanup_without_value_never_calls_api(provider, monkeypatch, value):
    request = Mock(side_effect=AssertionError('A valueless cleanup must never reach ACTIVE24'))
    monkeypatch.setattr(provider, '_request', request)
    assert not provider.delete_txt_record('example.cz', '_acme-challenge.example.cz', value)[0]
    request.assert_not_called()


def test_client_and_proxy_use_active24_value_cleanup(app, monkeypatch):
    """Use the real registry, stored credentials and new instances on cleanup."""
    import json
    from types import SimpleNamespace
    from models import db
    from models.acme_models import DnsProvider
    from services.acme.acme_client_service import AcmeClientService
    from services.acme.acme_proxy_service import AcmeProxyService
    from services.acme.dns_providers import create_provider

    records = [{'id': 1, 'type': 'TXT', 'name': '_acme-challenge', 'content': 'other-order'},
               {'id': 2, 'type': 'TXT', 'name': '_other', 'content': 'ours'}]
    next_id = 3

    def request(self, method, path, payload=None, params=None):
        nonlocal next_id
        if path == '/v1/user/self/service':
            return True, {'items': [{'serviceName': 'domain', 'name': 'example.cz', 'id': 7}]}, ''
        if method == 'GET':
            # The API ignores filters: the provider must still match name, type and value.
            return True, list(records), ''
        if method == 'POST':
            records.append(dict(payload, id=next_id))
            next_id += 1
            return True, None, ''
        if method == 'DELETE':
            records[:] = [r for r in records if r['id'] != int(path.rsplit('/', 1)[1])]
            return True, None, ''
        raise AssertionError((method, path))

    monkeypatch.setattr(Active24DnsProvider, '_request', request)
    credentials = {'api_key': 'test-key', 'api_secret': 'test-secret'}
    name = '_acme-challenge.example.cz'
    with app.app_context():
        row = DnsProvider(name='active24-integration', provider_type='active24',
                          credentials=json.dumps(credentials))
        db.session.add(row)
        db.session.commit()
        try:
            order = SimpleNamespace(challenge_type='dns-01', dns_provider_id=row.id,
                                    challenges_dict={'*.example.cz': {'dns_txt_name': name, 'dns_txt_value': 'ours'}})
            service = AcmeClientService.__new__(AcmeClientService)
            assert service.setup_dns_challenge(order)[0]
            assert service.setup_dns_challenge(order)[0]  # idempotent retry
            assert [r['content'] for r in records].count('ours') == 2  # one under each name
            assert service.cleanup_dns_challenge(order)[0]
            assert [r['id'] for r in records] == [1, 2]
            provider = create_provider('active24', credentials)
            assert provider.create_txt_record('example.cz', name, 'proxy-value')[0]
            AcmeProxyService._delete_dns_record(provider, 'example.cz', name, 'proxy-value')
            assert [r['id'] for r in records] == [1, 2]
            assert provider.create_txt_record('example.cz', name, 'ours')[0]

            def refused_delete(self, method, path, payload=None, params=None):
                if method == 'DELETE':
                    return False, None, 'ACTIVE24 API error (HTTP 503)'
                return request(self, method, path, payload, params)

            monkeypatch.setattr(Active24DnsProvider, '_request', refused_delete)
            assert service.cleanup_dns_challenge(order) == (
                False, 'DNS cleanup refused for ' + name + ': ACTIVE24 API_UNAVAILABLE')
            assert any(r['content'] == 'ours' and r['name'] == '_acme-challenge' for r in records)
        finally:
            db.session.delete(row)
            db.session.commit()


def test_create_reports_active24_field_validation(provider):
    provider.session.request = Mock(side_effect=[
        Response(data={'items': [{'serviceName': 'domain', 'name': 'example.cz', 'id': 7}]}),
        Response(data={'data': []}),
        Response(422, {'title': 'The given data was invalid.', 'violations': [
            {'propertyPath': 'name', 'errors': [{'message': 'Record name rejected.'}]},
            {'propertyPath': 'ttl', 'errors': ['TTL rejected.']},
        ]}),
    ])
    ok, message = provider.create_txt_record('example.cz', '_acme-challenge.test.example.cz', 'challenge-value')
    assert not ok
    assert message == ('ACTIVE24 API error (HTTP 422): The given data was invalid.; '
                       'name: Record name rejected.; ttl: TTL rejected.')
    assert provider.session.request.call_count == 3
    assert provider.session.request.call_args.args[0] == 'POST'
    assert provider.session.request.call_args.kwargs['json']['name'] == '_acme-challenge.test'


def test_validation_detail_redacts_secrets_and_omits_echoed_data(provider, caplog):
    token = 'private-challenge-value'
    echoed_auth = []

    def refuse(method, url, **kwargs):
        auth = kwargs['headers']['Authorization']
        echoed_auth.extend([auth, auth.partition(' ')[2]])
        return Response(422, {
            'title': f"Invalid identifier super-secret {auth} {token}\nsecond line\x1b[31m",
            'violations': [
                {'propertyPath': 'content', 'errors': [{'message': f'Rejected {token}',
                                                       'parameters': {'secret': 'omit-parameters'}}]},
                {'propertyPath': 'name', 'errors': [{'code': 'dns.record.invalid'}]},
            ],
            'data': {'password': 'omit-echoed-data'},
            'debug': 'omit-debug',
        })

    provider.session.request = Mock(side_effect=refuse)
    ok, _, message = provider._request('POST', '/v2/service/7/dns/record', {'content': token})
    assert not ok
    assert 'content: Rejected ***' in message
    assert 'name: dns.record.invalid' in message
    assert '\n' not in message and '\x1b' not in message
    assert 'ACTIVE24 API POST returned HTTP 422' in caplog.text
    assert message not in caplog.text
    for secret in ['identifier', 'super-secret', token, 'omit-echoed-data',
                   'omit-parameters', 'omit-debug', *echoed_auth]:
        assert secret not in message
        assert secret not in caplog.text


@pytest.mark.parametrize('body', [ValueError('not JSON'), None, [], {},
    {'title': {'unexpected': 'omit'}, 'violations': 'invalid'},
    {'violations': [None, {'propertyPath': [], 'errors': [None, {}, {'message': []}]}]},
])
def test_validation_detail_malformed_body_keeps_http_error(provider, body):
    provider.session.request = Mock(return_value=Response(422, body))
    assert provider._request('GET', '/v2/service/7/dns/record') == (
        False, None, 'ACTIVE24 API error (HTTP 422)')


def test_validation_detail_redacts_before_truncation(provider):
    body = {'title': 'x' * 495 + 'super-secret' + 'y' * 100}
    provider.session.request = Mock(return_value=Response(422, body))
    message = provider._request('POST', '/v2/service/7/dns/record')[2]
    detail = message.split(': ', 1)[1]
    assert detail == 'x' * 495 + '***yy…'
    assert len(detail) == provider.MAX_ERROR_BODY_CHARS + 1



def test_validation_detail_redacts_txt_value_from_list_filter(provider, caplog):
    token = 'private-filter-value'
    provider.session.request = Mock(return_value=Response(422, {
        'violations': [{'propertyPath': 'content', 'errors': [{'message': f'Invalid {token}'}]}],
    }))
    records, message = provider._records('7', '_acme-challenge', token)
    assert records is None
    assert 'content: Invalid ***' in message
    assert token not in message
    assert token not in caplog.text


def _dns_page(number, total, records, size=1):
    return {"currentPage": number, "rowsPerPage": size, "totalPages": total,
            "totalRecords": total, "data": records}


def _dns_record(identifier, value="challenge", name="_acme-challenge"):
    return {"id": identifier, "type": "TXT", "name": name, "content": value}


def _dns_service(identifier=7, name="example.cz"):
    return {"serviceName": "domain", "name": name, "id": identifier}


def _dns_calls(provider):
    return [(args[0], args[1].removeprefix(provider.base_url), kwargs['params'])
            for args, kwargs in provider.session.request.call_args_list]


@pytest.mark.parametrize('first', [0, 1])
def test_paginated_cleanup_collects_matches_before_deleting(provider, first):
    provider.session.request = Mock(side_effect=[
        Response(data={"items": [_dns_service()]}),
        Response(data=_dns_page(first, 4, [_dns_record(1, 'other')])),
        Response(data=_dns_page(first + 1, 4, [_dns_record(2)])),
        Response(data=_dns_page(first + 2, 4, [_dns_record(3, name='other')])),
        Response(data=_dns_page(first + 3, 4, [_dns_record(4)])),
        Response(status=204, content=False), Response(status=204, content=False),
    ])
    assert provider.delete_txt_record('example.cz', '_acme-challenge.example.cz', 'challenge')[0]
    calls = _dns_calls(provider)
    assert [method for method, _, _ in calls] == ['GET'] * 5 + ['DELETE'] * 2
    assert [path.rsplit('/', 1)[-1] for _, path, _ in calls[-2:]] == ['2', '4']
    filters = calls[1][2]
    assert filters == {'filters[type][0]':'TXT', 'filters[name]':'_acme-challenge', 'filters[content]':'challenge'}
    assert [params for _, _, params in calls[2:5]] == [
        dict(filters, page=n, rowsPerPage=1) for n in range(first + 1, first + 4)]


def test_paginated_create_checks_later_matching_value(provider):
    provider.session.request = Mock(side_effect=[
        Response(data={"items": [_dns_service()]}),
        Response(data=_dns_page(1, 2, [_dns_record(1, 'other')])),
        Response(data=_dns_page(2, 2, [_dns_record(2)])),
    ])
    assert provider.create_txt_record('example.cz', '_acme-challenge.example.cz', 'challenge') == (
        True, 'TXT record already exists')
    assert [method for method, _, _ in _dns_calls(provider)] == ['GET'] * 3


@pytest.mark.parametrize('second', [
    Response(status=500, data={}),
    Response(status=206, data=[]),
    Response(data=_dns_page(1, 2, [_dns_record(2)])),
    Response(data=_dns_page(3, 2, [_dns_record(2)])),
    Response(data=_dns_page(2, 3, [_dns_record(2)])),
    Response(data=_dns_page(2, 2, [_dns_record(1)])),
    Response(data=_dns_page(2, 2, [])),
])
def test_uncertain_second_page_cannot_mutate_dns(provider, second):
    provider.session.request = Mock(side_effect=[
        Response(data={"items": [_dns_service()]}),
        Response(data=_dns_page(1, 2, [_dns_record(1)])),
        second,
    ])
    assert not provider.delete_txt_record('example.cz', '_acme-challenge.example.cz', 'challenge')[0]
    assert [method for method, _, _ in _dns_calls(provider)] == ['GET'] * 3


@pytest.mark.parametrize('reply', [
    Response(status=206, data=[]),
    Response(data={'data': [], 'records': [_dns_record(1)]}),
    Response(data={'data': [], 'currentPage': 1}),
    Response(data=_dns_page(1, 101, [_dns_record(1)])),
])
def test_incomplete_listing_never_confirms_absence(provider, reply):
    provider.session.request = Mock(side_effect=[Response(data={"items": [_dns_service()]}), reply])
    assert not provider.delete_txt_record('example.cz', '_acme-challenge.example.cz', 'challenge')[0]
    assert [method for method, _, _ in _dns_calls(provider)] == ['GET'] * 2


def test_paginated_empty_listing_is_idempotent(provider):
    provider.session.request = Mock(side_effect=[
        Response(data={"items": [_dns_service()]}),
        Response(data=_dns_page(1, 0, [])),
    ])
    assert provider.delete_txt_record('example.cz', '_acme-challenge.example.cz', 'challenge') == (
        True, 'TXT record is already absent')


def test_mixed_services_select_longest_zone(provider):
    provider.session.request = Mock(return_value=Response(data={
        "items": [{"serviceName": "The Hosting"}, _dns_service(), _dns_service(8, "sub.example.cz")],
        "pager": {"page": 1, "pagesize": None, "items": 3},
    }))
    assert provider.get_zone_for_domain('host.sub.example.cz') == 'sub.example.cz'


@pytest.mark.parametrize('item', [{}, {"serviceName": "localized domain description"}])
def test_ambiguous_service_is_not_skipped(provider, item):
    provider.session.request = Mock(return_value=Response(data={"items": [_dns_service(), item]}))
    assert provider.get_zone_for_domain('host.sub.example.cz') is None
    assert not provider._zones


def test_service_page_may_hide_more_specific_zone(provider):
    first = {"items": [_dns_service()], "pager": {"page": 1, "pagesize": 1, "items": 2}}
    second = {"items": [_dns_service(8, "sub.example.cz")], "pager": {"page": 2, "pagesize": 1, "items": 2}}
    provider.session.request = Mock(side_effect=[Response(data=first), Response(data=second)])
    assert not provider.delete_txt_record('host.sub.example.cz', '_acme-challenge.host.sub.example.cz', 'challenge')[0]
    assert [method for method, _, _ in _dns_calls(provider)] == ['GET']
    assert not provider._zones


@pytest.mark.parametrize(('confirmation', 'present', 'expected'), [
    ('same', [], True),
    ('same', [_dns_record(1)], False),
    ('same', [_dns_record(2)], False),
    ('failed-records', [], False),
    ('failed-zone', [], False),
    ('changed-zone', [], False),
])
def test_delete_404_requires_fresh_complete_absence(provider, confirmation, present, expected):
    listing = Response(data={"items": [_dns_service()]})
    responses = [listing, Response(data=[_dns_record(1), _dns_record(2)]),
                 Response(status=404, data={})]
    if confirmation == 'failed-zone':
        responses.append(Response(status=404, data={}))
    elif confirmation == 'changed-zone':
        responses.append(Response(data={"items": [_dns_service(8)]}))
    else:
        responses.append(listing)
        responses.append(Response(status=500, data={}) if confirmation == 'failed-records'
                         else Response(data=present))
    provider.session.request = Mock(side_effect=responses)
    ok, _ = provider.delete_txt_record('example.cz', '_acme-challenge.example.cz', 'challenge')
    assert ok is expected
    calls = _dns_calls(provider)
    assert [method for method, _, _ in calls] == ['GET', 'GET', 'DELETE', 'GET'] + (
        [] if confirmation in ('failed-zone', 'changed-zone') else ['GET'])
    assert calls[2][1].endswith('/7/dns/record/1')
    if len(calls) == 5:
        assert calls[-1][1:] == calls[1][1:]


def test_transport_retry_then_delete_404_confirms_absence(provider):
    # Exercise the actual requests/urllib3 retry configuration through a local
    # scripted connection; the adapter exposes only the final 404 to _request.
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread

    methods = []
    replies = iter([
        (200, {"items": [_dns_service()]}), (200, [_dns_record(1)]),
        (500, {}), (404, {}), (200, {"items": [_dns_service()]}), (200, []),
    ])

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def respond(self):
            import json
            methods.append(self.command)
            status, body = next(replies)
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        do_GET = respond
        do_DELETE = respond

    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        provider.base_url = f'http://127.0.0.1:{server.server_port}'
        provider.session.trust_env = False
        try:
            assert provider.delete_txt_record('example.cz', '_acme-challenge.example.cz', 'challenge')[0]
        finally:
            server.shutdown()
            thread.join()
    assert methods == ['GET', 'GET', 'DELETE', 'DELETE', 'GET', 'GET']


@pytest.mark.parametrize('statuses,message', [
    ([429] * 3, 'ACTIVE24 API rate limit reached'),
    ([500] * 3, 'ACTIVE24 API error (HTTP 500)'),
    ([502] * 3, 'ACTIVE24 API error (HTTP 502)'),
    ([503] * 3, 'ACTIVE24 API error (HTTP 503)'),
    ([504] * 3, 'ACTIVE24 API error (HTTP 504)'),
    ([503, 200], ''),
])
def test_real_adapter_retry_status(provider, statuses, message, caplog):
    """Use the real Requests Session, HTTPAdapter and Retry with scripted loopback HTTP."""
    import json
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def do_GET(self):
            seen.append(self.path)
            status = statuses[len(seen) - 1]
            body = json.dumps({'ok': True}).encode()
            self.send_response(status)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        provider.base_url = f'http://127.0.0.1:{server.server_port}'
        provider.session.trust_env = False
        try:
            ok, payload, result = provider._request('GET', '/v2/check')
        finally:
            server.shutdown()
            thread.join()
    assert len(seen) == len(statuses) and all(path == '/v2/check' for path in seen)
    assert (ok, result) == (not message, message)
    assert payload == ({'ok': True} if not message else None)
    assert all('identifier' not in row.getMessage() for row in caplog.records)


def test_real_adapter_retry_read_timeout(provider, caplog):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from time import sleep
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def do_GET(self):
            seen.append(self.path)
            sleep(.25)
            try:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{}')
            except (BrokenPipeError, ConnectionResetError):
                pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        server.daemon_threads = True
        thread = Thread(target=server.serve_forever)
        thread.start()
        provider.base_url = f'http://127.0.0.1:{server.server_port}'
        provider.session.trust_env = False
        provider.TIMEOUT = (.2, .05)
        try:
            result = provider._request('GET', '/v2/check', params={'filters[content]': 'SYNTHETIC_TXT_VALUE'})
        finally:
            server.shutdown()
            thread.join()
    assert len(seen) == 3
    assert result == (False, None, 'ACTIVE24 API timeout')
    assert all('127.0.0.1' not in row.getMessage() and 'SYNTHETIC_TXT_VALUE' not in row.getMessage()
               for row in caplog.records)


def test_provider_warning_omits_raw_request_details(provider, monkeypatch, caplog):
    marker = 'SYNTHETIC_SECRET_DETAIL'
    monkeypatch.setattr(provider.session, 'request',
                        Mock(side_effect=requests.ConnectionError(f'https://example.invalid/?token={marker}')))
    assert provider._request('GET', '/v2/check')[2] == 'ACTIVE24 API is unavailable'
    monkeypatch.setattr(provider.session, 'request', lambda *args, **kwargs:
                        Response(422, {'title': marker}))
    assert provider._request('POST', '/v2/service/7/dns/record', {'content': marker})[0] is False
    assert all(marker not in row.getMessage() and 'token=' not in row.getMessage()
               for row in caplog.records)
