"""Neon Intelligence compat hook: thin shell around helpers/compat.py.

Gathers config, the per-key model catalog and the Responses tool name map,
then delegates to compat.apply_to_call. Never raises: on any error the call
passes through unchanged, so this hook can never break a chat.
"""

import asyncio
import importlib.util
import os
import time

from helpers.extension import Extension

PLUGIN_NAME = 'neon_intelligence'
_PLUGIN_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
CATALOG_TTL_SECONDS = 600

_modules = {}
_catalog = {'data': {}, 'fetched_at': 0.0}
_logged = set()


def _helper(name):
    # A plugin directory is not a package; load helpers by absolute path.
    if name not in _modules:
        path = os.path.join(_PLUGIN_DIR, 'helpers', name + '.py')
        spec = importlib.util.spec_from_file_location('neon_intelligence_' + name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _modules[name] = module
    return _modules[name]


def _log_once(key, text):
    if key in _logged:
        return
    _logged.add(key)
    print(f'[neon_intelligence] {text}')


async def _get_catalog():
    now = time.time()
    # Gate on time alone: 600 s after a success, 60 s after a failure (set below),
    # so an outage before the first success is not refetched on every call.
    if now - _catalog['fetched_at'] < CATALOG_TTL_SECONDS:
        return _catalog['data']
    from helpers import dotenv

    api_key = dotenv.get_dotenv_value('API_KEY_SURPLUS') or ''
    client = _helper('models_client')
    outcome, catalog = await asyncio.to_thread(client.fetch_catalog, api_key)
    if outcome == client.OUTCOME_OK:
        _catalog['data'] = catalog
        _catalog['fetched_at'] = now
    else:
        # Keep the last good catalog; retry after a short back-off, not every call.
        _catalog['fetched_at'] = now - CATALOG_TTL_SECONDS + 60
        _log_once('catalog:' + outcome, f'model catalog fetch {outcome}; effort fix skipped until it succeeds')
    return _catalog['data']


class NeonCompat(Extension):
    async def execute(self, call_data: dict = None, **kwargs):
        try:
            if not call_data or not self.agent:
                return
            from helpers import plugins

            config = plugins.get_plugin_config(PLUGIN_NAME, agent=self.agent) or {}
            if config.get('compat_enabled') is not True:
                return
            model = call_data.get('model')
            conf = getattr(model, 'a0_model_conf', None)
            if getattr(conf, 'provider', '') != 'surplus':
                return

            from agent import Agent
            from helpers.litellm_transport import RESPONSES_ALIASES
            from helpers.tool_policy import canonical_mcp_id

            compat = _helper('compat')
            # Match before fetch: non-matching calls get no network side effect.
            if not compat.is_match(
                conf and getattr(conf, 'provider', ''),
                getattr(conf, 'name', ''),
                (getattr(model, 'kwargs', None) or {}).get('a0_api_mode'),
                config.get('compat_models'),
                RESPONSES_ALIASES,
            ):
                return
            catalog = await _get_catalog()
            name_map = self.agent.get_data(Agent.DATA_NAME_RESPONSES_TOOL_NAME_MAP) or {}
            schemas = _helper('schemas')
            summary = compat.apply_to_call(
                call_data,
                config,
                catalog,
                name_map,
                lambda name: bool(canonical_mcp_id(name)),
                RESPONSES_ALIASES,
                tool_properties=schemas.TOOL_PROPERTIES,
                tool_required=schemas.TOOL_REQUIRED,
            )
            if summary:
                # v0.2.1: once per model and effort, so presets at different levels each show.
                source = summary.get('effort_source')
                effort_text = f"{summary['effort']} ({source})" if source else str(summary['effort'])
                _log_once(
                    f"applied:{summary['model']}:{summary['effort']}",
                    f"compat applied to {summary['model']}: removed {summary['removed_tools']} MCP tools, "
                    f"enriched {summary.get('enriched_tools', 0)} tool schemas, effort {effort_text}",
                )
        except Exception as err:
            # Type only: exception text can carry URLs or credentials.
            _log_once('error:' + type(err).__name__, f'compat hook skipped after {type(err).__name__}; call passed through unchanged')
