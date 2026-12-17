"""v0.2.1: the requested effort wins over the plugin map.

Order: top-level reasoning_effort (composer), then extra_body.reasoning.effort
(preset), then the plugin efforts map, then xhigh or the catalog default. Only
advertised levels are ever sent.
"""
import asyncio
import contextlib
import copy
import importlib.util
import io
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location('neon_compat_precedence', os.path.join(os.path.dirname(_HERE), 'helpers', 'compat.py'))
compat = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(compat)
_hspec = importlib.util.spec_from_file_location('neon_t_hook_helpers', os.path.join(_HERE, 'test_hook.py'))
th = importlib.util.module_from_spec(_hspec)
_hspec.loader.exec_module(th)

ALIASES = {'response', 'responses', 'responses_api'}
CATALOG = {
    'gemini-4-neon': {'supported_efforts': ['xhigh', 'high', 'medium', 'low'], 'default_effort': 'medium'},
    'gemini-4-carbon': {'supported_efforts': ['high', 'medium', 'low'], 'default_effort': 'medium'},
}
NAME_MAP = {'response': 'response'}
CONFIG = {'compat_enabled': True, 'compat_models': ['gemini-4-neon', 'gemini-4-carbon'], 'efforts': {}}


def is_mcp(name):
    return '.' in name


def make_call(top=None, preset=None, name='gemini-4-neon', extra_body=None):
    kwargs = {'a0_api_mode': 'responses'}
    if top is not None:
        kwargs['reasoning_effort'] = top
    if extra_body is not None:
        kwargs['extra_body'] = extra_body
    elif preset is not None:
        kwargs['extra_body'] = {'reasoning': {'effort': preset}}
    model = SimpleNamespace(a0_model_conf=SimpleNamespace(provider='surplus', name=name), kwargs=kwargs)
    return {'model': model, 'a0_responses_function_tools': [{'type': 'function', 'name': 'response'}]}


def apply(call, efforts=None, catalog=CATALOG):
    return compat.apply_to_call(call, dict(CONFIG, efforts=efforts or {}), catalog, NAME_MAP, is_mcp, ALIASES)


def sent(call):
    return (call['model'].kwargs.get('extra_body') or {}).get('reasoning', {}).get('effort')


