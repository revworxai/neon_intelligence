import copy
import importlib.util
import os
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_PLUGIN = os.path.dirname(_HERE)


def _load(name):
    path = os.path.join(_PLUGIN, 'helpers', name + '.py')
    spec = importlib.util.spec_from_file_location('neon_' + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


compat = _load('compat')
schemas = _load('schemas')
PROPS = schemas.TOOL_PROPERTIES
REQ = schemas.TOOL_REQUIRED


def _tool(name, properties=None, **extra):
    params = {'type': 'object', 'additionalProperties': True}
    if properties is not None:
        params['properties'] = properties
    entry = {'type': 'function', 'name': name, 'strict': False, 'description': 'd', 'parameters': params}
    entry.update(extra)
    return entry


def _te_stub(name='text_editor'):
    return _tool(name, {'action': {'type': 'string', 'enum': ['read', 'write', 'patch']}})


def _by_name(tools, name):
    return [t for t in tools if isinstance(t, dict) and t.get('name') == name][0]


NAME_MAP = {'text_editor': 'text_editor', 'parallel': 'parallel', 'response': 'response', 'rg': 'rg'}


class EnrichTests(unittest.TestCase):
    def enrich(self, tools, name_map=None):
        return compat.enrich_tool_schemas(tools, NAME_MAP if name_map is None else name_map, PROPS, REQ)

    def test_stub_is_enriched(self):
        out = self.enrich([_te_stub()])
        params = out[0]['parameters']
        for name in ('path', 'content', 'old_text', 'new_text', 'patch_text', 'edits'):
            self.assertIn(name, params['properties'])
        self.assertEqual(params['required'], ['action', 'path'])

    def test_action_enum_and_existing_properties_kept(self):
        stub = _te_stub()
        stub['parameters']['properties']['path'] = {'type': 'string', 'description': 'upstream'}
        out = self.enrich([stub])
        props = out[0]['parameters']['properties']
        self.assertEqual(props['action'], {'type': 'string', 'enum': ['read', 'write', 'patch']})
        self.assertEqual(props['path'], {'type': 'string', 'description': 'upstream'})

    def test_other_fields_kept(self):
        out = self.enrich([_te_stub()])
        entry = out[0]
        self.assertEqual((entry['type'], entry['name'], entry['strict'], entry['description']),
                         ('function', 'text_editor', False, 'd'))
        self.assertIs(entry['parameters']['additionalProperties'], True)

    def test_empty_schema_gets_properties(self):
        out = self.enrich([_tool('response')])
        params = out[0]['parameters']
        self.assertIn('text', params['properties'])
        self.assertEqual(params['required'], ['text'])

    def test_complete_schema_returns_none(self):
        once = self.enrich([_te_stub()])
        self.assertIsNone(self.enrich(once))

    def test_idempotent(self):
        once = self.enrich([_te_stub(), _tool('parallel', {'action': {'type': 'string'}})])
        twice_input = copy.deepcopy(once)
        self.assertIsNone(self.enrich(twice_input))
        self.assertEqual(twice_input, once)

    def test_required_merged_without_removals(self):
        stub = _te_stub()
        stub['parameters']['required'] = ['custom']
        out = self.enrich([stub])
        self.assertEqual(out[0]['parameters']['required'], ['custom', 'action', 'path'])

    def test_required_only_for_declared_names(self):
        # Policy removed action: never require an undeclared property.
        out = self.enrich([_tool('text_editor', {})])
        self.assertEqual(out[0]['parameters']['required'], ['path'])

    def test_unmatched_and_mcp_tools_untouched(self):
        rg = _tool('rg', {})
        mcp = _tool('server__write_file', {'action': {'type': 'string'}})
        tools = [rg, mcp, _te_stub()]
        before = copy.deepcopy(tools)
        out = self.enrich(tools)
        self.assertEqual(out[0], before[0])
        self.assertEqual(out[1], before[1])

    def test_native_name_resolved_through_name_map(self):
        out = self.enrich([_te_stub('te_native')], {'te_native': 'text_editor'})
        self.assertIn('path', out[0]['parameters']['properties'])

    def test_absent_tool_stays_absent(self):
        out = self.enrich([_te_stub()])
        self.assertEqual([t['name'] for t in out], ['text_editor'])

    def test_input_never_mutated(self):
        tools = [_te_stub(), _tool('response')]
        before = copy.deepcopy(tools)
        self.enrich(tools)
        self.assertEqual(tools, before)

    def test_plugin_sets_never_shared_with_output(self):
        out = self.enrich([_te_stub()])
        out[0]['parameters']['properties']['path']['description'] = 'changed'
        self.assertEqual(PROPS['text_editor']['path']['description'], 'Absolute file path')

    def test_malformed_entries_pass_through(self):
        bad = ['x', None, {'name': 'text_editor', 'parameters': 'nope'}, {'parameters': {}}]
        out = self.enrich(bad + [_te_stub()])
        self.assertEqual(out[:4], bad)
        self.assertIn('path', out[4]['parameters']['properties'])

    def test_nothing_to_do_returns_none(self):
        self.assertIsNone(self.enrich(None))
        self.assertIsNone(self.enrich([]))
        self.assertIsNone(self.enrich([_tool('rg', {})]))


if __name__ == '__main__':
    unittest.main()
