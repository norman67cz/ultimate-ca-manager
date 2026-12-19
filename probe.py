import json, os, sys
from pathlib import Path
from datetime import datetime, timedelta, timezone
from active24_ci import execution_context, file_hash
from active24_scan import seal
ROOT = Path.cwd()

def write_scan_fixture(out, candidate):
    now = datetime.now(timezone.utc)
    version = {'Version': '0.70.0', 'VulnerabilityDB': {'Version': 2,
        'UpdatedAt': (now - timedelta(hours=2)).isoformat(), 'NextUpdate': (now + timedelta(hours=10)).isoformat(),
        'DownloadedAt': (now - timedelta(hours=1)).isoformat()}}
    (out / 'scanner-version.json').write_text(json.dumps(version))
    for name in ['image', 'frontend']:
        report = {'SchemaVersion': 2, 'Trivy': {'Version': '0.70.0'},
            'ArtifactName': candidate['image_id'] if name == 'image' else 'frontend/package-lock.json',
            'ArtifactType': 'container_image' if name == 'image' else 'filesystem',
            'Metadata': {'ImageID': candidate['image_id']},
            'Results': [{'Type': k, 'Class': 'os-pkgs' if k == 'debian' else 'lang-pkgs',
                         'Target': 'fixture', 'Packages': [{'Name': 'fixture', 'Version': '1.0'}],
                         'Vulnerabilities': []} for k in (['debian', 'python-pkg'] if name == 'image' else ['npm'])]}
        (out / (name + '-scan.json')).write_text(json.dumps(report))
        (out / (name + '-sbom.cdx.json')).write_text(json.dumps({'bomFormat': 'CycloneDX', 'components': [{'name': 'fixture'}],
            'metadata': {'component': {'name': report['ArtifactName']}}}))

    from active24_risk import BASELINE
    production = json.loads((out / 'image-scan.json').read_text())
    production.update(ArtifactName=BASELINE, Metadata={'RepoDigests': [BASELINE],
                      'ImageConfig': {'architecture': 'amd64', 'os': 'linux'}})
    (out / 'production-scan.json').write_text(json.dumps(production))
    (out / 'scan-execution.json').write_text(json.dumps(dict(baseline=BASELINE, platform='linux/amd64',
        db_before='d'*64, db_after='d'*64, started_at=(now-timedelta(minutes=2)).isoformat(),
        completed_at=(now-timedelta(minutes=1)).isoformat())))

def candidate_fixture(out):
    candidate = {'sha': 'a' * 40, 'image_id': 'sha256:' + 'b' * 64, 'archive_sha256': 'c' * 64,
                 'context': execution_context('a' * 40), 'oci': {'root_digest': 'sha256:' + 'b'*64},
                 'inputs': {'frontend/package-lock.json': file_hash(ROOT / 'frontend/package-lock.json')}}
    (out / 'candidate.json').write_text(json.dumps(candidate))
    write_scan_fixture(out, candidate)
    return candidate
out=Path(sys.argv[1]);out.mkdir()
ctx=json.loads(Path(sys.argv[2]).read_bytes())
os.environ['GITHUB_RUN_ID']=str(ctx['id'])
sha=os.environ['GITHUB_SHA']
data={'sha':sha,'image_id':'sha256:'+'b'*64,'archive_sha256':'c'*64,
      'context':execution_context(sha),'oci':{'root_digest':'sha256:'+'b'*64},
      'inputs':{'frontend/package-lock.json':file_hash(ROOT/'frontend/package-lock.json')}}
(out/'candidate.json').write_text(json.dumps(data))
write_scan_fixture(out,data)
report_path=out/'image-scan.json'
report=json.loads(report_path.read_text())
decisions=[]
now=datetime.now(timezone.utc)
for i in range(50):
    identifier=f'CVE-2099-{i:05}'
    report['Results'][0]['Vulnerabilities'].append({'VulnerabilityID':identifier,'PkgName':'fixture',
        'InstalledVersion':'1.0','Severity':'CRITICAL'})
    decisions.append(dict(finding=['image-scan.json','debian','fixture',identifier,'fixture','1.0'],
        severity='CRITICAL',fixed_version='',scope='public-image',kind='acceptance',exposure='low',
        supported_fix='none',new_finding_reviewed=True,evidence={'reference':'synthetic-only','sha256':'e'*64},
        assessed_at=now.isoformat(),expires_at=(now+timedelta(days=1)).isoformat()))
report_path.write_text(json.dumps(report))
seal(out)
bundle=dict(schema=1,context=data['context'],image_digest=data['image_id'],
    scan_sha256=file_hash(out/'security-evidence.json'),decisions=decisions,
    source_review=dict(sha=sha,upstream_high_critical_analyzed=True,active24_proven_high_critical_fixed=True,
                       no_unresolved_exploitable_findings=True,evidence_reference='synthetic-only',
                       evidence_sha256='e'*64))
from active24_approval import read_document,DOCUMENT
import hashlib
raw=json.dumps(bundle,separators=(',',':')).encode()
read_document(raw, hashlib.sha256(raw).hexdigest())
(out.parent/DOCUMENT).write_bytes(raw)
