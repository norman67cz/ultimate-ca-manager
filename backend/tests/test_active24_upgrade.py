"""The fork's provider and private domain policy survive the supported 2.254 bridge."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy.orm import Session

from models.acme_models import AcmeEabCredential, DnsProvider
from services.acme.dns_providers import create_provider, saved_credentials
from tests.upgrade_2254_support import BACKENDS, make_base
from utils.encryption import encrypt_if_needed


@pytest.mark.parametrize('dialect', BACKENDS)
def test_upgrade_preserves_active24_credentials_and_private_suffix(app, dialect, tmp_path, monkeypatch):
    credentials = {'api_key': 'test-active24-key', 'api_secret': 'test-active24-secret'}
    with app.app_context():
        encrypted = encrypt_if_needed(json.dumps(credentials))
    assert 'test-active24-secret' not in encrypted
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Private root')])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(1)
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=365))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode())
    for base in make_base(dialect, tmp_path, monkeypatch, 'active24'):
        base.run("""INSERT INTO dns_providers (id, name, provider_type, credentials, enabled, created_at)
                    VALUES (1, 'ACTIVE24', 'active24', :credentials, TRUE, :now)""",
                 {'credentials': encrypted, 'now': now})
        base.run("""INSERT INTO certificate_authorities (id, refid, descr, crt)
                    VALUES (1, 'private-root', 'Private root', :crt)""", {'crt': cert})
        base.run("""INSERT INTO acme_local_domains (id, domain, issuing_ca_id, auto_approve, created_at)
                    VALUES (1, 'homeland', 1, TRUE, :now)""", {'now': now})
        base.run("""INSERT INTO acme_eab_credentials
                    (id, kid, hmac_key_b64, status, allowed_domains, created_at)
                    VALUES (1, 'private-eab', :key, 'active', :domains, :now)""",
                 {'key': encrypt_if_needed('dGVzdC1lYWIta2V5'), 'domains': '["homeland"]', 'now': now})
        assert base.upgrade()
        assert base.upgrade(), 'The migration must be safe to run again'
        assert base.run('SELECT domain, issuing_ca_id FROM acme_local_domains') == [('homeland', 1)]
        with app.app_context(), Session(base.engine) as session:
            row = session.get(DnsProvider, 1)
            assert row.provider_type == 'active24' and row.enabled
            assert saved_credentials(row) == credentials
            provider = create_provider(row.provider_type, saved_credentials(row))
            assert provider.PROVIDER_TYPE == 'active24'
            eab = session.get(AcmeEabCredential, 1)
            assert eab.allowed_domains == ['homeland']
            for value in ('pve01.homeland', 'host.lab.homeland', '*.homeland'):
                assert eab.allows_identifier({'type': 'dns', 'value': value})
            for value in ('homeland', 'evilhomeland', 'host.evilhomeland'):
                assert not eab.allows_identifier({'type': 'dns', 'value': value})
