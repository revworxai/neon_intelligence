"""Static contract checks (test review item 13). File reads only; no imports of plugin code."""
import os
import re
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {'__pycache__', 'data', 'tests', '.git'}


def _read(rel):
    with open(os.path.join(PLUGIN, rel), encoding='utf-8') as f:
        return f.read()


def _source_files(exts):
    for root, dirs, files in os.walk(PLUGIN):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if name.endswith(exts):
                yield os.path.join(root, name)


def _top_level_keys(yaml_text):
    return set(re.findall(r'^([A-Za-z_][A-Za-z0-9_]*):', yaml_text, re.M))


class ManifestTests(unittest.TestCase):
    def test_no_provider_override_file(self):
        # The plugin must not register or override model providers.
        self.assertFalse(os.path.exists(os.path.join(PLUGIN, 'conf', 'model_providers.yaml')))

    def test_admin_key_never_referenced_in_code(self):
        for path in _source_files(('.py', '.js', '.html')):
            with self.subTest(file=os.path.relpath(path, PLUGIN)):
                with open(path, encoding='utf-8') as f:
                    self.assertNotIn('SURPLUS_ADMIN_KEY', f.read())

    def test_manifest_name_matches_directory(self):
        match = re.search(r'^name:\s*(\S+)', _read('plugin.yaml'), re.M)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), os.path.basename(PLUGIN))

    def test_every_config_key_in_pane_is_declared(self):
        declared = _top_level_keys(_read('default_config.yaml'))
        used = set(re.findall(r'config\.([A-Za-z_][A-Za-z0-9_]*)', _read('webui/config.html'))) - {'json'}
        self.assertTrue(used)
        for key in sorted(used):
            with self.subTest(key=key):
                self.assertIn(key, declared)

    def test_every_store_member_in_pane_is_defined(self):
        store = _read('webui/neon-settings-store.js')
        used = set(re.findall(r'neonSettings\.([A-Za-z_][A-Za-z0-9_]*)', _read('webui/config.html')))
        self.assertTrue(used)
        for member in sorted(used):
            with self.subTest(member=member):
                pattern = r'(^|\s)(async\s+|get\s+)?' + re.escape(member) + r'\s*(:|\()'
                self.assertRegex(store, re.compile(pattern, re.M))


if __name__ == '__main__':
    unittest.main()
