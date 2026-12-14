"""Read an OCI archive without extracting it; Docker IDs are not config digests.

This is an integrity check, not a signature or release authorization mechanism.
Only one linux/amd64 runtime is accepted. Attestation manifests stay in the archive.
"""
import hashlib
import json
import re
import tarfile

DIGEST = re.compile(r'sha256:[0-9a-f]{64}\Z')


def archive_identity(path):
    with tarfile.open(path, 'r:*') as archive:
        members = {}
        for member in archive:
            if member.name in members or member.issym() or member.islnk():
                raise ValueError('duplicate or linked archive member')
            if member.name.startswith('/') or '..' in member.name.split('/'):
                raise ValueError('unsafe archive member')
            if not (member.isfile() or member.isdir()):
                raise ValueError('unsupported archive member')
            members[member.name] = member

        def read(name, limit=4 * 1024 * 1024):
            member = members.get(name)
            if not member or not member.isfile() or member.size > limit:
                raise ValueError('missing or oversized OCI metadata: ' + name)
            return archive.extractfile(member).read()

        checked = {}

        def blob(descriptor, metadata=True):
            digest = descriptor.get('digest', '')
            size = descriptor.get('size')
            if not DIGEST.fullmatch(digest) or type(size) is not int or size < 0:
                raise ValueError('invalid OCI descriptor')
            name = 'blobs/sha256/' + digest[7:]
            member = members.get(name)
            if not member or not member.isfile() or member.size != size:
                raise ValueError('missing blob or descriptor size mismatch')
            if digest not in checked:
                h = hashlib.sha256()
                with archive.extractfile(member) as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                        h.update(chunk)
                if 'sha256:' + h.hexdigest() != digest:
                    raise ValueError('OCI blob digest mismatch')
                checked[digest] = True
            return json.loads(read(name)) if metadata else None

        if json.loads(read('oci-layout')) != {'imageLayoutVersion': '1.0.0'}:
            raise ValueError('unsupported OCI layout (legacy Docker archives are not release inputs)')
        root = json.loads(read('index.json'))
        runtimes, indexes, seen, attestations = [], [], set(), []

        def visit(descriptor, depth=0):
            if depth > 3 or descriptor.get('digest') in seen:
                raise ValueError('ambiguous or cyclic OCI descriptor graph')
            seen.add(descriptor.get('digest'))
            node = blob(descriptor)
            if node.get('schemaVersion') != 2:
                raise ValueError('unsupported manifest schema')
            if 'manifests' in node:
                indexes.append(descriptor['digest'])
                for child in node['manifests']:
                    visit(child, depth + 1)
                return
            config = blob(node['config'])
            for layer in node['layers']:
                blob(layer, metadata=False)
            platform = (config.get('os'), config.get('architecture'))
            stated = descriptor.get('platform', {})
            if (stated.get('os'), stated.get('architecture')) == ('unknown', 'unknown'):
                annotations = descriptor.get('annotations', {})
                if (platform not in {('unknown', 'unknown'), (None, None)}
                        or annotations.get('vnd.docker.reference.type') != 'attestation-manifest'
                        or not all(layer.get('mediaType') == 'application/vnd.in-toto+json' for layer in node['layers'])):
                    raise ValueError('unknown platform is not an attestation')
                attestations.append(annotations.get('vnd.docker.reference.digest'))
                return
            if platform != ('linux', 'amd64'):
                raise ValueError('release requires only linux/amd64')
            if stated and (stated.get('os'), stated.get('architecture')) != platform:
                raise ValueError('descriptor/config platform mismatch')
            rootfs = config.get('rootfs', {})
            diff_ids = rootfs.get('diff_ids', [])
            if rootfs.get('type') != 'layers' or len(diff_ids) != len(node['layers']):
                raise ValueError('invalid rootfs layer list')
            if not all(DIGEST.fullmatch(d) for d in diff_ids):
                raise ValueError('invalid rootfs diff ID')
            runtimes.append(dict(manifest_digest=descriptor['digest'],
                                 config_digest=node['config']['digest'],
                                 rootfs_diff_ids=diff_ids,
                                 labels=config.get('config', {}).get('Labels', {})))

        if root.get('schemaVersion') != 2 or len(root.get('manifests', [])) != 1:
            raise ValueError('archive must identify exactly one image')
        visit(root['manifests'][0])
        if len(runtimes) != 1:
            raise ValueError('archive must identify exactly one runtime')
        if any(ref != runtimes[0]['manifest_digest'] for ref in attestations):
            raise ValueError('attestation references a different runtime')
        return {**runtimes[0], 'root_digest': root['manifests'][0]['digest'],
                'index_digests': indexes, 'platform': 'linux/amd64'}


def verify_loaded_image(image, identity, sha, version, source):
    """Accept daemon-specific IDs only when they belong to the verified graph."""
    ids = {identity['config_digest'], identity['manifest_digest'], *identity['index_digests']}
    expected_labels = {'org.opencontainers.image.revision': sha,
                       'org.opencontainers.image.version': version,
                       'org.opencontainers.image.source': source}
    if image.get('Id') not in ids or (image.get('Os'), image.get('Architecture')) != ('linux', 'amd64'):
        raise ValueError('loaded image identity/platform mismatch')
    if image.get('RootFS', {}).get('Layers') != identity['rootfs_diff_ids']:
        raise ValueError('loaded image rootfs differs from archive')
    for key, value in expected_labels.items():
        if image.get('Config', {}).get('Labels', {}).get(key) != value or identity['labels'].get(key) != value:
            raise ValueError('loaded image/archive OCI labels mismatch')
