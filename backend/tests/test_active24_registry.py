"""N-01: realistic registry failures and optional real Buildx/registry probe."""
from contextlib import contextmanager
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import urllib.error
import uuid

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts/ci'))
import active24_registry as registry


@contextmanager
def server(case):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            status, data, kind = 200, {}, 'application/json'
            if self.path.startswith('/v2/fixture/tags/list'):
                data = {'name': 'fixture', 'tags': ['exists']}
                if case == 'unreadable-package': status, data = 404, {'errors': [{'code': 'NAME_UNKNOWN'}]}
            elif '/manifests/' in self.path:
                status, data = 404, {'errors': [{'code': 'MANIFEST_UNKNOWN'}]}
                if case in {'unauthorized', 'forbidden', 'server-error'}:
                    status = {'unauthorized': 401, 'forbidden': 403, 'server-error': 500}[case]
                elif case == 'mixed-error': data['errors'].append({'code': 'DENIED'})
                elif case == 'empty-errors': data['errors'] = []
                elif case == 'generic-404': data = {'message': 'Not Found'}
                elif case == 'wrong-error': data = {'errors': [{'code': 'NAME_UNKNOWN'}]}
                elif case == 'html-404': kind, data = 'text/html', 'proxy: not found'
                elif case == 'malformed-json': data = 'not json'
                elif case == 'exists': status, data = 200, {'schemaVersion': 2}
                elif case == 'redirect': status = 302
                elif case == 'disconnected': self.close_connection = True; return
            self.send_response(status)
            if case == 'redirect': self.send_header('Location', '/redirected')
            self.send_header('Content-Type', kind)
            self.end_headers()
            self.wfile.write((data if isinstance(data, str) else json.dumps(data)).encode())

        do_HEAD = do_GET
    instance = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=instance.serve_forever, daemon=True); thread.start()
    try:
        yield f'http://127.0.0.1:{instance.server_port}'
    finally:
        instance.shutdown(); instance.server_close(); thread.join()


@pytest.mark.parametrize('case', ['missing', 'unauthorized', 'forbidden', 'server-error', 'mixed-error', 'empty-errors',
    'generic-404', 'wrong-error', 'html-404', 'malformed-json', 'exists', 'redirect', 'disconnected', 'unreadable-package'])
def test_real_http_registry_responses_fail_closed(case):
    with server(case) as base:
        if case == 'missing':
            registry.confirm_registry_absence(base, 'fixture', 'absent', {})
        else:
            with pytest.raises((ValueError, OSError, urllib.error.URLError)):
                registry.confirm_registry_absence(base, 'fixture', 'absent', {})


@pytest.mark.parametrize('error', [TimeoutError('timed out'), urllib.error.URLError('DNS lookup failed'),
                                 ConnectionRefusedError('connection refused')])
def test_transport_failures_are_not_absence(monkeypatch, error):
    def fail(*args): raise error
    monkeypatch.setattr(registry, 'request_json', fail)
    with pytest.raises(type(error)):
        registry.confirm_registry_absence('https://ghcr.io', 'fixture', 'absent', {})


@pytest.mark.parametrize('case', ['missing', 'exists', 'auth', 'network', 'wrong-reference', 'mixed-output',
                                 'stdout', 'wrong-exit', 'no-credential', 'token-denied'])
