"""Settings-pane data for Neon Intelligence: per-key model catalog and dependency state.

Thin shell. Every path returns HTTP 200 with a state the settings pane can render;
exception text is never echoed, because it can carry the URL or the credential.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import time
from pathlib import Path
from typing import Any

from helpers import dotenv, plugins
from helpers.api import ApiHandler, Request, Response

PLUGIN_NAME = 'neon_intelligence'
ENV_KEY_SLOT = 'API_KEY_SURPLUS'
PRESELECT_MODEL = 'gemini-4-neon'
# Settings opens refresh the list, but rapid reopens are served from memory.
CACHE_FLOOR_SECONDS = 30
# Force (pane open, refresh) still waits this long, so clicks never multiply upstream calls.
FORCE_FLOOR_SECONDS = 5
# After a failed fetch, wait this long before retrying, even when forced.
FAILURE_BACKOFF_SECONDS = 60

_PLUGIN_DIR = Path(__file__).resolve().parent.parent
_cache: dict[str, Any] = {'at': 0.0, 'outcome': None, 'catalog': {}}


def _load_module(name: str):
    key = f'neon_intelligence_{name}'
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, _PLUGIN_DIR / 'helpers' / f'{name}.py')
    if spec is None or spec.loader is None:
        raise ImportError(f'cannot load plugin helper: {name}')
    module = importlib.util.module_from_spec(spec)
    sys.modules[key] = module
    spec.loader.exec_module(module)
    return module


class Models(ApiHandler):
    """Return the models this Surplus key offers, with effort options per model."""

    async def process(self, input: dict, request: Request) -> dict | Response:
        try:
            # Blocking Surplus GETs run off the event loop so an outage never stalls the WebUI.
            force = bool(input.get('force')) if isinstance(input, dict) else False
            return await asyncio.to_thread(self._build, force)
        except Exception:  # noqa: BLE001 - fail-soft by contract
            return {
                'ok': True,
                'state': 'unknown',
                'message': 'Model list unavailable.',
                'models': [],
                'dependency': 'unknown',
                'dependency_message': '',
                'preselect': [],
            }

    def _build(self, force: bool) -> dict:
        compat = _load_module('compat')
        client = _load_module('models_client')
        dependency = _load_module('dependency')

        config = plugins.get_plugin_config(PLUGIN_NAME, agent=None) or {}
        dep_state = dependency.check_framework()

        now = time.time()
        last = _cache['outcome']
        if last is None:
            floor = 0.0  # first call always fetches
        elif last != client.OUTCOME_OK:
            floor = FAILURE_BACKOFF_SECONDS
        elif force:
            floor = FORCE_FLOOR_SECONDS
        else:
            floor = CACHE_FLOOR_SECONDS
        if now - _cache['at'] >= floor:
            api_key = dotenv.get_dotenv_value(ENV_KEY_SLOT) or ''
            if not api_key:
                outcome, catalog = 'no_key', {}
            else:
                outcome, catalog = client.fetch_catalog(api_key)
            api_key = None
            if outcome == client.OUTCOME_OK or not _cache['catalog']:
                _cache['catalog'] = catalog
            _cache['outcome'] = outcome
            _cache['at'] = now

        catalog = _cache['catalog']
        outcome = _cache['outcome']
        stored = config.get('efforts')
        stored = stored if isinstance(stored, dict) else {}
        models = []
        for model_id in sorted(catalog):
            entry = catalog[model_id]
            supported = list(entry.get('supported_efforts') or [])
            level = stored.get(model_id)
            warning = ''
            if level is not None and level not in supported:
                warning = f'Stored effort "{level}" is no longer offered; using the model default.'
            models.append({
                'id': model_id,
                'supported_efforts': supported,
                'default_effort': entry.get('default_effort'),
                'resolved_effort': compat.resolve_effort(model_id, stored, catalog),
                'warning': warning,
            })

        messages = {
            client.OUTCOME_OK: '',
            'no_key': 'No API_KEY_SURPLUS found in .env.',
            client.OUTCOME_REFUSED: 'Surplus refused the API key. Check API_KEY_SURPLUS.',
            client.OUTCOME_UNREACHABLE: 'Surplus could not be reached; showing the last known list.',
        }
        note = ''
        if outcome == client.OUTCOME_OK and PRESELECT_MODEL not in catalog:
            note = 'This key does not offer gemini-4-neon, so nothing is preselected.'

        return {
            'ok': True,
            'state': outcome,
            'message': messages.get(outcome, 'Model list unavailable.'),
            'note': note,
            'models': models,
            'preselect': [PRESELECT_MODEL] if PRESELECT_MODEL in catalog else [],
            'dependency': dep_state,
            'dependency_message': dependency.message(dep_state),
        }
