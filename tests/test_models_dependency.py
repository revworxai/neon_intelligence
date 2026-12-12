import importlib.util
import json
import os
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_HELPERS = os.path.join(os.path.dirname(_HERE), 'helpers')


def _load(name):
    spec = importlib.util.spec_from_file_location('neon_' + name, os.path.join(_HELPERS, name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


models_client = _load('models_client')
dependency = _load('dependency')

PAYLOAD = {
    'object': 'list',
    'data': [
        {'id': 'gemini-4-neon', 'reasoning': {'mandatory': True, 'supported_efforts': ['xhigh', 'high', 'medium', 'low'], 'default_effort': 'medium'}},
        {'id': 'gemini-4-carbon', 'reasoning': {'supported_efforts': ['high', 'medium', 'low'], 'default_effort': 'medium'}},
        {'id': 'plain-model'},
        {'no_id': True},
        'garbage',
    ],
}


def _transport(status, body):
    calls = []

    def transport(url, headers, timeout):
        calls.append((url, dict(headers)))
        return status, body
    transport.calls = calls
    return transport


class ParseCatalogTests(unittest.TestCase):
    def test_extracts_efforts_per_model(self):
        catalog = models_client.parse_catalog(PAYLOAD)
        self.assertEqual(catalog['gemini-4-neon'], {'supported_efforts': ['xhigh', 'high', 'medium', 'low'], 'default_effort': 'medium'})
        self.assertEqual(catalog['gemini-4-carbon']['default_effort'], 'medium')

    def test_model_without_reasoning_has_empty_efforts(self):
        catalog = models_client.parse_catalog(PAYLOAD)
        self.assertEqual(catalog['plain-model'], {'supported_efforts': [], 'default_effort': None})

    def test_skips_malformed_rows(self):
        self.assertEqual(sorted(models_client.parse_catalog(PAYLOAD)), ['gemini-4-carbon', 'gemini-4-neon', 'plain-model'])

    def test_non_dict_payload_is_empty(self):
        self.assertEqual(models_client.parse_catalog(None), {})
        self.assertEqual(models_client.parse_catalog([1, 2]), {})


class FetchCatalogTests(unittest.TestCase):
    def test_ok_sends_bearer_to_models_endpoint(self):
        t = _transport(200, json.dumps(PAYLOAD))
        outcome, catalog = models_client.fetch_catalog('inf_test', transport=t)
        self.assertEqual(outcome, 'ok')
        self.assertIn('gemini-4-neon', catalog)
        url, headers = t.calls[0]
        self.assertEqual(url, 'https://api.surplusintelligence.ai/v1/models')
        self.assertEqual(headers['Authorization'], 'Bearer inf_test')

    def test_no_key_makes_no_call(self):
        t = _transport(200, '{}')
        self.assertEqual(models_client.fetch_catalog('', transport=t), ('refused', {}))
        self.assertEqual(t.calls, [])

    def test_unapproved_host_makes_no_call(self):
        t = _transport(200, '{}')
        self.assertEqual(models_client.fetch_catalog('inf_test', base_url='https://evil.example', transport=t), ('refused', {}))
        self.assertEqual(t.calls, [])

    def test_http_base_is_refused(self):
        t = _transport(200, '{}')
        self.assertEqual(models_client.fetch_catalog('inf_test', base_url='http://api.surplusintelligence.ai', transport=t), ('refused', {}))
        self.assertEqual(t.calls, [])

    def test_4xx_is_refused(self):
        self.assertEqual(models_client.fetch_catalog('inf_test', transport=_transport(401, '{}')), ('refused', {}))

    def test_5xx_is_unreachable(self):
        self.assertEqual(models_client.fetch_catalog('inf_test', transport=_transport(502, 'x')), ('unreachable', {}))

    def test_non_json_is_unreachable(self):
        self.assertEqual(models_client.fetch_catalog('inf_test', transport=_transport(200, '<html>')), ('unreachable', {}))

    def test_transport_exception_is_unreachable(self):
        def boom(url, headers, timeout):
            raise OSError('secret inf_test in message')
        self.assertEqual(models_client.fetch_catalog('inf_test', transport=boom), ('unreachable', {}))


class DependencyTests(unittest.TestCase):
    def test_enabled(self):
        state = dependency.check(find_dir=lambda n: '/a0/usr/plugins/' + n, enabled=lambda: ['surplus_intelligence'])
        self.assertEqual(state, 'ok')

    def test_missing(self):
        self.assertEqual(dependency.check(find_dir=lambda n: None, enabled=lambda: []), 'missing')

    def test_installed_but_disabled(self):
        self.assertEqual(dependency.check(find_dir=lambda n: '/x', enabled=lambda: ['other']), 'disabled')

    def test_lookup_error_reports_unknown(self):
        def boom():
            raise RuntimeError('x')
        self.assertEqual(dependency.check(find_dir=lambda n: '/x', enabled=boom), 'unknown')

    def test_message_for_every_state(self):
        for state in ('missing', 'disabled', 'unknown'):
            self.assertTrue(dependency.message(state))
        self.assertEqual(dependency.message('ok'), '')


if __name__ == '__main__':
    unittest.main()
