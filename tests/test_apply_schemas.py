import copy
import importlib.util
import os
import unittest
from types import SimpleNamespace

_HERE = os.path.dirname(os.path.abspath(__file__))
_PLUGIN = os.path.dirname(_HERE)


def _load(name):
    path = os.path.join(_PLUGIN, 'helpers', name + '.py')
    spec = importlib.util.spec_from_file_location('neon_apply_schemas_' + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


compat = _load('compat')
schemas = _load('schemas')

ALIASES = {'response', 'responses', 'responses_api'}
CATALOG = {'gemini-4-neon': {'supported_efforts': ['xhigh', 'high'], 'default_effort': 'high'}}
NAME_MAP = {'text_editor': 'text_editor', 'response': 'response', 'stocky__write': 'stocky.write'}
CONFIG = {'compat_enabled': True, 'compat_models': ['gemini-4-neon'], 'efforts': {}}
SCHEMA_KW = {'tool_properties': schemas.TOOL_PROPERTIES, 'tool_required': schemas.TOOL_REQUIRED}


def is_mcp(name):
    return '.' in name


def _tool(name, properties):
    return {'type': 'function', 'name': name, 'strict': False, 'description': 'd',
            'parameters': {'type': 'object', 'properties': properties, 'additionalProperties': True}}


def make_call(provider='surplus', name='gemini-4-neon', mode='responses'):
    model = SimpleNamespace(
        a0_model_conf=SimpleNamespace(provider=provider, name=name),
        kwargs={'a0_api_mode': mode, 'tool_choice': 'required'},
    )
    tools = [
        _tool('text_editor', {'action': {'type': 'string', 'enum': ['read', 'write', 'patch']}}),
        _tool('response', {}),
        _tool('stocky__write', {}),
    ]
    return {'model': model, 'a0_responses_function_tools': tools}


def _props(call, name):
    entry = [t for t in call['a0_responses_function_tools'] if t['name'] == name][0]
    return entry['parameters']


class ApplyWithSchemasTests(unittest.TestCase):
    def test_matched_call_is_enriched_after_mcp_trim(self):
        call = make_call()
        tools_obj = call['a0_responses_function_tools']
        summary = compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES, **SCHEMA_KW)
        self.assertEqual(summary['removed_tools'], 1)
        self.assertEqual(summary['enriched_tools'], 2)
        self.assertIs(call['a0_responses_function_tools'], tools_obj)  # mutated in place
        self.assertEqual([t['name'] for t in tools_obj], ['text_editor', 'response'])
        te = _props(call, 'text_editor')
        self.assertIn('content', te['properties'])
        self.assertEqual(te['properties']['action']['enum'], ['read', 'write', 'patch'])
        self.assertEqual(te['required'], ['action', 'path'])
        self.assertEqual(_props(call, 'response')['required'], ['text'])

    def test_without_schema_kwargs_behaviour_is_unchanged(self):
        call = make_call()
        summary = compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES)
        self.assertNotIn('enriched_tools', summary)
        self.assertEqual(_props(call, 'text_editor')['properties'], {'action': {'type': 'string', 'enum': ['read', 'write', 'patch']}})

    def test_unmatched_provider_not_enriched(self):
        call = make_call(provider='mixroute_openai')
        before = copy.deepcopy(call['a0_responses_function_tools'])
        self.assertIsNone(compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES, **SCHEMA_KW))
        self.assertEqual(call['a0_responses_function_tools'], before)

    def test_chat_transport_not_enriched(self):
        call = make_call(mode='chat')
        before = copy.deepcopy(call['a0_responses_function_tools'])
        self.assertIsNone(compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES, **SCHEMA_KW))
        self.assertEqual(call['a0_responses_function_tools'], before)

    def test_disabled_not_enriched(self):
        call = make_call()
        before = copy.deepcopy(call['a0_responses_function_tools'])
        self.assertIsNone(compat.apply_to_call(call, dict(CONFIG, compat_enabled=False), CATALOG, NAME_MAP, is_mcp, ALIASES, **SCHEMA_KW))
        self.assertEqual(call['a0_responses_function_tools'], before)

    def test_reapplying_is_idempotent(self):
        call = make_call()
        compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES, **SCHEMA_KW)
        first = copy.deepcopy(call['a0_responses_function_tools'])
        summary = compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES, **SCHEMA_KW)
        self.assertEqual(summary['enriched_tools'], 0)
        self.assertEqual(call['a0_responses_function_tools'], first)

    def test_bad_property_sets_leave_call_unchanged(self):
        call = make_call()
        before_tools = copy.deepcopy(call['a0_responses_function_tools'])
        before_kwargs = dict(call['model'].kwargs)
        with self.assertRaises(Exception):
            compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES,
                                 tool_properties={'text_editor': 'not-a-dict'}, tool_required={})
        self.assertEqual(call['a0_responses_function_tools'], before_tools)
        self.assertEqual(call['model'].kwargs, before_kwargs)

    def test_missing_tool_list_is_safe(self):
        call = make_call()
        call['a0_responses_function_tools'] = None
        summary = compat.apply_to_call(call, CONFIG, CATALOG, NAME_MAP, is_mcp, ALIASES, **SCHEMA_KW)
        self.assertEqual(summary['enriched_tools'], 0)


if __name__ == '__main__':
    unittest.main()
