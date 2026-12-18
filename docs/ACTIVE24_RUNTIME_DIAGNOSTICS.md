# Read-only production exposure check

Run this from a trusted checkout on the Docker host. Replace the container name
with the existing UCM container; do not recreate or restart it:

```sh
docker exec -i --user 0 EXISTING_UCM_CONTAINER /usr/local/bin/python -B - < scripts/active24-runtime-diagnostics.py
```

Root is used only to read administrator-owned hooks with `O_NOATIME`; the script
refuses symlinks and does not fall back to reads that could update file timestamps.
It does not execute hooks, install tools, import the application, open a database,
make network requests or change files. Python bytecode writing is disabled.
Output contains counts and booleans, never hook names/content, command arguments,
credentials, environment dumps, database URLs, keys or shell history. Keep the
output internal. Run only the reviewed script; Docker access itself is privileged.

Complete these read-only checks in the existing administration UI or database
console. Do not reveal provider credentials or save changes:

1. Count configured DNS providers of type `custom_command` and the ACME client
   orders referencing them. Installed hooks alone do not prove configured use.
   If using an existing database console, execute only these aggregate SELECTs
   in a read-only transaction; do not copy credentials into diagnostic commands:

   ```sql
   SELECT COUNT(*) FROM dns_providers WHERE provider_type = 'custom_command';
   SELECT COUNT(*) FROM acme_client_orders o JOIN dns_providers p
     ON p.id = o.dns_provider_id WHERE p.provider_type = 'custom_command';
   ```

2. The owner privately inspects referenced hooks and their wrappers for native SSH,
   curl SFTP/SCP, `--proto-default`, Negotiate/service-name reuse, global pip or
   ensurepip. Report only yes/no/unknown per capability. Never run a hook as a test.
3. Confirm whether administrators run native SSH/curl/pip manually or through
   external jobs. A process snapshot cannot establish historical non-use, and
   text matching can miss indirection or match comments. Python `pip` processes
   may appear as `python`; absence of a process name is not proof of non-use.
4. Check whether runtime package installation was intentionally enabled. The
   script reports only whether `UCM_ALLOW_RUNTIME_PIP` matches the application opt-in values
   (`1`, `true`, `yes`, after trimming whitespace); authorization
   and the application's actual configuration must still be checked by the owner.

ACTIVE24 DNS uses Python requests; Local ACME namespace changes do not introduce
native SSH/curl execution. Built-in SSH deployment uses Paramiko, and KRL creation
uses local ssh-keygen. Custom hooks are a separate upstream facility: installed
root-owned executable hooks may be invoked by configured ACME orders. Record actual use separately for each installation after the owner completes
the checks above; the diagnostic alone cannot establish that a path is unreachable.

Record the image revision, date, aggregate results and remaining unknowns internally.
Do not treat low exposure as a repaired vulnerability or a passing security gate.
Production publication remains disabled; no exception is introduced by this procedure.

## Scope of owner confirmation

Keep dated owner statements and diagnostic observations in the private risk
register, together with the installation identity and observed image identity.
Distinguish a reported result from an independently executed diagnostic. Do not
infer unrelated tool usage from a statement about SSH scripts or Python package
installation. Reconfirm after changes to the image, provider, hooks, tools, runtime
permissions or network exposure.

Installation-specific non-use can support that installation's exposure assessment.
It does not describe recipients of a publicly distributed image and must not be
used as a global scanner correction or release exception. The original vulnerable
component and raw scanner finding remain recorded. Owner confirmation of an
operational fact is not approval of a vulnerability exception or publication.
