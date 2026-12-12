import importlib.util
import json
import os
import tempfile
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_HELPERS = os.path.join(os.path.dirname(_HERE), 'helpers')


def _load(name):
    spec = importlib.util.spec_from_file_location('neon_' + name, os.path.join(_HELPERS, name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


visor_state = _load('visor_state')
visor_store = _load('visor_store')

DATA = {'balance_usd': 50.0, 'summary': {}, 'rows': []}
GREEN, RED = 100.0, 25.0


def _eval(outcome='ok', data=DATA, last=None, key=True, dep=True, now=1000.0):
    return visor_state.evaluate(outcome, data, last, key_present=key, dependency_ok=dep,
                                now=now, green=GREEN, red=RED)


class ClassifyTests(unittest.TestCase):
    def test_colour_bands(self):
        self.assertEqual(visor_state.classify(100.0, GREEN, RED), 'green')
        self.assertEqual(visor_state.classify(150.0, GREEN, RED), 'green')
        self.assertEqual(visor_state.classify(99.99, GREEN, RED), 'yellow')
        self.assertEqual(visor_state.classify(25.0, GREEN, RED), 'yellow')
        self.assertEqual(visor_state.classify(24.99, GREEN, RED), 'red')

    def test_unknown_balance_has_no_colour(self):
        self.assertIsNone(visor_state.classify(None, GREEN, RED))


class EvaluateTests(unittest.TestCase):
    def test_contract_keys_always_present(self):
        for r in (_eval(), _eval(dep=False), _eval(key=False), _eval('refused'), _eval('unreachable')):
            self.assertEqual(set(r), {'state', 'colour', 'message', 'data', 'as_of', 'stale'})

    def test_no_dependency_wins(self):
        r = _eval(dep=False, key=False)
        self.assertEqual(r['state'], 'no_dependency')
        self.assertIsNone(r['data'])

    def test_no_key(self):
        self.assertEqual(_eval(key=False)['state'], 'no_key')

    def test_ok_yellow(self):
        r = _eval()
        self.assertEqual((r['state'], r['colour'], r['as_of'], r['stale']), ('ok', 'yellow', 1000.0, False))
        self.assertEqual(r['data'], DATA)

    def test_low_below_red(self):
        r = _eval(data={'balance_usd': 10.0})
        self.assertEqual((r['state'], r['colour']), ('low', 'red'))

    def test_ok_with_unknown_balance_is_ok_without_colour(self):
        r = _eval(data={'balance_usd': None})
        self.assertEqual((r['state'], r['colour']), ('ok', None))

    def test_refused_without_history_is_auth(self):
        r = _eval('refused', data=None)
        self.assertEqual(r['state'], 'auth')
        self.assertIsNone(r['data'])

    def test_refused_with_history_is_stale_with_last_known(self):
        last = {'data': {'balance_usd': 200.0}, 'as_of': 500.0}
        r = _eval('refused', data=None, last=last)
        self.assertEqual((r['state'], r['stale'], r['as_of'], r['colour']), ('stale', True, 500.0, 'green'))
        self.assertEqual(r['data'], last['data'])

    def test_unreachable_shows_last_known(self):
        last = {'data': {'balance_usd': 10.0}, 'as_of': 400.0}
        r = _eval('unreachable', data=None, last=last)
        self.assertEqual((r['state'], r['stale'], r['data']), ('stale', True, last['data']))

    def test_unreachable_without_history(self):
        r = _eval('unreachable', data=None)
        self.assertEqual((r['state'], r['data'], r['as_of']), ('stale', None, None))

    def test_unknown_outcome_treated_as_unreachable(self):
        self.assertEqual(_eval('weird', data=None)['state'], 'stale')

    def test_messages_are_fixed_strings(self):
        allowed = set(visor_state.MESSAGES.values())
        for r in (_eval(), _eval(dep=False), _eval(key=False), _eval('refused', data=None),
                  _eval('unreachable', data=None), _eval(data={'balance_usd': 1.0})):
            self.assertIn(r['message'], allowed)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, 'state.json')

    def tearDown(self):
        self.dir.cleanup()

    def test_missing_file_gives_empty_state(self):
        self.assertEqual(visor_store.load_state(self.path), {'ranges': {}})
        self.assertIsNone(visor_store.last_for(visor_store.load_state(self.path), '7d'))

    def test_round_trip_per_range(self):
        self.assertTrue(visor_store.record_success(self.path, '7d', DATA, 1000.0))
        self.assertTrue(visor_store.record_success(self.path, '30d', {'balance_usd': 1.0}, 1100.0))
        state = visor_store.load_state(self.path)
        self.assertEqual(visor_store.last_for(state, '7d'), {'data': DATA, 'as_of': 1000.0})
        self.assertEqual(visor_store.last_for(state, '30d')['as_of'], 1100.0)

    def test_garbage_files_degrade(self):
        for content in ('', 'not json', '[1,2]', '{"ranges": 5}'):
            with open(self.path, 'w') as f:
                f.write(content)
            self.assertEqual(visor_store.load_state(self.path), {'ranges': {}}, content)

    def test_bad_snapshot_entries_are_ignored(self):
        with open(self.path, 'w') as f:
            json.dump({'ranges': {'7d': 'x', '30d': {'data': 1, 'as_of': 'y'}}}, f)
        state = visor_store.load_state(self.path)
        self.assertIsNone(visor_store.last_for(state, '7d'))
        self.assertIsNone(visor_store.last_for(state, '30d'))

    def test_unwritable_path_returns_false(self):
        self.assertFalse(visor_store.record_success(self.dir.name, '7d', DATA, 1.0))

    def test_invalid_range_not_recorded(self):
        self.assertFalse(visor_store.record_success(self.path, '1y', DATA, 1.0))
        self.assertFalse(os.path.exists(self.path))

    def test_no_temp_files_left(self):
        visor_store.record_success(self.path, '7d', DATA, 1.0)
        self.assertEqual(os.listdir(self.dir.name), ['state.json'])

    def test_failed_replace_leaves_no_temp_file_and_original_intact(self):
        # Test review item 15: cleanup on the failure path, not only on success.
        self.assertTrue(visor_store.record_success(self.path, '7d', DATA, 1.0))
        with open(self.path, 'rb') as f:
            original = f.read()
        with mock.patch.object(visor_store.os, 'replace', side_effect=OSError('disk full')):
            self.assertFalse(visor_store.record_success(self.path, '30d', {'balance_usd': 2.0}, 2.0))
        self.assertEqual(os.listdir(self.dir.name), ['state.json'])
        with open(self.path, 'rb') as f:
            self.assertEqual(f.read(), original)


if __name__ == '__main__':
    unittest.main()