def test_buildx_output_and_authenticated_confirmation(monkeypatch, case):
    reference = 'ghcr.io/norman67cz/ultimate-ca-manager-active24:active24-v3.8.4'
    message = f'ERROR: {reference}: not found\n'
    if case == 'auth': message = 'ERROR: unexpected status: 401 Unauthorized'
    if case == 'network': message = 'ERROR: dial tcp: connection refused'
    if case == 'wrong-reference': message = 'ERROR: ghcr.io/elsewhere:tag: not found'
    if case == 'mixed-output': message += 'ERROR: denied\n'
    response = subprocess.CompletedProcess([], 0 if case == 'exists' else 2 if case == 'wrong-exit' else 1,
                                           'unexpected' if case == 'stdout' else '', message)
    monkeypatch.setattr(registry.subprocess, 'run', lambda *a, **k: response)
    monkeypatch.setenv('ACTIVE24_GHCR_USER', 'fixture')
    monkeypatch.setenv('ACTIVE24_GHCR_TOKEN', '' if case == 'no-credential' else 'fixture')
    calls = []
    def token(url, headers):
        calls.append(url)
        assert url.startswith('https://ghcr.io/token?')
        assert headers['Authorization'].startswith('Basic ')
        return (403, {}) if case == 'token-denied' else (200, {'token': 'fixture'})
    monkeypatch.setattr(registry, 'request_json', token)
    confirmed = []
    monkeypatch.setattr(registry, 'confirm_registry_absence', lambda *a: confirmed.append(a))
    if case == 'missing':
        registry.absent(reference)
        assert len(calls) == len(confirmed) == 1
    else:
        with pytest.raises(ValueError): registry.absent(reference)
        assert not confirmed


@pytest.mark.skipif(os.environ.get('ACTIVE24_REGISTRY_INTEGRATION') != '1', reason='explicit local Docker probe')
def test_actual_buildx_against_local_registry_and_http_failures():
    """Existing registry:2 only, loopback only, no pull or production writes."""
    name = 'ucm-n01-' + uuid.uuid4().hex[:12]
    reference = None
    subprocess.run(['docker', 'run', '--rm', '--pull=never', '-d', '--name', name,
                    '-p', '127.0.0.1::5000', 'registry:2'], check=True, capture_output=True)
    try:
        info = json.loads(subprocess.check_output(['docker', 'inspect', name]))[0]
        port = info['NetworkSettings']['Ports']['5000/tcp'][0]['HostPort']
        base = f'http://127.0.0.1:{port}'
        for _ in range(50):
            try:
                registry.request_json(base + '/v2/', {}); break
            except OSError: time.sleep(.1)
        ref = f'127.0.0.1:{port}/fixture:absent'
        def inspect(ref):
            return subprocess.run(['docker', 'buildx', 'imagetools', 'inspect', ref], capture_output=True, text=True, timeout=30)
        missing_repo = inspect(ref)
        assert missing_repo.returncode == 1 and missing_repo.stderr.strip() == f'ERROR: {ref}: not found'
        with pytest.raises(ValueError): registry.confirm_registry_absence(base, 'fixture', 'absent', {})
        reference = f'127.0.0.1:{port}/fixture:exists'
        subprocess.run(['docker', 'tag', 'registry:2', reference], check=True)
        subprocess.run(['docker', 'push', reference], check=True, capture_output=True)
        assert inspect(reference).returncode == 0
        missing_tag = inspect(ref)
        assert missing_tag.returncode == 1 and missing_tag.stderr == missing_repo.stderr
        registry.confirm_registry_absence(base, 'fixture', 'absent', {})
        with pytest.raises(ValueError): registry.confirm_registry_absence(base, 'fixture', 'exists', {})
        print(subprocess.check_output(['docker', 'buildx', 'version'], text=True).strip())
        print('Actual missing-tag response:', missing_tag.stderr.strip())
        for case in ('unauthorized', 'forbidden', 'generic-404', 'html-404', 'server-error', 'disconnected'):
            with server(case) as failing:
                check = inspect(failing.removeprefix('http://') + '/fixture:absent')
                assert check.returncode != 0
                with pytest.raises((ValueError, OSError, urllib.error.URLError)):
                    registry.confirm_registry_absence(failing, 'fixture', 'absent', {})
                print(case, check.returncode, check.stderr.strip())
    finally:
        if reference: subprocess.run(['docker', 'image', 'rm', reference], capture_output=True)
        subprocess.run(['docker', 'rm', '-fv', name], capture_output=True)
