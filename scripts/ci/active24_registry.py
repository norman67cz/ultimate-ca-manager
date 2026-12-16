#!/usr/bin/env python3
"""Confirm tag absence with registry evidence; Buildx's generic 404 is insufficient."""
import base64
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('Registry redirect is not absence evidence')


def request_json(url, headers):
    # Do not forward publication credentials through ambient proxies or redirects.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    request = urllib.request.Request(url, headers=headers)
    try:
        response = opener.open(request, timeout=30)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        if response.headers.get_content_type() != 'application/json':
            raise ValueError('Registry did not return JSON evidence')
        return response.status, json.loads(response.read(1024 * 1024))


def confirm_registry_absence(base, repository, tag, headers):
    # Require a readable, provisioned package. A hidden/nonexistent package, proxy
    # 404 or expired credential must never be treated as an unused release tag.
    status, data = request_json(f'{base}/v2/{repository}/tags/list?n=1', headers)
    if (status != 200 or data.get('name') != repository or not isinstance(data.get('tags'), list)
            or not data['tags'] or any(not isinstance(t, str) or not t for t in data['tags'])):
        raise ValueError('Registry package is not provisioned/readable')
    status, data = request_json(f'{base}/v2/{repository}/manifests/{tag}', {
        **headers, 'Accept': 'application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, '
        'application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json'})
    errors = data.get('errors')
    if (status != 404 or not isinstance(errors, list) or not errors
            or any(not isinstance(e, dict) or e.get('code') != 'MANIFEST_UNKNOWN' for e in errors)):
        raise ValueError('Registry did not confirm MANIFEST_UNKNOWN')


def absent(reference):
    match = re.fullmatch(r'ghcr\.io/(norman67cz/ultimate-ca-manager-active24(?:-candidates)?):([A-Za-z0-9_.-]+)', reference)
    if not match:
        raise ValueError('Unexpected publication destination')
    check = subprocess.run(['docker', 'buildx', 'imagetools', 'inspect', reference], capture_output=True, text=True)
    # Exact output observed with Buildx v0.38.1. Unknown versions/errors fail closed.
    if check.returncode != 1 or check.stdout.strip() or check.stderr.strip() != f'ERROR: {reference}: not found':
        raise ValueError('Tag exists or Buildx did not unambiguously report a missing reference')
    user, password = os.environ.get('ACTIVE24_GHCR_USER'), os.environ.get('ACTIVE24_GHCR_TOKEN')
    if not user or not password:
        raise ValueError('Missing environment-scoped registry credential')
    auth = base64.b64encode(f'{user}:{password}'.encode()).decode()
    repository, tag = match.groups()
    query = urllib.parse.urlencode({'service': 'ghcr.io', 'scope': f'repository:{repository}:pull,push'})
    status, token = request_json('https://ghcr.io/token?' + query, {'Authorization': 'Basic ' + auth})
    if status != 200 or not isinstance(token.get('token'), str) or not token['token']:
        raise ValueError('Registry authentication failed')
    confirm_registry_absence('https://ghcr.io', repository, tag, {'Authorization': 'Bearer ' + token['token']})


if __name__ == '__main__':
    try:
        absent(sys.argv[1])
    except Exception as error:
        # Never log response bodies, URLs containing credentials or bearer tokens.
        raise SystemExit('Registry absence verification failed: ' + type(error).__name__) from None
