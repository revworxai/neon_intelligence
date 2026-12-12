"""Tests for the models API shell (api/models.py). No network: framework modules,
the catalog client and the dependency check are fakes.
"""
import asyncio
import importlib.util
import os
import sys
import types
import unittest
from unittest import mock

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HANDLER = os.path.join(PLUGIN, 'api', 'models.py')
CATALOG = {'gemini-4-neon': {'supported_efforts': ['xhigh', 'high'], 'default_effort': 'high'}}


class FakeClient:
    OUTCOME_OK = 'ok'
    OUTCOME_REFUSED = 'refused'
    OUTCOME_UNREACHABLE = 'unreachable'

    def __init__(self, outcome='ok'):
        self.outcome = outcome
        self.catalog = dict(CATALOG)
        self.calls = 0

    def fetch_catalog(self, api_key):
        self.calls += 1
        return self.outcome, (dict(self.catalog) if self.outcome == 'ok' else {})


def _stubs(config, client):
    api = types.ModuleType('helpers.api')

    class ApiHandler:
        def __init__(self, *args, **kwargs):
            pass

    api.ApiHandler = ApiHandler
    api.Request = object
    api.Response = object
    dotenv = types.ModuleType('helpers.dotenv')
    dotenv.get_dotenv_value = lambda key: 'test-key'
    plugins = types.ModuleType('helpers.plugins')
    plugins.get_plugin_config = lambda name, agent=None: config
    dependency = types.SimpleNamespace(STATE_OK='ok', check_framework=lambda: 'ok',
                                       message=lambda state: '')
    return {'helpers.api': api, 'helpers.dotenv': dotenv, 'helpers.plugins': plugins,
            'neon_intelligence_models_client': client, 'neon_intelligence_dependency': dependency}


class ModelsApiTests(unittest.TestCase):
    def setUp(self):
        self.config = {'efforts': {}}
        self.client = FakeClient()
        self.stubs = _stubs(self.config, self.client)
        self.patcher = mock.patch.dict(sys.modules, self.stubs)
        self.patcher.start()
        import helpers
        self.attr_patchers = [mock.patch.object(helpers, n.split('.')[1], self.stubs[n], create=True)
                              for n in ('helpers.api', 'helpers.dotenv', 'helpers.plugins')]
        for p in self.attr_patchers:
            p.start()
        spec = importlib.util.spec_from_file_location('neon_t_api_models', HANDLER)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)

    def tearDown(self):
        for p in self.attr_patchers:
            p.stop()
        self.patcher.stop()

    def _process(self, now, force=False):
        handler = self.mod.Models.__new__(self.mod.Models)
        with mock.patch.object(self.mod.time, 'time', return_value=now):
            return asyncio.run(handler.process({'force': force}, None))

    def test_force_within_floor_is_served_from_memory(self):
        # F8 (security L-1): force may not multiply upstream calls.
        self._process(1000.0, force=True)
        self._process(1002.0, force=True)
        self.assertEqual(self.client.calls, 1)
        self._process(1006.0, force=True)
        self.assertEqual(self.client.calls, 2)

    def test_failure_backs_off_even_when_forced(self):
        self.client.outcome = 'unreachable'
        self._process(1000.0)
        self._process(1030.0, force=True)
        self._process(1050.0)
        self.assertEqual(self.client.calls, 1)
        self._process(1061.0)
        self.assertEqual(self.client.calls, 2)

    def test_non_dict_efforts_still_lists_models(self):
        # F2 handler regression: a hand-edited efforts list must not fail the pane.
        self.config['efforts'] = ['xhigh']
        r = self._process(1000.0)
        self.assertEqual([m['id'] for m in r['models']], ['gemini-4-neon'])
        self.assertEqual(r['models'][0]['resolved_effort'], 'xhigh')

    def test_catalog_without_neon_has_no_preselect_and_a_note(self):
        # TE 10
        self.client.catalog = {'gemini-4-carbon': {'supported_efforts': ['medium'], 'default_effort': 'medium'}}
        r = self._process(1000.0)
        self.assertEqual(r['preselect'], [])
        self.assertIn('gemini-4-neon', r['note'])

    def test_stale_stored_effort_warns_and_falls_back_to_default(self):
        self.config['efforts'] = {'gemini-4-neon': 'low'}
        r = self._process(1000.0)
        neon = r['models'][0]
        self.assertIn('low', neon['warning'])
        self.assertEqual(neon['resolved_effort'], 'high')

    def test_unreachable_after_success_keeps_last_good_catalog_and_empty_note(self):
        self._process(1000.0)
        self.client.outcome = 'unreachable'
        r = self._process(1031.0)
        self.assertEqual(self.client.calls, 2)
        self.assertEqual(r['state'], 'unreachable')
        self.assertEqual([m['id'] for m in r['models']], ['gemini-4-neon'])
        self.assertEqual(r['note'], '')

    def test_no_key_reports_no_key_without_fetching(self):
        self.stubs['helpers.dotenv'].get_dotenv_value = lambda key: ''
        r = self._process(1000.0)
        self.assertEqual(r['state'], 'no_key')
        self.assertEqual(self.client.calls, 0)
        self.assertEqual(r['models'], [])

    def test_build_exception_gives_fail_soft_body_without_message(self):
        with mock.patch.object(self.mod.Models, '_build', side_effect=RuntimeError('SECRET https://x/?key=abc')):
            r = self._process(1000.0)
        self.assertTrue(r['ok'])
        self.assertEqual(r['state'], 'unknown')
        self.assertEqual(r['models'], [])
        self.assertNotIn('SECRET', repr(r))
        self.assertNotIn('key=abc', repr(r))


if __name__ == '__main__':
    unittest.main()
