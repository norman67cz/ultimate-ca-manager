# ACTIVE24 DNS provider

Create an **API Key** and **API Secret** in ACTIVE24 administration. In UCM add DNS provider **ACTIVE24**, enter those fields, and use Test connection. The optional API base URL is an advanced test/mock setting only.

DNS-01 and wildcard certificates are supported. The provider chooses the longest ACTIVE24-managed suffix, sends a relative TXT name, leaves pre-existing values intact, and removes only the exact ACME token after validation. Concurrent challenges therefore do not remove each other.

Errors distinguish credentials, API availability/timeout, rate limiting, server errors, invalid API response, and accounts without zones. Credentials and authorization values are never logged. No live ACTIVE24 account was available during development; perform a first DNS-01 test on a disposable zone before production.

## Diagnosing HTTP 422 during renewal

A log line `ACTIVE24 API POST /v2/service/.../dns/record returned HTTP 422`
means the API refused the create request. A `GET` failure is from listing
records before creation. Neither is a DNS propagation timeout.

The provider includes the API's validation title and field errors (for example
`name: ...` or `ttl: ...`) in the returned error and warning log. It omits echoed
request data, masks configured credentials, the Authorization header and the
submitted TXT value, and limits the detail to 500 characters plus an ellipsis.
Non-JSON or unrecognised error bodies retain the generic HTTP error.

Use the actual field error to diagnose the request; HTTP 422 alone does not
prove a duplicate TXT record or a CNAME conflict. Do not delete existing TXT
values just because renewal failed: they may belong to another active order.
