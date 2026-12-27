"""ACTIVE24 transport diagnostics must not disclose DNS challenge values."""

import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote

import pytest
import requests

from services.acme.dns_providers.active24 import Active24DnsProvider


MARKER = 'SYNTHETIC_ACTIVE24_TXT_PLUS/='
LIBRARY_LOGGERS = ('urllib3.connectionpool', 'urllib3.util.retry')


@pytest.mark.parametrize('status', [500, 502, 504])
def test_real_adapter_retry_debug_does_not_log_txt_value(caplog, status):
    """Use a real Session, HTTPAdapter and Retry with loopback-only responses."""
    for name in (*LIBRARY_LOGGERS, 'services.acme.dns_providers.active24'):
        caplog.set_level(logging.DEBUG, logger=name)
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            calls.append(self.path)
            self.send_response(status)
            self.send_header('Content-Length', '2')
            self.end_headers()
            self.wfile.write(b'{}')

    provider = Active24DnsProvider({'api_key': 'synthetic-key', 'api_secret': 'synthetic-secret'})
    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        provider.base_url = f'http://127.0.0.1:{server.server_port}'
        provider.session.trust_env = False
        try:
            result = provider._request('GET', '/v2/check', params={'filters[content]': MARKER})
        finally:
            server.shutdown()
            thread.join()
    assert result == (False, None, f'ACTIVE24 API error (HTTP {status})')
    assert len(calls) == 3
    assert all('filters%5Bcontent%5D' in path for path in calls)
    messages = [row.getMessage() for row in caplog.records
                if row.name in (*LIBRARY_LOGGERS, 'services.acme.dns_providers.active24')]
    assert messages  # Provider keeps its safe status diagnostic.
    assert all(MARKER not in message and quote(MARKER, safe='') not in message
               and 'synthetic-key' not in message and 'synthetic-secret' not in message
               for message in messages)


def test_retry_filter_is_scoped_to_call_and_thread_even_on_exception(monkeypatch, caplog):
    for name in (*LIBRARY_LOGGERS, 'services.acme.dns_providers.active24'):
        caplog.set_level(logging.DEBUG, logger=name)
    provider = Active24DnsProvider({'api_key': 'synthetic-key', 'api_secret': 'synthetic-secret'})
    retry_log = logging.getLogger('urllib3.util.retry')
    pool_log = logging.getLogger('urllib3.connectionpool')
    retry_log.debug('outside-before')
    pool_log.debug('outside-before')

    def request(method, url, *, headers, json, params, timeout):
        retry_log.debug('inside %s', MARKER)
        pool_log.debug('inside %s', MARKER)
        worker = threading.Thread(target=lambda: (
            retry_log.debug('other-thread-visible'), pool_log.debug('other-thread-visible')))
        worker.start()
        worker.join(timeout=3)
        assert not worker.is_alive()
        raise requests.ConnectionError('synthetic transport exception ' + MARKER)

    monkeypatch.setattr(provider.session, 'request', request)
    assert provider._request('GET', '/v2/check', params={'filters[content]': MARKER}) == (
        False, None, 'ACTIVE24 API is unavailable')
    retry_log.debug('outside-after')
    pool_log.debug('outside-after')
    records = [row.getMessage() for row in caplog.records if row.name in LIBRARY_LOGGERS]
    assert records.count('outside-before') == 2
    assert records.count('other-thread-visible') == 2
    assert records.count('outside-after') == 2
    assert all(MARKER not in message for message in records)
    assert all(MARKER not in row.getMessage() for row in caplog.records)
