"""Tests for the compat hook shell (_50_neon_compat.py). No network: the catalog
client and framework lookups are replaced with fakes.
"""
import asyncio
import contextlib
import copy
import importlib.util
import io
import os
import sys
import types
import unittest
from types import SimpleNamespace
from unittest import mock

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(PLUGIN, 'extensions', 'python', 'chat_model_call_before', '_50_neon_compat.py')


def _load_hook():
    spec = importlib.util.spec_from_file_location('neon_t_hook', HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeModelsClient:
    OUTCOME_OK = 'ok'

    def __init__(self, outcome='unreachable', catalog=None):
        self.outcome = outcome
        self.catalog = catalog or {}
        self.calls = 0

    def fetch_catalog(self, api_key):
        self.calls += 1
        return self.outcome, (self.catalog if self.outcome == 'ok' else {})


def _framework_stubs():
    agent_mod = types.ModuleType('agent')
    agent_mod.Agent = SimpleNamespace(DATA_NAME_RESPONSES_TOOL_NAME_MAP='name_map')
    transport = types.ModuleType('helpers.litellm_transport')
    transport.RESPONSES_ALIASES = {'response', 'responses', 'responses_api'}
    policy = types.ModuleType('helpers.tool_policy')
    policy.canonical_mcp_id = lambda name: name if '.' in name else ''
    dotenv = types.ModuleType('helpers.dotenv')
    dotenv.get_dotenv_value = lambda key: 'test-key'
    plugins = types.ModuleType('helpers.plugins')
    plugins.get_plugin_config = lambda name, agent=None: None
    # The plugin's own helpers/ package shadows the framework's under -t, so the
    # hook's base class is stubbed too.
    extension = types.ModuleType('helpers.extension')

    class Extension:
        def __init__(self, agent=None, **kwargs):
            self.agent = agent

    extension.Extension = Extension
    return {'agent': agent_mod, 'helpers.litellm_transport': transport,
            'helpers.tool_policy': policy, 'helpers.dotenv': dotenv, 'helpers.plugins': plugins,
            'helpers.extension': extension}


def _call(mode='responses', name='gemini-4-neon'):
    model = SimpleNamespace(a0_model_conf=SimpleNamespace(provider='surplus', name=name),
                            kwargs={'a0_api_mode': mode, 'tool_choice': 'required'})
    return {'model': model, 'a0_responses_function_tools': [{'type': 'function', 'name': 'response'}]}


CONFIG = {'compat_enabled': True, 'compat_models': ['gemini-4-neon'], 'efforts': {}}


class HookTests(unittest.TestCase):
    def setUp(self):
        self.stubs = _framework_stubs()
        self.patcher = mock.patch.dict(sys.modules, self.stubs)
        self.patcher.start()
        import helpers
        self.attr_patchers = [mock.patch.object(helpers, n.split('.')[1], self.stubs[n], create=True)
                              for n in ('helpers.dotenv', 'helpers.plugins', 'helpers.litellm_transport', 'helpers.tool_policy')]
        for p in self.attr_patchers:
            p.start()
        self.hook = _load_hook()
        self.client = FakeModelsClient()
        self.hook._modules['models_client'] = self.client

    def tearDown(self):
        for p in self.attr_patchers:
            p.stop()
        self.patcher.stop()

    def _run(self, call, config=CONFIG):
        self.stubs['helpers.plugins'].get_plugin_config = lambda name, agent=None: config
        ext = self.hook.NeonCompat.__new__(self.hook.NeonCompat)
        ext.agent = SimpleNamespace(get_data=lambda key: {'response': 'response'})
        asyncio.run(ext.execute(call_data=call))

    def test_failed_fetch_backs_off_before_first_success(self):
        # F6 (code review 2): a refused or unreachable catalog must not be refetched every call.
        with mock.patch.object(self.hook.time, 'time', return_value=1000.0):
            asyncio.run(self.hook._get_catalog())
        with mock.patch.object(self.hook.time, 'time', return_value=1030.0):
            asyncio.run(self.hook._get_catalog())
        self.assertEqual(self.client.calls, 1)
        with mock.patch.object(self.hook.time, 'time', return_value=1061.0):
            asyncio.run(self.hook._get_catalog())
        self.assertEqual(self.client.calls, 2)

    def test_chat_transport_never_fetches_catalog(self):
        # F6 (code review 3): match before fetch.
        call = _call(mode='chat')
        self._run(call)
        self.assertEqual(self.client.calls, 0)
        self.assertEqual(call['model'].kwargs['tool_choice'], 'required')

    def test_unlisted_model_never_fetches_catalog(self):
        self._run(_call(name='gemini-4-carbon'))
        self.assertEqual(self.client.calls, 0)

    def test_matched_call_fetches_and_applies(self):
        self.client.outcome = 'ok'
        self.client.catalog = {'gemini-4-neon': {'supported_efforts': ['xhigh', 'high'], 'default_effort': 'high'}}
        call = _call()
        self._run(call)
        self.assertEqual(self.client.calls, 1)
        self.assertEqual(call['model'].kwargs['tool_choice'], 'auto')
        self.assertEqual(call['model'].kwargs['extra_body'], {'reasoning': {'effort': 'xhigh'}})

    def test_matched_call_enriches_sparse_schemas(self):
        # Fix 4: the hook passes the plugin's schema sets into apply_to_call.
        self.client.outcome = 'ok'
        self.client.catalog = {'gemini-4-neon': {'supported_efforts': ['xhigh', 'high'], 'default_effort': 'high'}}
        call = _call()
        tools = call['a0_responses_function_tools']
        tools[0]['parameters'] = {'type': 'object', 'additionalProperties': True}
        self._run(call)
        self.assertIs(call['a0_responses_function_tools'], tools)
        params = tools[0]['parameters']
        self.assertIn('text', params.get('properties', {}))
        self.assertEqual(params.get('required'), ['text'])

    def test_apply_exception_passes_call_through_and_logs_type_only(self):
        # TE 1: a raising compat helper must leave the call untouched and never echo the message.
        self.hook._modules['compat'] = SimpleNamespace(
            is_match=lambda *a, **k: True,
            apply_to_call=mock.Mock(side_effect=RuntimeError('SECRET-detail https://x/?key=abc')),
        )
        self.client.outcome = 'ok'
        call = _call()
        before_kwargs = copy.deepcopy(call['model'].kwargs)
        tools = call['a0_responses_function_tools']
        before_tools = copy.deepcopy(tools)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self._run(call)
        self.assertEqual(call['model'].kwargs, before_kwargs)
        self.assertIs(call['a0_responses_function_tools'], tools)
        self.assertEqual(tools, before_tools)
        self.assertIn('RuntimeError', out.getvalue())
        self.assertNotIn('SECRET', out.getvalue())
        self.assertNotIn('key=abc', out.getvalue())

    def _assert_untouched(self, call, config=CONFIG, agent=True):
        before = copy.deepcopy(call['model'].kwargs) if call and 'model' in call else None
        self.stubs['helpers.plugins'].get_plugin_config = lambda name, agent=None: config
        ext = self.hook.NeonCompat.__new__(self.hook.NeonCompat)
        ext.agent = SimpleNamespace(get_data=lambda key: {'response': 'response'}) if agent else None
        asyncio.run(ext.execute(call_data=call))
        self.assertEqual(self.client.calls, 0)
        if before is not None:
            self.assertEqual(call['model'].kwargs, before)

    def test_gates_skip_all_work(self):
        # TE 2: each gate returns before any catalog fetch or kwargs edit.
        cases = {
            'compat_disabled': (_call(), dict(CONFIG, compat_enabled=False), True),
            'compat_truthy_string': (_call(), dict(CONFIG, compat_enabled='yes'), True),
            'agent_none': (_call(), CONFIG, False),
            'empty_call_data': ({}, CONFIG, True),
        }
        other = _call()
        other['model'].a0_model_conf.provider = 'mixroute_openai'
        cases['other_provider'] = (other, CONFIG, True)
        no_conf = _call()
        del no_conf['model'].a0_model_conf
        cases['no_model_conf'] = (no_conf, CONFIG, True)
        for name, (call, config, agent) in cases.items():
            with self.subTest(case=name):
                self.client.calls = 0
                self._assert_untouched(call, config, agent)

    def test_config_lookup_raising_is_swallowed(self):
        def boom(name, agent=None):
            raise ValueError('config SECRET')
        call = _call()
        before = copy.deepcopy(call['model'].kwargs)
        self.stubs['helpers.plugins'].get_plugin_config = boom
        ext = self.hook.NeonCompat.__new__(self.hook.NeonCompat)
        ext.agent = SimpleNamespace(get_data=lambda key: {})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            asyncio.run(ext.execute(call_data=call))
        self.assertEqual(call['model'].kwargs, before)
        self.assertEqual(self.client.calls, 0)
        self.assertNotIn('SECRET', out.getvalue())


if __name__ == '__main__':
    unittest.main()
