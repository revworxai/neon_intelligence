import importlib.util
import os
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_HELPERS = os.path.join(os.path.dirname(_HERE), 'helpers')


def _load(name):
    spec = importlib.util.spec_from_file_location('neon_' + name, os.path.join(_HELPERS, name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


visor_service = _load('visor_service')

ME = {'credit_balance_usdc': '150000000'}
OV_7D = {
    'avg_daily_spend_micro': 30_000_000,
    'totals': {'buyer_cost_micro': 10_000_000, 'prompt_tokens': 100, 'cache_read_tokens': 40},
    'kpis': {'prompt_cache_hit_pct': 40.0},
    'by_model': {'top': [{'group': 'gemini-4-neon', 'measures': {'buyer_cost_micro': 1_000_000}}]},
}
OV_90D = dict(OV_7D, by_model=None)

CONTRACT = {'ok', 'enabled', 'range', 'ranges', 'refresh_seconds', 'thresholds', 'per_model_note',
            'state', 'colour', 'message', 'data', 'as_of', 'stale'}


class FakeClient:
    OUTCOME_OK = 'ok'
    OUTCOME_REFUSED = 'refused'
    OUTCOME_UNREACHABLE = 'unreachable'

    def __init__(self, me=('ok', ME), overview=None):
        self.me = me
        self.overview = overview or {'7d': ('ok', OV_7D), '30d': ('ok', OV_7D), '90d': ('ok', OV_90D)}
        self.calls = []

    def fetch_me(self, api_key):
        self.calls.append(('me', api_key))
        return self.me

    def fetch_overview(self, api_key, range_):
        self.calls.append(('overview', range_))
        return self.overview[range_]


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, 'visor_state.json')

    def tearDown(self):
        self.dir.cleanup()

    def build(self, client=None, config=None, key='k', dep=True, range_=None, now=1000.0):
        client = client or FakeClient()
        cfg = {'visor_enabled': True}
        cfg.update(config or {})
        r = visor_service.build_response(client, cfg, key, dep, self.path, now, range_)
        return r, client

    def test_disabled_makes_zero_calls(self):
        for value in (False, None, 'true', 1):
            with self.subTest(visor_enabled=value):
                r, client = self.build(config={'visor_enabled': value})
                self.assertEqual(client.calls, [])
                self.assertFalse(r['enabled'])
                self.assertEqual(set(r), CONTRACT)

    def test_no_key_and_no_dependency_make_zero_calls(self):
        r, client = self.build(key='')
        self.assertEqual((r['state'], client.calls), ('no_key', []))
        r, client = self.build(dep=False)
        self.assertEqual((r['state'], client.calls), ('no_dependency', []))

    def test_ok_response_contract_and_values(self):
        r, client = self.build()
        self.assertEqual(set(r), CONTRACT)
        self.assertEqual((r['state'], r['colour'], r['range']), ('ok', 'green', '7d'))
        self.assertEqual(r['data']['balance_usd'], 150.0)
        self.assertEqual(r['data']['summary']['runway_days'], 5.0)
        self.assertEqual(r['data']['rows'][0]['model'], 'gemini-4-neon')
        self.assertIsNone(r['per_model_note'])
        self.assertEqual(client.calls, [('me', 'k'), ('overview', '7d')])

    def test_key_never_in_response(self):
        r, _ = self.build(key='inf_SECRETVALUE')
        self.assertNotIn('inf_SECRETVALUE', repr(r))

    def test_90d_has_note_and_no_rows(self):
        r, _ = self.build(range_='90d')
        self.assertIsNone(r['data']['rows'])
        self.assertEqual(r['per_model_note'], visor_service.NOTE_NO_PER_MODEL)

    def test_90d_note_follows_range_not_rows(self):
        # F4 (test review BUG 3): the 90-day note is about the range, not row absence.
        cases = {
            'empty_top': dict(OV_7D, by_model={'top': []}),
            'by_model_absent': {k: v for k, v in OV_7D.items() if k != 'by_model'},
        }
        for name, ov in cases.items():
            with self.subTest(case=name):
                client = FakeClient(overview={'7d': ('ok', OV_7D), '30d': ('ok', OV_7D), '90d': ('ok', ov)})
                r, _ = self.build(client=client, range_='90d')
                self.assertEqual(r['per_model_note'], visor_service.NOTE_NO_PER_MODEL)

    def test_7d_with_malformed_rows_has_no_90d_note(self):
        bad = dict(OV_7D, by_model={'top': 'x'})
        client = FakeClient(overview={'7d': ('ok', bad), '30d': ('ok', OV_7D), '90d': ('ok', OV_90D)})
        r, _ = self.build(client=client, range_='7d')
        self.assertIsNone(r['per_model_note'])

    def test_invalid_range_falls_back_to_default(self):
        r, client = self.build(config={'default_range': '30d'}, range_='1y')
        self.assertEqual(r['range'], '30d')
        r, _ = self.build(config={'default_range': 'junk'})
        self.assertEqual(r['range'], '7d')

    def test_thresholds_validated_red_below_green(self):
        r, _ = self.build(config={'threshold_green_usd': 200, 'threshold_red_usd': 160})
        self.assertEqual((r['thresholds'], r['colour']), ({'green': 200.0, 'red': 160.0}, 'red'))
        self.assertEqual(r['state'], 'low')
        for bad in ({'threshold_green_usd': 10, 'threshold_red_usd': 20},
                    {'threshold_green_usd': 'x', 'threshold_red_usd': 5},
                    {'threshold_green_usd': -1, 'threshold_red_usd': 5}):
            with self.subTest(config=bad):
                r, _ = self.build(config=bad)
                self.assertEqual(r['thresholds'], {'green': 100.0, 'red': 25.0})

    def test_refresh_seconds_clamped(self):
        self.assertEqual(self.build(config={'refresh_interval_seconds': 1})[0]['refresh_seconds'], 30)
        self.assertEqual(self.build(config={'refresh_interval_seconds': 99999})[0]['refresh_seconds'], 3600)
        self.assertEqual(self.build(config={'refresh_interval_seconds': 'x'})[0]['refresh_seconds'], 300)

    def test_failure_never_overwrites_history(self):
        self.build(now=1000.0)
        with open(self.path, 'rb') as f:
            saved = f.read()
        r, _ = self.build(client=FakeClient(me=('unreachable', None)), now=2000.0)
        with open(self.path, 'rb') as f:
            self.assertEqual(f.read(), saved)
        self.assertEqual((r['state'], r['stale'], r['as_of']), ('stale', True, 1000.0))
        self.assertEqual(r['data']['balance_usd'], 150.0)
        r, _ = self.build(client=FakeClient(overview={'7d': ('refused', None)}), now=3000.0)
        self.assertEqual((r['state'], r['as_of']), ('stale', 1000.0))

    def test_refused_without_history_is_auth(self):
        r, _ = self.build(client=FakeClient(me=('refused', None)))
        self.assertEqual(r['state'], 'auth')

    def test_overview_skipped_when_me_refused(self):
        _, client = self.build(client=FakeClient(me=('refused', None)))
        self.assertEqual(client.calls, [('me', 'k')])


class CacheFloorTests(unittest.TestCase):
    def test_entry_inside_floor_is_served_and_expires_at_floor(self):
        # should_poll has no force input; force through the handler is covered in
        # test_visor_api.py (test_force_within_cache_floor_returns_cached_object).
        entry = {'at': 1000.0, 'fingerprint': ('a',)}
        self.assertFalse(visor_service.should_poll(entry, 1010.0, 45, ('a',)))
        self.assertTrue(visor_service.should_poll(entry, 1045.0, 45, ('a',)))

    def test_config_change_or_empty_cache_polls(self):
        self.assertTrue(visor_service.should_poll(None, 1.0, 45, ('a',)))
        self.assertTrue(visor_service.should_poll({'at': 1000.0, 'fingerprint': ('a',)}, 1001.0, 45, ('b',)))

    def test_cache_seconds_clamped(self):
        self.assertEqual(visor_service.cache_seconds({'cache_seconds': 0}), 5.0)
        self.assertEqual(visor_service.cache_seconds({'cache_seconds': 10_000}), 600.0)
        self.assertEqual(visor_service.cache_seconds({}), 45.0)
        self.assertEqual(visor_service.cache_seconds({'cache_seconds': 'x'}), 45.0)


if __name__ == '__main__':
    unittest.main()
