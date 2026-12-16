"""OCI release identity tests use actual tar/blob representations, never a fake ID."""
import copy
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts/ci'))
from active24_oci import archive_identity, verify_loaded_image

SHA = 'a' * 40
SOURCE = 'https://github.com/norman67cz/ultimate-ca-manager'


def fixture_archive(directory, *, sha=SHA, version='active24-v3.8.4', attested=True, platform='amd64', mutate=None):
    files = {'oci-layout': b'{"imageLayoutVersion":"1.0.0"}'}

    def blob(value, media):
        raw = value if isinstance(value, bytes) else json.dumps(value, separators=(',', ':')).encode()
        digest = hashlib.sha256(raw).hexdigest()
        files['blobs/sha256/' + digest] = raw
        return {'digest': 'sha256:' + digest, 'size': len(raw), 'mediaType': media}

    layer = blob(b'runtime-layer', 'application/vnd.oci.image.layer.v1.tar')
    labels = {'org.opencontainers.image.revision': sha, 'org.opencontainers.image.version': version,
              'org.opencontainers.image.source': SOURCE}
    config = blob({'os': 'linux', 'architecture': platform, 'config': {'Labels': labels},
                   'rootfs': {'type': 'layers', 'diff_ids': [layer['digest']]}},
                  'application/vnd.oci.image.config.v1+json')
    manifest = blob({'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.manifest.v1+json',
                     'config': config, 'layers': [layer]}, 'application/vnd.oci.image.manifest.v1+json')
    manifest['platform'] = {'os': 'linux', 'architecture': platform}
    manifests = [manifest]
    if attested:
        attestation = blob({'schemaVersion': 2, 'config': blob({}, 'application/vnd.oci.image.config.v1+json'),
                            'layers': [blob(b'{}', 'application/vnd.in-toto+json')]},
                           'application/vnd.oci.image.manifest.v1+json')
        attestation.update(platform={'os': 'unknown', 'architecture': 'unknown'},
                           annotations={'vnd.docker.reference.type': 'attestation-manifest',
                                        'vnd.docker.reference.digest': manifest['digest']})
        manifests.append(attestation)
    index = blob({'schemaVersion': 2, 'manifests': manifests}, 'application/vnd.oci.image.index.v1+json')
    files['index.json'] = json.dumps({'schemaVersion': 2, 'manifests': [index]}).encode()
    if mutate:
        mutate(files)
    path = directory / 'image.tar'
    with tarfile.open(path, 'w') as archive:
        for name, content in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(content)
            archive.addfile(member, io.BytesIO(content))
    loaded = {'Id': index['digest'], 'Os': 'linux', 'Architecture': platform,
              'Config': {'Labels': labels}, 'RootFS': {'Layers': [layer['digest']]}}
    return loaded


@pytest.mark.parametrize('attested', [False, True])
@pytest.mark.parametrize('kind', ['index_digests', 'manifest_digest', 'config_digest'])
def test_real_archive_and_daemon_specific_ids(tmp_path, attested, kind):
    loaded = fixture_archive(tmp_path, attested=attested)
    identity = archive_identity(tmp_path / 'image.tar')
    loaded['Id'] = identity[kind][0] if kind == 'index_digests' else identity[kind]
    verify_loaded_image(loaded, identity, SHA, 'active24-v3.8.4', SOURCE)
    assert identity['manifest_digest'] != identity['config_digest'] != identity['index_digests'][0]


@pytest.mark.parametrize('field,value', [('Id', 'sha256:' + 'f' * 64), ('Architecture', 'arm64'),
                                      ('RootFS', {'Layers': ['sha256:' + 'f' * 64]}),
                                      ('Config', {'Labels': {}})])
def test_loaded_image_substitution_rejected(tmp_path, field, value):
    loaded = fixture_archive(tmp_path)
    identity = archive_identity(tmp_path / 'image.tar')
    loaded[field] = value
    with pytest.raises(ValueError):
        verify_loaded_image(loaded, identity, SHA, 'active24-v3.8.4', SOURCE)


def test_other_platform_is_not_a_release_candidate(tmp_path):
    fixture_archive(tmp_path, platform='arm64')
    with pytest.raises(ValueError):
        archive_identity(tmp_path / 'image.tar')


@pytest.mark.parametrize('damage', ['blob', 'size', 'missing', 'multiple', 'traversal', 'legacy'])
def test_archive_tampering_rejected(tmp_path, damage):
    def mutate(files):
        root = json.loads(files['index.json'])
        descriptor = root['manifests'][0]
        name = 'blobs/sha256/' + descriptor['digest'][7:]
        if damage == 'blob':
            files[name] = b'!' + files[name][1:]
        elif damage == 'size':
            descriptor['size'] += 1
        elif damage == 'missing':
            del files[name]
        elif damage == 'multiple':
            root['manifests'].append(copy.deepcopy(descriptor))
        elif damage == 'traversal':
            files['../outside'] = b'bad'
        elif damage == 'legacy':
            del files['oci-layout']
        files['index.json'] = json.dumps(root).encode()
    fixture_archive(tmp_path, mutate=mutate)
    with pytest.raises(ValueError):
        archive_identity(tmp_path / 'image.tar')


@pytest.mark.parametrize('linked', [False, True])
def test_duplicate_and_link_members_rejected(tmp_path, linked):
    fixture_archive(tmp_path)
    with tarfile.open(tmp_path / 'image.tar', 'a') as archive:
        member = tarfile.TarInfo('index.json' if not linked else 'other')
        if linked:
            member.type = tarfile.SYMTYPE
            member.linkname = 'index.json'
        archive.addfile(member)
    with pytest.raises(ValueError):
        archive_identity(tmp_path / 'image.tar')
