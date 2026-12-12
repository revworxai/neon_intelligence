"""Surplus buyer API client for the visor: GET /v1/buyer/me and /v1/buyer/overview.

Stdlib only; the transport is injectable so tests never touch the network.
GET only. The credential is only ever sent to the allowlisted host over https.

Outcomes: 'ok' (2xx with a JSON object), 'refused' (4xx, or we declined to call),
'unreachable' (transport error, 5xx or other non-2xx, non-JSON, or a non-object).
This module does no interpretation; visor_state decides what the user is told.
Exception text is never returned, because it can embed the URL or the credential.
"""

import json
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

DEFAULT_BASE_URL = 'https://api.surplusintelligence.ai'
ALLOWED_HOSTS = {'api.surplusintelligence.ai'}
ENDPOINT_ME = '/v1/buyer/me'
ENDPOINT_OVERVIEW = '/v1/buyer/overview'
VALID_RANGES = ('7d', '30d', '90d')
DEFAULT_TIMEOUT = 15

OUTCOME_OK = 'ok'
OUTCOME_REFUSED = 'refused'
OUTCOME_UNREACHABLE = 'unreachable'


MAX_BODY_BYTES = 2_000_000


class _NoRedirect(HTTPRedirectHandler):
    """Refuse every redirect: a followed redirect would resend the Authorization header."""

    def redirect_request(self, *args, **kwargs):
        return None  # urllib then raises HTTPError with the 3xx code


_OPENER = build_opener(_NoRedirect)


def _urllib_transport(url, headers, timeout):
    request = Request(url, headers=dict(headers), method='GET')
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            return response.status, response.read(MAX_BODY_BYTES).decode('utf-8', 'replace')
    except HTTPError as err:
        return err.code, ''


def host_allowed(base_url):
    try:
        parsed = urlparse(str(base_url or ''))
    except ValueError:
        return False
    return parsed.scheme == 'https' and parsed.hostname in ALLOWED_HOSTS


def _get(api_key, path, base_url, transport, timeout):
    """Shared GET. Returns (outcome, payload); payload is None unless ok."""
    if not api_key or not isinstance(api_key, str) or not host_allowed(base_url):
        return OUTCOME_REFUSED, None
    transport = transport or _urllib_transport
    headers = {'Authorization': 'Bearer ' + api_key, 'Accept': 'application/json'}
    try:
        status, body = transport(base_url.rstrip('/') + path, headers, timeout)
        status = int(status)
    except Exception:
        return OUTCOME_UNREACHABLE, None
    if 400 <= status < 500:
        return OUTCOME_REFUSED, None
    if not 200 <= status < 300:
        return OUTCOME_UNREACHABLE, None
    try:
        payload = json.loads(body)
    except (TypeError, ValueError):
        return OUTCOME_UNREACHABLE, None
    if not isinstance(payload, dict):
        return OUTCOME_UNREACHABLE, None
    return OUTCOME_OK, payload


def fetch_me(api_key, base_url=DEFAULT_BASE_URL, transport=None, timeout=DEFAULT_TIMEOUT):
    """GET /v1/buyer/me: balance fields and lifetime stats."""
    return _get(api_key, ENDPOINT_ME, base_url, transport, timeout)


def fetch_overview(api_key, range_, base_url=DEFAULT_BASE_URL, transport=None, timeout=DEFAULT_TIMEOUT):
    """GET /v1/buyer/overview?range=<7d|30d|90d>. Other ranges are refused without a call."""
    if range_ not in VALID_RANGES:
        return OUTCOME_REFUSED, None
    return _get(api_key, ENDPOINT_OVERVIEW + '?range=' + range_, base_url, transport, timeout)
