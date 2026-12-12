"""Tests for the visor API shell (api/visor.py). No network: framework modules are stubbed."""
import asyncio
import importlib.util
import os
import sys
import types
import unittest
from unittest import mock

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HANDLER = os.path.join(PLUGIN, 'api', 'visor.py')


def _framework_stubs():
    api = types.ModuleType('helpers.api')

    class ApiHandler:
        def __init__(self, *args, **kwargs):
            pass

    api.ApiHandler = ApiHandler
    api.Request = object
    api.Response = object
    dotenv = types.ModuleType('helpers.dotenv')
    dotenv.get_dotenv_value = lambda key: ''
    plugins = types.ModuleType('helpers.plugins')
    plugins.get_plugin_config = lambda name, agent=None: {'visor_enabled': True}
    return {'helpers.api': api, 'helpers.dotenv': dotenv, 'helpers.plugins': plugins}


class VisorApiTests(unittest.TestCase):
    def setUp(self):
        self.stubs = _framework_stubs()
        self.patcher = mock.patch.dict(sys.modules, self.stubs)
        self.patcher.start()
        import helpers
        self.attr_patchers = [mock.patch.object(helpers, n.split('.')[1], self.stubs[n], create=True)
                              for n in self.stubs]
        for p in self.attr_patchers:
            p.start()
        spec = importlib.util.spec_from_file_location('neon_t_api_visor', HANDLER)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)
        self.mod._cache.clear()

    def tearDown(self):
        for p in self.attr_patchers:
            p.stop()
        self.patcher.stop()

    def _process(self, payload=None):
        handler = self.mod.Visor.__new__(self.mod.Visor)
        return asyncio.run(handler.process(payload or {}, None))

    def test_error_fallback_keeps_visor_enabled_and_stale(self):
        # F7 (code review 6): one server error must not look like a disabled visor.
        secret = 'boom https://api.example/v1?key=SECRET'
        with mock.patch.object(self.mod.Visor, '_build', side_effect=RuntimeError(secret)):
            r = self._process({'range': '30d'})
        self.assertTrue(r['ok'])
        self.assertIs(r['enabled'], True)
        self.assertEqual(r['state'], 'unknown')
        self.assertIs(r['stale'], True)
        self.assertNotIn('SECRET', repr(r))
        self.assertNotIn('boom', repr(r))

    def _with_counting_service(self, config):
        # Real cache helpers from visor_service; build_response replaced by a counter.
        spec = importlib.util.spec_from_file_location(
            'neon_t_visor_service', os.path.join(PLUGIN, 'helpers', 'visor_service.py'))
        service = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(service)
        service.build_response = mock.Mock(side_effect=lambda **kw: {'ok': True, 'n': service.build_response.call_count})
        dependency = types.SimpleNamespace(STATE_OK='ok', check_framework=lambda: 'ok')
        extra = {'neon_intelligence_visor_service': service,
                 'neon_intelligence_buyer_client': types.SimpleNamespace(),
                 'neon_intelligence_dependency': dependency}
        patcher = mock.patch.dict(sys.modules, extra)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.stubs['helpers.plugins'].get_plugin_config = lambda name, agent=None: config
        return service

    def _at(self, now, payload):
        with mock.patch.object(self.mod.time, 'time', return_value=now):
            return self._process(payload)

    def test_force_within_cache_floor_returns_cached_object(self):
        # TE 11: force never bypasses the server-side floor.
        service = self._with_counting_service({'visor_enabled': True, 'cache_seconds': 45})
        first = self._at(1000.0, {'range': '7d'})
        second = self._at(1010.0, {'range': '7d', 'force': True})
        self.assertIs(second, first)
        self.assertEqual(service.build_response.call_count, 1)
        self._at(1046.0, {'range': '7d', 'force': True})
        self.assertEqual(service.build_response.call_count, 2)

    def test_fingerprint_change_repolls_inside_floor(self):
        config = {'visor_enabled': True, 'cache_seconds': 45}
        service = self._with_counting_service(config)
        self._at(1000.0, {'range': '7d'})
        key = service.FINGERPRINT_KEYS[0]
        config[key] = 'changed-for-test'
        self._at(1005.0, {'range': '7d'})
        self.assertEqual(service.build_response.call_count, 2)


if __name__ == '__main__':
    unittest.main()