class PrecedenceTests(unittest.TestCase):
    def test_1_preset_level_beats_plugin_map(self):
        call = make_call(preset='high')
        summary = apply(call, {'gemini-4-neon': 'xhigh'})
        self.assertEqual((summary['effort'], summary['effort_source']), ('high', 'preset'))
        self.assertEqual(sent(call), 'high')
        self.assertNotIn('reasoning_effort', call['model'].kwargs)

    def test_2_composer_beats_preset(self):
        call = make_call(top='medium', preset='high')
        summary = apply(call, {'gemini-4-neon': 'xhigh'})
        self.assertEqual((summary['effort'], summary['effort_source']), ('medium', 'composer'))
        self.assertEqual(sent(call), 'medium')
        self.assertNotIn('reasoning_effort', call['model'].kwargs)

    def test_3_unadvertised_composer_falls_through_to_preset(self):
        call = make_call(top='max', preset='high')
        summary = apply(call)
        self.assertEqual((summary['effort'], summary['effort_source']), ('high', 'preset'))
        self.assertEqual(sent(call), 'high')
        self.assertNotIn('reasoning_effort', call['model'].kwargs)

    def test_4_unadvertised_preset_falls_through_to_plugin_map(self):
        call = make_call(preset='max')
        summary = apply(call, {'gemini-4-neon': 'high'})
        self.assertEqual((summary['effort'], summary['effort_source']), ('high', 'plugin default'))
        self.assertEqual(sent(call), 'high')

    def test_5_no_request_uses_map_then_xhigh_then_model_default(self):
        cases = [
            ('gemini-4-neon', {'gemini-4-neon': 'low'}, 'low', 'plugin default'),
            ('gemini-4-neon', {}, 'xhigh', 'model default'),
            ('gemini-4-carbon', {}, 'medium', 'model default'),
        ]
        for name, efforts, level, source in cases:
            with self.subTest(name=name, efforts=efforts):
                call = make_call(name=name)
                summary = apply(call, efforts)
                self.assertEqual((summary['effort'], summary['effort_source']), (level, source))
                self.assertEqual(sent(call), level)

    def test_6_nothing_resolves_removes_both_fields_keeps_other_body(self):
        catalog = {'gemini-4-neon': {'supported_efforts': ['low'], 'default_effort': None}}
        call = make_call(top='high', extra_body={'reasoning': {'effort': 'high', 'summary': 'auto'}, 'metadata': {'k': 'v'}})
        summary = apply(call, {'gemini-4-neon': 'xhigh'}, catalog)
        kwargs = call['model'].kwargs
        self.assertIsNone(summary['effort'])
        self.assertNotIn('reasoning_effort', kwargs)
        self.assertEqual(kwargs['extra_body'], {'reasoning': {'summary': 'auto'}, 'metadata': {'k': 'v'}})

    def test_6b_nothing_resolves_drops_empty_containers(self):
        catalog = {'gemini-4-neon': {'supported_efforts': ['low'], 'default_effort': None}}
        call = make_call(preset='high')
        apply(call, {}, catalog)
        self.assertNotIn('extra_body', call['model'].kwargs)

    def test_7_unknown_catalog_leaves_request_effort_untouched(self):
        call = make_call(top='high', preset='xhigh')
        summary = apply(call, {}, {})
        self.assertIsNone(summary['effort'])
        self.assertEqual(call['model'].kwargs['reasoning_effort'], 'high')
        self.assertEqual(sent(call), 'xhigh')
        self.assertEqual(call['model'].kwargs['tool_choice'], 'auto')

    def test_8_reapplying_is_idempotent(self):
        for top, preset in ((None, 'high'), ('medium', 'high'), (None, None)):
            with self.subTest(top=top, preset=preset):
                call = make_call(top=top, preset=preset)
                first = apply(call)
                once = copy.deepcopy(call['model'].kwargs)
                second = apply(call)
                self.assertEqual(call['model'].kwargs, once)
                self.assertEqual(second['effort'], first['effort'])

    def test_shared_preset_body_is_never_mutated(self):
        shared = {'reasoning': {'effort': 'max'}, 'metadata': {'k': 'v'}}
        before = copy.deepcopy(shared)
        call = make_call(top='medium', extra_body=shared)
        apply(call)
        self.assertEqual(shared, before)
        self.assertEqual(sent(call), 'medium')

    def test_non_string_request_values_are_ignored(self):
        call = make_call(top=['high'], extra_body={'reasoning': 'high'})
        summary = apply(call, {'gemini-4-neon': 'low'})
        self.assertEqual((summary['effort'], summary['effort_source']), ('low', 'plugin default'))
        self.assertEqual(sent(call), 'low')

    def test_non_dict_extra_body_is_replaced_not_skipped(self):
        # CHANGELOG 0.2.1 Fixed: a non-object extra_body must not make the hook skip the call.
        for body in ('high', ['high']):
            with self.subTest(body=body):
                call = make_call()
                call['model'].kwargs['extra_body'] = body
                summary = apply(call)
                self.assertEqual((summary['effort'], summary['effort_source']), ('xhigh', 'model default'))
                self.assertEqual(call['model'].kwargs['extra_body'], {'reasoning': {'effort': 'xhigh'}})
                self.assertEqual(call['model'].kwargs['tool_choice'], 'auto')

    def test_non_dict_reasoning_is_dropped_when_nothing_resolves(self):
        catalog = {'gemini-4-neon': {'supported_efforts': ['low'], 'default_effort': None}}
        for body in ({'reasoning': 'high'}, {'reasoning': 'high', 'metadata': {'k': 'v'}}):
            with self.subTest(body=body):
                call = make_call()
                call['model'].kwargs['extra_body'] = copy.deepcopy(body)
                summary = apply(call, {}, catalog)
                self.assertIsNone(summary['effort'])
                kwargs = call['model'].kwargs
                expected = {k: v for k, v in body.items() if k != 'reasoning'}
                if expected:
                    self.assertEqual(kwargs['extra_body'], expected)
                else:
                    self.assertNotIn('extra_body', kwargs)


class HookLogTests(unittest.TestCase):
    def setUp(self):
        self.stubs = th._framework_stubs()
        self.patcher = mock.patch.dict(sys.modules, self.stubs)
        self.patcher.start()
        import helpers
        self.attr_patchers = [mock.patch.object(helpers, n.split('.')[1], self.stubs[n], create=True)
                              for n in ('helpers.dotenv', 'helpers.plugins', 'helpers.litellm_transport', 'helpers.tool_policy')]
        for p in self.attr_patchers:
            p.start()
        self.hook = th._load_hook()
        self.hook._modules['models_client'] = th.FakeModelsClient(
            'ok', {'gemini-4-neon': {'supported_efforts': ['xhigh', 'high'], 'default_effort': 'high'}})
        self.stubs['helpers.plugins'].get_plugin_config = lambda name, agent=None: dict(CONFIG, compat_models=['gemini-4-neon'])

    def tearDown(self):
        for p in self.attr_patchers:
            p.stop()
        self.patcher.stop()

    def _run(self, preset):
        ext = self.hook.NeonCompat.__new__(self.hook.NeonCompat)
        ext.agent = SimpleNamespace(get_data=lambda key: {'response': 'response'})
        asyncio.run(ext.execute(call_data=make_call(preset=preset)))

    def test_9_logs_once_per_model_and_effort(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            for preset in ('high', 'xhigh', 'high', 'xhigh'):
                self._run(preset)
        lines = [line for line in out.getvalue().splitlines() if 'compat applied' in line]
        self.assertEqual(len(lines), 2, lines)
        self.assertIn('effort high (preset)', lines[0])
        self.assertIn('effort xhigh (preset)', lines[1])


if __name__ == '__main__':
    unittest.main()
