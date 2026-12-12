"""Orchestration for the Neon Intelligence visor endpoint.

Pure: every dependency (client, config, key, dependency state, state path, clock)
is injected, so the behaviour unit-tests without the framework. api/visor.py is a
thin shell around build_response() and should_poll().

Contract (every path returns all keys): ok, enabled, range, ranges,
refresh_seconds, thresholds, per_model_note, state, colour, message, data, as_of,
stale. `ok` means this handler produced an answer, not that Surplus is healthy.
The API key is never placed in the response.
"""

import importlib.util
import os
import sys

_HELPERS_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_sibling(name):
    key = 'neon_intelligence_' + name
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, os.path.join(_HELPERS_DIR, name + '.py'))
    if spec is None or spec.loader is None:
        raise ImportError('cannot load sibling helper: ' + name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[key] = module
    spec.loader.exec_module(module)
    return module


visor_math = _load_sibling('visor_math')
visor_state = _load_sibling('visor_state')
visor_store = _load_sibling('visor_store')

VALID_RANGES = ('7d', '30d', '90d')
DEFAULT_RANGE = '7d'
DEFAULT_GREEN_USD = 100.0
DEFAULT_RED_USD = 25.0
DEFAULT_REFRESH_SECONDS = 300
MIN_REFRESH_SECONDS = 30
MAX_REFRESH_SECONDS = 3600
DEFAULT_CACHE_SECONDS = 45.0
MIN_CACHE_SECONDS = 5.0
MAX_CACHE_SECONDS = 600.0

STATE_DISABLED = 'disabled'
MSG_DISABLED = 'visor disabled'
NOTE_NO_PER_MODEL = 'Surplus gives no per-model figures for 90 days; account totals only.'

# Config keys that change the rendered output; a change invalidates the cache.
FINGERPRINT_KEYS = ('visor_enabled', 'threshold_green_usd', 'threshold_red_usd',
                    'default_range', 'refresh_interval_seconds')


def _non_negative(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 and number == number and number != float('inf') else None


def thresholds(config):
    """{'green', 'red'}; both fall back to defaults unless valid and red < green."""
    green = _non_negative(config.get('threshold_green_usd'))
    red = _non_negative(config.get('threshold_red_usd'))
    if green is None or red is None or red >= green:
        return {'green': DEFAULT_GREEN_USD, 'red': DEFAULT_RED_USD}
    return {'green': green, 'red': red}


def resolve_range(requested, config):
    if requested in VALID_RANGES:
        return requested
    default = config.get('default_range')
    return default if default in VALID_RANGES else DEFAULT_RANGE


def refresh_seconds(config):
    raw = config.get('refresh_interval_seconds')
    if isinstance(raw, bool) or raw is None:
        return DEFAULT_REFRESH_SECONDS
    try:
        value = int(float(raw))
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_REFRESH_SECONDS
    return max(MIN_REFRESH_SECONDS, min(value, MAX_REFRESH_SECONDS))


def cache_seconds(config):
    raw = config.get('cache_seconds', DEFAULT_CACHE_SECONDS) if isinstance(config, dict) else None
    if isinstance(raw, bool) or raw is None:
        return DEFAULT_CACHE_SECONDS
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_CACHE_SECONDS
    if value != value:
        return DEFAULT_CACHE_SECONDS
    return max(MIN_CACHE_SECONDS, min(value, MAX_CACHE_SECONDS))


def fingerprint(config, range_):
    return tuple(repr(config.get(k)) for k in FINGERPRINT_KEYS) + (range_,)


def should_poll(entry, now, floor_seconds, current_fingerprint):
    """True when the cached entry cannot be served. A forced refresh does not bypass this."""
    if not isinstance(entry, dict) or entry.get('fingerprint') != current_fingerprint:
        return True
    at = entry.get('at')
    if not isinstance(at, (int, float)) or isinstance(at, bool):
        return True
    return (now - at) >= floor_seconds


def _fetch(client, api_key, range_):
    """Returns (outcome, data). Overview is skipped when buyer/me fails."""
    outcome, me = client.fetch_me(api_key)
    if outcome != 'ok':
        return outcome, None
    outcome, overview = client.fetch_overview(api_key, range_)
    if outcome != 'ok':
        return outcome, None
    balance = visor_math.balance_usd(me)
    return 'ok', {
        'balance_usd': balance,
        'summary': visor_math.summary(overview, balance),
        'rows': visor_math.model_rows(overview),
    }


def build_response(client, config, api_key, dependency_ok, state_path, now, range_=None):
    config = config if isinstance(config, dict) else {}
    rng = resolve_range(range_, config)
    bands = thresholds(config)
    base = {
        'ok': True,
        'enabled': config.get('visor_enabled') is True,
        'range': rng,
        'ranges': list(VALID_RANGES),
        'refresh_seconds': refresh_seconds(config),
        'thresholds': bands,
        'per_model_note': None,
    }

    # Gate before any network call: only a literal True enables the visor.
    if not base['enabled']:
        base.update({'state': STATE_DISABLED, 'colour': None, 'message': MSG_DISABLED,
                     'data': None, 'as_of': None, 'stale': False})
        return base

    key_present = isinstance(api_key, str) and bool(api_key)
    outcome, data = None, None
    if dependency_ok and key_present:
        try:
            outcome, data = _fetch(client, api_key, rng)
        except Exception:
            outcome, data = 'unreachable', None
        if outcome == 'ok':
            visor_store.record_success(state_path, rng, data, now)
    api_key = None

    last = visor_store.last_for(visor_store.load_state(state_path), rng)
    result = visor_state.evaluate(outcome, data, last, key_present=key_present,
                                  dependency_ok=bool(dependency_ok), now=now,
                                  green=bands['green'], red=bands['red'])
    base.update(result)
    shown = base.get('data')
    # The note describes the range (Surplus has no per-model data for 90d), not row absence.
    if rng == '90d' and isinstance(shown, dict):
        base['per_model_note'] = NOTE_NO_PER_MODEL
    return base
