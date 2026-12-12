"""Surplus /v1/models client: which models this key offers, and their efforts.

Stdlib only; the transport is injectable so tests never touch the network.
Surplus filters /v1/models per key, so this list is the source of truth for
compat_models and the per-model effort options. Never hard-code it.

Outcomes: 'ok' (answered with JSON), 'refused' (4xx, or we declined to call),
'unreachable' (transport error, non-2xx/5xx, or non-JSON). Exception text is
never returned, because it can embed the URL or the credential.
"""

import json
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

DEFAULT_BASE_URL = 'https://api.surplusintelligence.ai'
# A credential is only ever sent to this host, over https.
ALLOWED_HOSTS = {'api.surplusintelligence.ai'}
ENDPOINT_MODELS = '/v1/models'
DEFAULT_TIMEOUT = 15
MAX_BODY_BYTES = 2_000_000

OUTCOME_OK = 'ok'
OUTCOME_REFUSED = 'refused'
OUTCOME_UNREACHABLE = 'unreachable'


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


def parse_catalog(payload):
    """Return {model_id: {'supported_efforts': [...], 'default_effort': str|None}}."""
    if not isinstance(payload, dict):
        return {}
    catalog = {}
    for row in payload.get('data') or []:
        if not isinstance(row, dict):
            continue
        model_id = row.get('id')
        if not isinstance(model_id, str) or not model_id:
            continue
        reasoning = row.get('reasoning') if isinstance(row.get('reasoning'), dict) else {}
        efforts = [e for e in (reasoning.get('supported_efforts') or []) if isinstance(e, str)]
        default = reasoning.get('default_effort')
        catalog[model_id] = {
            'supported_efforts': efforts,
            'default_effort': default if isinstance(default, str) else None,
        }
    return catalog


def fetch_catalog(api_key, base_url=DEFAULT_BASE_URL, transport=None, timeout=DEFAULT_TIMEOUT):
    """GET /v1/models. Returns (outcome, catalog); catalog is {} unless ok."""
    if not api_key or not isinstance(api_key, str) or not host_allowed(base_url):
        return OUTCOME_REFUSED, {}
    transport = transport or _urllib_transport
    headers = {'Authorization': 'Bearer ' + api_key, 'Accept': 'application/json'}
    try:
        status, body = transport(base_url.rstrip('/') + ENDPOINT_MODELS, headers, timeout)
        status = int(status)
    except Exception:
        return OUTCOME_UNREACHABLE, {}
    if 400 <= status < 500:
        return OUTCOME_REFUSED, {}
    if not 200 <= status < 300:
        return OUTCOME_UNREACHABLE, {}
    try:
        payload = json.loads(body)
    except (TypeError, ValueError):
        return OUTCOME_UNREACHABLE, {}
    if not isinstance(payload, dict):
        return OUTCOME_UNREACHABLE, {}
    return OUTCOME_OK, parse_catalog(payload)
