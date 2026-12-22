# Manual YubiKey acceptance for ACTIVE24 3.10

Run the physical checks in Safari and Firefox during operational acceptance
after deployment. Automated WebAuthn regression tests remain a release
requirement. Before the production upgrade, verify an alternative
administrator sign-in method that works independently of the YubiKey.

Use the approved local 3.10 candidate on an isolated test instance with fresh
volumes and synthetic users. Use a test hostname you control and HTTPS trusted
by both browsers. Set the WebAuthn RP ID to that test hostname and open the same
HTTPS origin in both browsers. Use a test administrator and a disposable test
account with a password recovery path. Enroll the YubiKey on that account. The
test key and test account should have no dependency on a production UCM instance.

Record the candidate digest, exact source SHA, browser and OS versions, YubiKey
model, start and elapsed time, HTTP outcome and the corresponding test audit
entry. Keep any PIN and credential material out of captures. Measure delay
from the start request, including the first touch when requested. Check the
server-provided timeout in that response.

| Scenario | Safari | Firefox | Expected |
| --- | --- | --- | --- |
| Direct security-key login | Pending | Pending | Start and verify complete. The test account opens a session. |
| Direct login with PIN delayed by 15–20 seconds | Pending | Pending | Enter PIN and complete the touch within the returned timeout. Verification succeeds after the former 12-second deadline. |
| Use the YubiKey to unlock a locked session | Pending | Pending | Repeat with PIN delayed beyond 12 seconds. The existing session unlocks. |
| Password sign-in with YubiKey as the second factor | Pending | Pending | Repeat the delay beyond 12 seconds. The application opens a session only after both factors succeed. |
| Cancel, retry, then let one prompt expire | Pending | Pending | Cancellation and timeout respond appropriately and leave a new attempt possible. |

Record PASS only after each physical test. For login, unlock and 2FA, verify that
the corresponding request completes and the isolated audit log records the
expected action. If a browser cancels before PIN entry, capture the elapsed time
and browser error without collecting the assertion or PIN.
