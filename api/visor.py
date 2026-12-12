"""Visor endpoint for Neon Intelligence: /api/plugins/neon_intelligence/visor.

Thin shell. All behaviour lives in helpers/visor_service.py (pure, unit-tested):
the visor_enabled gate runs there before any network call. This file adds only
framework plumbing and the in-memory cache floor.

Input: {'range': '7d'|'30d'|'90d' (optional), 'force': bool (optional)}.
`force` is accepted for the refresh icon, but the cache floor still applies, so
rapid clicks or several open tabs never multiply upstream requests.
Every path returns HTTP 200; exception text is never echoed, because it can
carry the URL or the credential.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
import time
from pathlib import Path
from typing import Any

from helpers import dotenv, plugins
from helpers.api import ApiHandler, Request, Response

PLUGIN_NAME = 'neon_intelligence'
ENV_KEY_SLOT = 'API_KEY_SURPLUS'
STATE_FILENAME = 'visor_state.json'

_PLUGIN_DIR = Path(__file__).resolve().parent.parent
# One entry per range: {'at', 'fingerprint', 'response'}. Rate limiter only;
# durable last-known history lives on disk in visor_store.
_cache: dict[str, Any] = {}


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


class Visor(ApiHandler):
    """Return the Surplus credit, spend and cache state for the sidebar widget."""

    async def process(self, input: dict, request: Request) -> dict | Response:
        try:
            # Blocking Surplus GETs run off the event loop so an outage never stalls the WebUI.
            return await asyncio.to_thread(self._build, input if isinstance(input, dict) else {})
        except Exception:  # noqa: BLE001 - fail-soft by contract
            # Stay enabled and stale: one server error must not look like a disabled
            # visor, or the card would stop polling until a page reload.
            asked = input.get('range') if isinstance(input, dict) else None
            return {
                'ok': True, 'enabled': True,
                'range': asked if asked in ('7d', '30d', '90d') else '7d',
                'ranges': ['7d', '30d', '90d'],
                'refresh_seconds': 300, 'thresholds': {'green': 100.0, 'red': 25.0},
                'per_model_note': None, 'state': 'unknown', 'colour': None,
                'message': 'visor unavailable', 'data': None, 'as_of': None, 'stale': True,
            }

    def _build(self, input: dict) -> dict:
        service = _load_module('visor_service')
        config = plugins.get_plugin_config(PLUGIN_NAME, agent=None) or {}
        rng = service.resolve_range(input.get('range'), config)

        now = time.time()
        fingerprint = service.fingerprint(config, rng)
        entry = _cache.get(rng)
        if not service.should_poll(entry, now, service.cache_seconds(config), fingerprint):
            return entry['response']

        client = _load_module('buyer_client')
        dependency = _load_module('dependency')
        state_dir = _PLUGIN_DIR / 'data'
        try:
            os.makedirs(state_dir, exist_ok=True)
        except OSError:
            pass  # store is fail-soft; history simply is not persisted

        api_key = dotenv.get_dotenv_value(ENV_KEY_SLOT) or ''
        response = service.build_response(
            client=client,
            config=config,
            api_key=api_key,
            dependency_ok=dependency.check_framework() == dependency.STATE_OK,
            state_path=str(state_dir / STATE_FILENAME),
            now=now,
            range_=rng,
        )
        api_key = None
        _cache[rng] = {'at': now, 'fingerprint': fingerprint, 'response': response}
        return response
