import copy
import importlib.util
import os
import unittest
from types import SimpleNamespace

_HERE = os.path.dirname(os.path.abspath(__file__))
_PATH = os.path.join(os.path.dirname(_HERE), 'helpers', 'compat.py')
_spec = importlib.util.spec_from_file_location('neon_compat_apply', _PATH)
compat = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(compat)

ALIASES = {'response', 'responses', 'responses_api'}
CATALOG = {
    'gemini-4-neon': {'supported_efforts': ['xhigh', 'high', 'medium', 'low'], 'default_effort': 'medium'},
    'gemini-4-carbon': {'supported_efforts': ['high', 'medium', 'low'], 'default_effort': 'medium'},
}
NAME_MAP = {'response': 'response', 'stocky__search': 'stocky.search'}
CONFIG = {'compat_enabled': True, 'compat_models': ['gemini-4-neon', 'gemini-4-carbon'], 'efforts': {}}


def is_mcp(name):
    return '.' in name


def make_call(provider='surplus', name='gemini-4-neon', mode='responses', effort='high'):
    # effort=None models a request with no level of its own; since v0.2.1 a
    # requested advertised level wins over the plugin map (test_effort_precedence).
    kwargs = {'a0_api_mode': mode, 'tool_choice': 'required'}
    if effort is not None:
        kwargs['reasoning_effort'] = effort
    model = SimpleNamespace(
        a0_model_conf=SimpleNamespace(provider=provider, name=name),
        kwargs=kwargs,
    )
    tools = [{'type': 'function', 'name': 'response'}, {'type': 'function', 'name': 'stocky__search'}]
    return {'model': model, 'a0_responses_function_tools': tools}


class ApplyToCallTests(unittest.TestCase):
    def test_matched_call_gets_all_three_fixes(self):
        call = make_call(effort=None)
        summary = compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES)
        kwargs = call['model'].kwargs
        self.assertEqual(summary, {'model': 'gemini-4-neon', 'removed_tools': 1, 'effort': 'xhigh',
                                   'effort_source': 'model default'})
        self.assertEqual(kwargs['tool_choice'], 'auto')
        self.assertNotIn('reasoning_effort', kwargs)
        self.assertEqual(kwargs['extra_body'], {'reasoning': {'effort': 'xhigh'}})
        self.assertEqual(call['a0_responses_function_tools'], [{'type': 'function', 'name': 'response'}])

    def test_model_without_xhigh_sends_default_effort(self):
        call = make_call(name='surplus/gemini-4-carbon', effort=None)
        summary = compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES)
        self.assertEqual(summary['effort'], 'medium')
        self.assertEqual(call['model'].kwargs['extra_body']['reasoning']['effort'], 'medium')

    def test_disabled_leaves_call_untouched(self):
        call = make_call()
        before = (dict(call['model'].kwargs), list(call['a0_responses_function_tools']))
        self.assertIsNone(compat.apply_to_call(call, dict(CONFIG, compat_enabled=False), CATALOG, NAME_MAP, is_mcp, ALIASES))
        self.assertEqual((call['model'].kwargs, call['a0_responses_function_tools']), before)

    def test_truthy_non_bool_is_not_enabled(self):
        call = make_call()
        before = copy.deepcopy((call['model'].kwargs, call['a0_responses_function_tools']))
        self.assertIsNone(compat.apply_to_call(call, dict(CONFIG, compat_enabled='yes'), CATALOG, NAME_MAP, is_mcp, ALIASES))
        self.assertEqual((call['model'].kwargs, call['a0_responses_function_tools']), before)

    def test_other_provider_untouched(self):
        call = make_call(provider='mixroute_openai')
        before = dict(call['model'].kwargs)
        self.assertIsNone(compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES))
        self.assertEqual(call['model'].kwargs, before)
        self.assertEqual(len(call['a0_responses_function_tools']), 2)

    def test_chat_transport_untouched(self):
        call = make_call(mode='chat')
        before = copy.deepcopy((call['model'].kwargs, call['a0_responses_function_tools']))
        self.assertIsNone(compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES))
        self.assertEqual((call['model'].kwargs, call['a0_responses_function_tools']), before)

    def test_missing_tool_list_is_safe(self):
        call = make_call()
        del call['a0_responses_function_tools']
        summary = compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES)
        self.assertEqual(summary['removed_tools'], 0)

    def test_unknown_catalog_leaves_preset_effort_but_keeps_other_fixes(self):
        # Q1: an empty catalog means efforts are unknown, so the preset's own
        # reasoning_effort is left as it is. A known catalog with nothing
        # resolvable drops it instead (see NoPartialEditTests).
        call = make_call()
        summary = compat.apply_to_call(call, CONFIG, {}, NAME_MAP, is_mcp, ALIASES)
        self.assertIsNone(summary['effort'])
        self.assertEqual(call['model'].kwargs['reasoning_effort'], 'high')
        self.assertEqual(call['model'].kwargs['tool_choice'], 'auto')

    def test_model_without_kwargs_dict_is_untouched(self):
        call = {'model': SimpleNamespace(a0_model_conf=SimpleNamespace(provider='surplus', name='gemini-4-neon'), kwargs=None)}
        self.assertIsNone(compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES))

    def test_reapplying_is_idempotent(self):
        call = make_call()
        compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES)
        kwargs_once = dict(call['model'].kwargs)
        second = compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES)
        self.assertEqual(call['model'].kwargs, kwargs_once)
        self.assertEqual(second['removed_tools'], 0)


class NoPartialEditTests(unittest.TestCase):
    """F2 (code review 4, test review BUG 2): compute everything, then mutate."""

    def test_raising_is_mcp_leaves_call_unchanged(self):
        call = make_call()
        tools = call['a0_responses_function_tools']
        kwargs_before = copy.deepcopy(call['model'].kwargs)
        tools_before = copy.deepcopy(tools)

        def boom(name):
            raise RuntimeError('mcp lookup failed')

        with self.assertRaises(RuntimeError):
            compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, boom, ALIASES)
        self.assertEqual(call['model'].kwargs, kwargs_before)
        self.assertIs(call['a0_responses_function_tools'], tools)
        self.assertEqual(tools, tools_before)

    def test_non_dict_efforts_is_treated_as_empty(self):
        for bad in (['xhigh'], 'xhigh', 5):
            with self.subTest(efforts=bad):
                call = make_call(effort=None)
                summary = compat.apply_to_call(call, dict(CONFIG, efforts=bad), CATALOG, NAME_MAP, is_mcp, ALIASES)
                self.assertEqual(summary['effort'], 'xhigh')
                self.assertEqual(call['model'].kwargs['extra_body'], {'reasoning': {'effort': 'xhigh'}})

    def test_known_model_with_no_resolvable_level_drops_preset_effort(self):
        # Q1: never send an unadvertised level, including the preset's own reasoning_effort.
        catalog = {'gemini-4-neon': {'supported_efforts': ['low'], 'default_effort': None}}
        call = make_call()
        summary = compat.apply_to_call(call, dict(CONFIG, efforts={'gemini-4-neon': 'xhigh'}), catalog, NAME_MAP, is_mcp, ALIASES)
        self.assertIsNone(summary['effort'])
        self.assertNotIn('reasoning_effort', call['model'].kwargs)
        self.assertNotIn('extra_body', call['model'].kwargs)
        self.assertEqual(call['model'].kwargs['tool_choice'], 'auto')


if __name__ == '__main__':
    unittest.main()
