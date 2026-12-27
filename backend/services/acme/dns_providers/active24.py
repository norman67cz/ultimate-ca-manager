"""ACTIVE24 DNS provider, independently implemented from its public REST API."""
import base64
import hashlib
import hmac
import logging
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.exceptions import ReadTimeoutError
from urllib3.util.retry import Retry

from .base import BaseDnsProvider

logger = logging.getLogger(__name__)
_active24_transport = ContextVar("active24_transport", default=False)


class _SuppressActive24RetryDetails(logging.Filter):
    """urllib3 retry warnings include the request URL, including TXT filter parameters."""

    def filter(self, record):
        return not _active24_transport.get()


# The context is set only around this provider's synchronous Session request. Other
# urllib3 users keep their normal diagnostics, including in concurrent threads.
for _urllib3_logger in ("urllib3.connectionpool", "urllib3.util.retry"):
    logging.getLogger(_urllib3_logger).addFilter(_SuppressActive24RetryDetails())


class _RecordNotFound(Exception):
    """A DELETE of a known record returned HTTP 404."""


class Active24DnsProvider(BaseDnsProvider):
    PROVIDER_TYPE = "active24"
    PROVIDER_NAME = "ACTIVE24"
    PROVIDER_DESCRIPTION = "ACTIVE24 DNS API"
    REQUIRED_CREDENTIALS = ["api_key", "api_secret"]
    OPTIONAL_CREDENTIALS = ["api_base_url"]
    DEFAULT_BASE_URL = "https://rest.active24.cz"
    TIMEOUT = (5, 30)
    MAX_RECORD_PAGES = 100
    INVALID_RESPONSE = "Invalid response from ACTIVE24 API"

    def __init__(self, credentials: Dict[str, Any]):
        super().__init__(credentials)
        self.base_url = str(credentials.get("api_base_url") or self.DEFAULT_BASE_URL).rstrip("/")
        self._zones: Dict[str, Tuple[str, str]] = {}
        self.session = requests.Session()
        retry = Retry(total=2, connect=2, read=2, status=2, backoff_factor=.3,
                      allowed_methods=frozenset(("GET", "DELETE")),
                      status_forcelist=(429, 500, 502, 503, 504),
                      raise_on_status=False)
        self.session.mount("https://", HTTPAdapter(max_retries=retry))
        self.session.mount("http://", HTTPAdapter(max_retries=retry))

    @staticmethod
    def _domain(value: str) -> str:
        value = value.lower().rstrip(".")
        return (value[2:] if value.startswith("*.") else value).encode("idna").decode("ascii")

    @staticmethod
    def _canonical_string(method: str, path: str, timestamp: int) -> str:
        return f"{method.upper()} {urlsplit(path).path} {timestamp}"

    def _headers(self, method: str, path: str, timestamp: Optional[int] = None) -> Dict[str, str]:
        timestamp = int(time.time()) if timestamp is None else timestamp
        canonical = self._canonical_string(method, path, timestamp)
        sig = hmac.new(self.credentials["api_secret"].encode(), canonical.encode(), hashlib.sha1).hexdigest()
        auth = base64.b64encode(f"{self.credentials['api_key']}:{sig}".encode()).decode()
        return {"Date": datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
                "Accept": "application/json", "Content-Type": "application/json", "Authorization": f"Basic {auth}"}

    @staticmethod
    def _is_retry_read_timeout(error):
        """Inspect typed transport causes; exception text may contain the request URL or secrets."""
        pending, seen = [error], set()
        while pending:
            cause = pending.pop()
            if cause is None or id(cause) in seen:
                continue
            seen.add(id(cause))
            if isinstance(cause, (requests.Timeout, ReadTimeoutError)):
                return True
            pending.extend((getattr(cause, "reason", None),
                            getattr(cause, "__cause__", None),
                            getattr(cause, "__context__", None)))
            if isinstance(cause, BaseException):
                pending.extend(arg for arg in cause.args if isinstance(arg, BaseException))
        return False

    def _request(self, method, path, payload=None, params=None):
        try:
            headers = {**self._headers(method, path),
                       "User-Agent": "Ultimate-Certificate-Manager Active24DNSProvider"}
            token = _active24_transport.set(True)
            try:
                response = self.session.request(method, f"{self.base_url}{path}", headers=headers,
                                                json=payload, params=params, timeout=self.TIMEOUT)
            finally:
                _active24_transport.reset(token)
        except requests.Timeout:
            logger.warning("ACTIVE24 API %s timed out", method.upper())
            return False, None, "ACTIVE24 API timeout"
        except requests.RequestException as exc:
            if self._is_retry_read_timeout(exc):
                logger.warning("ACTIVE24 API %s timed out after retries", method.upper())
                return False, None, "ACTIVE24 API timeout"
            logger.warning("ACTIVE24 API %s request failed", method.upper())
            return False, None, "ACTIVE24 API is unavailable"
        if method == "DELETE" and response.status_code == 404:
            raise _RecordNotFound
        if response.status_code == 206:
            logger.warning("ACTIVE24 API %s returned incomplete HTTP 206", method.upper())
            return False, None, "Incomplete response from ACTIVE24 API (HTTP 206)"
        if response.status_code >= 400:
            logger.warning("ACTIVE24 API %s returned HTTP %s", method.upper(), response.status_code)
        if response.status_code in (401, 403):
            return False, None, "Invalid ACTIVE24 credentials"
        if response.status_code == 429:
            return False, None, "ACTIVE24 API rate limit reached"
        if response.status_code >= 400:
            message = f"ACTIVE24 API error (HTTP {response.status_code})"
            if response.status_code == 422:
                detail = self._validation_detail(response, headers, payload, params)
                if detail:
                    message += f": {detail}"
            return False, None, message
        if not response.content:
            return True, None, ""
        try:
            return True, response.json(), ""
        except ValueError:
            return False, None, "Invalid response from ACTIVE24 API"

    def _validation_detail(self, response, headers, payload, params):
        """Quote only validation messages, never the API's echoed request data.

        ACTIVE24 v2 reports a title and violations with propertyPath/errors.
        An error can be a string or an object containing a message/code.
        Keep diagnostics bounded and on one line for logs and audit events.
        """
        try:
            data = response.json()
        except ValueError:
            return ""
        if not isinstance(data, dict):
            return ""
        details = []
        if isinstance(data.get("title"), str):
            details.append(data["title"])
        violations = data.get("violations")
        fields = {"type", "name", "content", "ttl", "priority", "port", "weight", "service"}
        if isinstance(violations, list):
            for violation in violations[:5]:
                if not isinstance(violation, dict):
                    continue
                field = violation.get("propertyPath")
                if not isinstance(field, str) or field not in fields:
                    field = "record"
                errors = violation.get("errors", [])
                if not isinstance(errors, list):
                    continue
                for error in errors[:3]:
                    if isinstance(error, dict):
                        error = error.get("message") or error.get("code")
                    if isinstance(error, str):
                        details.append(f"{field}: {error}")

        detail = "; ".join(details)
        # Redact before truncating so a cut-off credential cannot leak a prefix.
        auth = headers.get("Authorization", "")
        secrets = [self.credentials.get("api_key"), self.credentials.get("api_secret"),
                   auth, auth.partition(" ")[2]]
        if isinstance(payload, dict):
            secrets.append(payload.get("content"))
        if isinstance(params, dict):
            secrets.append(params.get("filters[content]"))
        for secret in sorted((s for s in secrets if isinstance(s, str) and s), key=len, reverse=True):
            detail = detail.replace(secret, "***")
        detail = self.redact_secrets(detail)
        detail = " ".join("".join(c if c.isprintable() else " " for c in detail).split())
        if len(detail) > self.MAX_ERROR_BODY_CHARS:
            detail = detail[:self.MAX_ERROR_BODY_CHARS] + "…"
        return detail

    @staticmethod
    def _items(data):
        if isinstance(data, dict):
            yield data
            for value in data.values():
                yield from Active24DnsProvider._items(value)
        elif isinstance(data, list):
            for value in data:
                yield from Active24DnsProvider._items(value)

    def _services(self):
        """Return Active24 domain services without exposing raw API errors."""
        ok, payload, message = self._request("GET", "/v1/user/self/service")
        if not ok:
            return None, message
        if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
            return None, "Invalid response from ACTIVE24 API"
        items = payload["items"]
        # The public v1 example documents an unpaged result. It does not
        # specify request parameters or total-count semantics for a finite page.
        if "pager" in payload:
            pager = payload["pager"]
            if (not isinstance(pager, dict) or type(pager.get("page")) is not int
                    or pager["page"] != 1 or "pagesize" not in pager or pager["pagesize"] is not None
                    or type(pager.get("items")) is not int or pager["items"] != len(items)):
                return None, "Cannot verify completeness of ACTIVE24 v1 service listing"
        services = []
        zones = set()
        service_ids = set()
        for item in items:
            service_type = item.get("serviceName") if isinstance(item, dict) else None
            if service_type in ("hosting", "The Hosting"):
                continue
            if service_type != "domain":
                return None, "Cannot identify service type in ACTIVE24 v1 listing"
            name, service_id = item.get("name"), item.get("id")
            if (not isinstance(name, str) or not name.strip()
                    or type(service_id) not in (int, str) or not str(service_id).strip()):
                return None, "Invalid response from ACTIVE24 API"
            try:
                zone = self._domain(name)
            except UnicodeError:
                return None, "Invalid response from ACTIVE24 API"
            identity = str(service_id)
            if not zone or zone in zones or identity in service_ids:
                return None, self.INVALID_RESPONSE
            zones.add(zone)
            service_ids.add(identity)
            services.append((zone, identity))
        return services, ""

    def _resolve(self, domain, *, refresh=False):
        name = self._domain(domain)
        if refresh:
            self._zones.pop(name, None)
        if name in self._zones:
            return self._zones[name], ""
        services, message = self._services()
        if services is None:
            return None, message
        matches = []
        for zone, service_id in services:
            if name == zone or name.endswith("." + zone):
                matches.append((zone, service_id))
        if not matches:
            return None, "No ACTIVE24 DNS zone is available for this domain"
        result = max(matches, key=lambda item: len(item[0]))
        self._zones[name] = result
        return result, ""

    def get_zone_for_domain(self, domain):
        result, _ = self._resolve(domain)
        return result[0] if result else None

    def _records(self, service_id, record_name=None, record_value=None):
        params = {"filters[type][0]": "TXT"}
        if record_name is not None:
            params["filters[name]"] = record_name
        if record_value is not None:
            params["filters[content]"] = record_value
        path = f"/v2/service/{service_id}/dns/record"
        records, ids = [], set()
        expected = page_shape = None
        # Let the server select the first page. Its returned currentPage
        # establishes the index base for this snapshot (0 or 1).
        for _ in range(self.MAX_RECORD_PAGES):
            ok, payload, message = self._request("GET", path, params=params)
            if not ok:
                return None, message
            data, page = self._record_page(payload)
            if data is None or (expected is not None and page is None):
                return None, self.INVALID_RESPONSE
            for record in data:
                identity = self._record_id(record)
                if identity is not None:
                    if identity in ids:
                        return None, "Duplicate record ID in ACTIVE24 DNS listing"
                    ids.add(identity)
                elif page is not None:
                    return None, self.INVALID_RESPONSE
            if page is None:
                return data, ""
            current, size, pages, total = page
            if expected is None:
                if current not in (0, 1) or pages > self.MAX_RECORD_PAGES:
                    return None, "Cannot verify completeness of ACTIVE24 DNS listing"
                page_shape = size, pages, total
            elif current != expected or (size, pages, total) != page_shape:
                return None, "Inconsistent pagination in ACTIVE24 DNS listing"
            remaining = total - len(records)
            if len(data) != min(size, remaining):
                return None, "Incomplete page in ACTIVE24 DNS listing"
            records.extend(data)
            if len(records) == total:
                return records, ""
            expected = current + 1
            params = {**params, "page": expected, "rowsPerPage": size}
        return None, "Cannot verify completeness of ACTIVE24 DNS listing"

    def _record_page(self, payload):
        page = None
        data = payload
        if isinstance(payload, dict):
            lists = [payload[key] for key in ("records", "data", "items") if key in payload]
            if len(lists) != 1 or any(key in payload for key in ("pager", "pagination", "next", "nextPage")):
                return None, None
            data = lists[0]
            keys = ("currentPage", "rowsPerPage", "totalPages", "totalRecords")
            if any(key in payload for key in keys):
                page = tuple(payload.get(key) for key in keys)
                if "data" not in payload or any(type(value) is not int for value in page):
                    return None, None
                _, size, pages, total = page
                if size <= 0 or total < 0:
                    return None, None
                if pages != (total + size - 1) // size and not (total == 0 and pages == 1):
                    return None, None
        if not isinstance(data, list) or not all(
            isinstance(record, dict)
            and isinstance(record.get("type"), str) and record["type"]
            and isinstance(record.get("name"), str)
            and (record["type"] != "TXT" or isinstance(self._value(record), str))
            for record in data
        ):
            return None, None
        return data, page

    @staticmethod
    def _record_id(record):
        for key in ("id", "record_id", "recordId"):
            if key in record:
                value = record[key]
                if type(value) in (str, int) and str(value).strip():
                    return str(value)
                return None
        return None

    @staticmethod
    def _value(record):
        return record.get("content", record.get("value"))

    @classmethod
    def _matching_txt_records(cls, records, name, value=None):
        return [
            record for record in records
            if isinstance(record, dict)
            and record.get("type") == "TXT"
            and record.get("name") == name
            and (value is None or cls._value(record) == value)
        ]

    def _relative(self, record_name, zone):
        return self.get_relative_record_name(self._domain(record_name), zone).rstrip(".")

    def create_txt_record(self, domain, record_name, record_value, ttl=300):
        resolved, message = self._resolve(domain)
        if resolved is None:
            return False, message
        zone, service_id = resolved
        name = self._relative(record_name, zone)
        records, message = self._records(service_id, name, record_value)
        if records is None:
            return False, message
        if self._matching_txt_records(records, name, record_value):
            return True, "TXT record already exists"
        ok, _, message = self._request("POST", f"/v2/service/{service_id}/dns/record",
                                       {"type": "TXT", "name": name, "content": record_value, "ttl": max(300, int(ttl))})
        return (True, "TXT record created") if ok else (False, message)

    def delete_txt_record(self, domain, record_name, record_value=None):
        if not record_value:
            return False, "ACTIVE24 cleanup requires the DNS TXT challenge value"
        resolved, message = self._resolve(domain)
        if resolved is None:
            return False, message
        zone, service_id = resolved
        name = self._relative(record_name, zone)
        records, message = self._records(service_id, name, record_value)
        if records is None:
            return False, message
        matches = self._matching_txt_records(records, name, record_value)
        ids = [self._record_id(record) for record in matches]
        if None in ids:
            logger.warning("ACTIVE24 TXT record response lacks a record ID for cleanup")
            return False, self.INVALID_RESPONSE
        for record_id in ids:
            try:
                ok, _, message = self._request("DELETE", f"/v2/service/{service_id}/dns/record/{record_id}")
            except _RecordNotFound:
                return self._confirm_absence_after_delete(domain, resolved, name, record_value)
            if not ok:
                return False, message
        return True, "TXT record deleted" if matches else "TXT record is already absent"

    def _confirm_absence_after_delete(self, domain, original_zone, name, value):
        current_zone, message = self._resolve(domain, refresh=True)
        if current_zone is None:
            return False, message
        if current_zone != original_zone:
            return False, "ACTIVE24 DNS zone changed during cleanup"
        records, message = self._records(current_zone[1], name, value)
        if records is None:
            return False, message
        if self._matching_txt_records(records, name, value):
            return False, "ACTIVE24 DNS TXT value is still present after DELETE HTTP 404"
        return True, "TXT record is already absent"

    def test_connection(self):
        services, message = self._services()
        if services is None:
            return False, message
        if not services:
            return False, "ACTIVE24 account has no available DNS zones"
        return True, "Connected successfully to Active24 API"

    @classmethod
    def get_credential_schema(cls):
        return [{"name": "api_key", "label": "API Key", "type": "text", "required": True},
                {"name": "api_secret", "label": "API Secret", "type": "password", "required": True},
                {"name": "api_base_url", "label": "API base URL (advanced)", "type": "text", "required": False,
                 "default": cls.DEFAULT_BASE_URL}]
