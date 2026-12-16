import ast
import importlib.util
import os
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_PLUGIN = os.path.dirname(_HERE)


def _find_a0_root():
    """Agent Zero root for the source check: NEON_A0_ROOT, the install location, or /a0."""
    override = os.environ.get('NEON_A0_ROOT')
    if override:
        return os.path.abspath(override)
    installed = os.path.abspath(os.path.join(_PLUGIN, '..', '..', '..'))
    if os.path.isdir(os.path.join(installed, 'tools')):
        return installed
    return '/a0' if os.path.isdir('/a0/tools') else installed


_A0 = _find_a0_root()
_PATH = os.path.join(_PLUGIN, 'helpers', 'schemas.py')
_spec = importlib.util.spec_from_file_location('neon_schemas', _PATH)
schemas = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(schemas)

IN_SCOPE = {'text_editor', 'parallel', 'browser', 'scheduler', 'office_artifact', 'response'}
JSON_TYPES = {'string', 'integer', 'number', 'boolean', 'array', 'object'}

# Source files whose argument names and string literals define what each tool reads.
SOURCES = {
    'text_editor': ['plugins/_text_editor/tools/text_editor.py'],
    'parallel': ['tools/parallel.py', 'helpers/parallel_tools.py'],
    'browser': ['plugins/_browser/tools/browser.py'],
    'scheduler': ['plugins/_scheduler/tools/scheduler.py'],
    'office_artifact': ['plugins/_office/tools/office_artifact.py'],
    'response': ['tools/response.py'],
}


def _names_read(tool):
    """Argument names and exact string constants found in the tool's source."""
    names, found = set(), False
    for rel in SOURCES[tool]:
        path = os.path.join(_A0, rel)
        if not os.path.exists(path):
            continue
        found = True
        with open(path, encoding='utf-8') as f:
            tree = ast.parse(f.read())
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                a = node.args
                names.update(x.arg for x in a.args + a.kwonlyargs)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                names.add(node.value)
    return names if found else None


def _check_type(testcase, where, prop):
    testcase.assertIsInstance(prop, dict, where)
    testcase.assertIn(prop.get('type'), JSON_TYPES, where)
    if prop['type'] == 'array':
        testcase.assertIn('items', prop, where)
        _check_type(testcase, where + '.items', prop['items'])
    if prop['type'] == 'object' and 'properties' in prop:
        for k, v in prop['properties'].items():
            _check_type(testcase, where + '.' + k, v)


class PropertySetShapeTests(unittest.TestCase):
    def test_covers_exactly_the_in_scope_tools(self):
        self.assertEqual(set(schemas.TOOL_PROPERTIES), IN_SCOPE)

    def test_never_supplies_action(self):
        # The policy owns the action enum; the plugin must never override it.
        for tool, props in schemas.TOOL_PROPERTIES.items():
            self.assertNotIn('action', props, tool)

    def test_every_property_is_valid_json_schema(self):
        for tool, props in schemas.TOOL_PROPERTIES.items():
            self.assertTrue(props, tool)
            for name, prop in props.items():
                _check_type(self, tool + '.' + name, prop)

    def test_required_fields(self):
        self.assertEqual(schemas.TOOL_REQUIRED['text_editor'], ['action', 'path'])
        self.assertEqual(schemas.TOOL_REQUIRED['response'], ['text'])
        for tool in IN_SCOPE - {'text_editor', 'response'}:
            self.assertEqual(schemas.TOOL_REQUIRED.get(tool, []), [], tool)

    def test_required_names_are_declared_or_action(self):
        for tool, req in schemas.TOOL_REQUIRED.items():
            for name in req:
                self.assertTrue(name == 'action' or name in schemas.TOOL_PROPERTIES[tool], tool + '.' + name)

    def test_parallel_tool_calls_items_require_name_and_args(self):
        items = schemas.TOOL_PROPERTIES['parallel']['tool_calls']['items']
        self.assertEqual(sorted(items.get('required', [])), ['tool_args', 'tool_name'])

    def test_core_write_arguments_present(self):
        te = schemas.TOOL_PROPERTIES['text_editor']
        for name in ('path', 'content', 'old_text', 'new_text', 'patch_text', 'edits', 'line_from', 'line_to'):
            self.assertIn(name, te)
        self.assertIn('tool_calls', schemas.TOOL_PROPERTIES['parallel'])
        self.assertIn('text', schemas.TOOL_PROPERTIES['response'])
    def test_scheduler_omits_arguments_with_conflicting_types(self):
        # scheduler reads `state` as a list in list_tasks but as one string in
        # update_task (TaskState(str(state))). Declaring either type breaks the
        # other action, so it must stay undeclared, like office_artifact cells/rows.
        self.assertNotIn('state', schemas.TOOL_PROPERTIES['scheduler'])



class PropertySetSourceTests(unittest.TestCase):
    """Every declared property must be an argument the real tool reads."""

    def test_properties_match_tool_source(self):
        checked = 0
        for tool, props in schemas.TOOL_PROPERTIES.items():
            read = _names_read(tool)
            if read is None:
                continue  # Agent Zero source not present (public repo checkout)
            checked += 1
            missing = sorted(set(props) - read)
            self.assertEqual(missing, [], tool + ' declares arguments its source never reads')
        if checked == 0:
            self.skipTest('Agent Zero source not found')


if __name__ == '__main__':
    unittest.main()
