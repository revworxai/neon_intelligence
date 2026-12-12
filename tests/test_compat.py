import copy
import importlib.util
import os
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_PATH = os.path.join(os.path.dirname(_HERE), 'helpers', 'compat.py')
_spec = importlib.util.spec_from_file_location('neon_compat', _PATH)
compat = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(compat)

ALIASES = {'responses', 'response'}
CATALOG = {
    'gemini-4-neon': {'supported_efforts': ['xhigh', 'high', 'medium', 'low'], 'default_effort': 'medium'},
    'gemini-4-carbon': {'supported_efforts': ['high', 'medium', 'low'], 'default_effort': 'medium'},
    'kimi-k3.1-pro': {'supported_efforts': ['max', 'high', 'low', 'none'], 'default_effort': 'max'},
}


class ModelIdTests(unittest.TestCase):
    def test_strips_surplus_prefix(self):
        self.assertEqual(compat.normalize_model_id('surplus/gemini-4-neon'), 'gemini-4-neon')

    def test_plain_id_unchanged(self):
        self.assertEqual(compat.normalize_model_id('gemini-4-neon'), 'gemini-4-neon')

    def test_none_is_empty(self):
        self.assertEqual(compat.normalize_model_id(None), '')


class MatchTests(unittest.TestCase):
    def test_matches_surplus_listed_model_in_responses(self):
        self.assertTrue(compat.is_match('surplus', 'gemini-4-neon', 'responses', ['gemini-4-neon'], ALIASES))

    def test_rejects_other_provider(self):
        self.assertFalse(compat.is_match('mixroute_openai', 'gemini-4-neon', 'responses', ['gemini-4-neon'], ALIASES))

    def test_rejects_unlisted_model(self):
        self.assertFalse(compat.is_match('surplus', 'gemini-4-carbon', 'responses', ['gemini-4-neon'], ALIASES))

    def test_rejects_chat_transport(self):
        self.assertFalse(compat.is_match('surplus', 'gemini-4-neon', 'chat', ['gemini-4-neon'], ALIASES))

    def test_api_mode_is_case_insensitive(self):
        self.assertTrue(compat.is_match('surplus', 'gemini-4-neon', ' Responses ', ['gemini-4-neon'], ALIASES))

    def test_empty_model_list_matches_nothing(self):
        self.assertFalse(compat.is_match('surplus', 'gemini-4-neon', 'responses', [], ALIASES))


class ToolChoiceTests(unittest.TestCase):
    def test_sets_auto_and_is_idempotent(self):
        kwargs = {'tool_choice': 'required', 'a0_api_mode': 'responses'}
        compat.force_tool_choice_auto(kwargs)
        once = copy.deepcopy(kwargs)
        compat.force_tool_choice_auto(kwargs)
        self.assertEqual(kwargs['tool_choice'], 'auto')
        self.assertEqual(kwargs, once)


class TrimTests(unittest.TestCase):
    def _tools(self):
        return [
            {'type': 'function', 'name': 'response'},
            {'type': 'function', 'name': 'stocky__search'},
            {'type': 'function', 'function': {'name': 'github__list'}},
            {'type': 'web_search'},
        ]

    def _is_mcp(self, tool_name):
        return '.' in tool_name

    def test_removes_only_mcp_tools_in_place(self):
        tools = self._tools()
        same = tools
        name_map = {'response': 'response', 'stocky__search': 'stocky.search', 'github__list': 'github.list'}
        removed = compat.trim_mcp_tools(tools, name_map, self._is_mcp)
        self.assertIs(tools, same)
        self.assertEqual(removed, 2)
        self.assertEqual(tools, [{'type': 'function', 'name': 'response'}, {'type': 'web_search'}])

    def test_unmapped_names_are_kept(self):
        tools = [{'type': 'function', 'name': 'mystery__tool'}]
        self.assertEqual(compat.trim_mcp_tools(tools, {}, self._is_mcp), 0)
        self.assertEqual(len(tools), 1)

    def test_none_or_empty_list_is_safe(self):
        self.assertEqual(compat.trim_mcp_tools(None, {}, self._is_mcp), 0)
        self.assertEqual(compat.trim_mcp_tools([], None, self._is_mcp), 0)

    def test_idempotent(self):
        tools = self._tools()
        name_map = {'stocky__search': 'stocky.search', 'github__list': 'github.list'}
        compat.trim_mcp_tools(tools, name_map, self._is_mcp)
        once = copy.deepcopy(tools)
        self.assertEqual(compat.trim_mcp_tools(tools, name_map, self._is_mcp), 0)
        self.assertEqual(tools, once)


class ResolveEffortTests(unittest.TestCase):
    def test_default_is_xhigh_when_advertised(self):
        self.assertEqual(compat.resolve_effort('gemini-4-neon', {}, CATALOG), 'xhigh')

    def test_default_falls_back_to_model_default(self):
        self.assertEqual(compat.resolve_effort('gemini-4-carbon', {}, CATALOG), 'medium')
        self.assertEqual(compat.resolve_effort('kimi-k3.1-pro', {}, CATALOG), 'max')

    def test_stored_advertised_level_wins(self):
        self.assertEqual(compat.resolve_effort('gemini-4-neon', {'gemini-4-neon': 'high'}, CATALOG), 'high')

    def test_unadvertised_stored_level_never_sent(self):
        self.assertEqual(compat.resolve_effort('gemini-4-carbon', {'gemini-4-carbon': 'xhigh'}, CATALOG), 'medium')

    def test_unknown_model_returns_none(self):
        self.assertIsNone(compat.resolve_effort('not-in-catalog', {}, CATALOG))

    def test_model_without_reasoning_returns_none(self):
        self.assertIsNone(compat.resolve_effort('plain', {}, {'plain': {'supported_efforts': [], 'default_effort': None}}))


class ApplyEffortTests(unittest.TestCase):
    def test_sets_extra_body_and_pops_reasoning_effort(self):
        kwargs = {'reasoning_effort': 'high', 'extra_body': {'provider': {'order': ['google']}}}
        compat.apply_effort(kwargs, 'xhigh')
        self.assertNotIn('reasoning_effort', kwargs)
        self.assertEqual(kwargs['extra_body']['reasoning'], {'effort': 'xhigh'})
        self.assertEqual(kwargs['extra_body']['provider'], {'order': ['google']})

    def test_does_not_mutate_shared_extra_body(self):
        shared = {'reasoning': {'summary': 'auto'}}
        kwargs = {'extra_body': shared}
        compat.apply_effort(kwargs, 'xhigh')
        self.assertEqual(shared, {'reasoning': {'summary': 'auto'}})
        self.assertEqual(kwargs['extra_body']['reasoning'], {'summary': 'auto', 'effort': 'xhigh'})

    def test_idempotent(self):
        kwargs = {'reasoning_effort': 'high'}
        compat.apply_effort(kwargs, 'xhigh')
        once = copy.deepcopy(kwargs)
        compat.apply_effort(kwargs, 'xhigh')
        self.assertEqual(kwargs, once)

    def test_none_level_leaves_kwargs_untouched(self):
        kwargs = {'reasoning_effort': 'high'}
        compat.apply_effort(kwargs, None)
        self.assertEqual(kwargs, {'reasoning_effort': 'high'})


if __name__ == '__main__':
    unittest.main()
