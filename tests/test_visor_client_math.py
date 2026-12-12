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


buyer_client = _load('buyer_client')
visor_math = _load('visor_math')


def _transport(status, body, raise_exc=None):
    calls = []

    def transport(url, headers, timeout):
        calls.append((url, dict(headers)))
        if raise_exc:
            raise raise_exc
        return status, body
    transport.calls = calls
    return transport


class BuyerClientTests(unittest.TestCase):
    def test_ok_returns_payload_and_calls_allowed_host(self):
        t = _transport(200, json.dumps({'credit_balance_usdc': '1000000'}))
        outcome, payload = buyer_client.fetch_me('key', transport=t)
        self.assertEqual(outcome, buyer_client.OUTCOME_OK)
        self.assertEqual(payload['credit_balance_usdc'], '1000000')
        self.assertEqual(t.calls[0][0], 'https://api.surplusintelligence.ai/v1/buyer/me')
        self.assertEqual(t.calls[0][1]['Authorization'], 'Bearer key')

    def test_overview_passes_range(self):
        t = _transport(200, '{}')
        buyer_client.fetch_overview('key', '30d', transport=t)
        self.assertTrue(t.calls[0][0].endswith('/v1/buyer/overview?range=30d'))

    def test_invalid_range_is_refused_without_calling(self):
        t = _transport(200, '{}')
        outcome, payload = buyer_client.fetch_overview('key', '1y', transport=t)
        self.assertEqual((outcome, payload), (buyer_client.OUTCOME_REFUSED, None))
        self.assertEqual(t.calls, [])

    def test_no_key_is_refused_without_calling(self):
        t = _transport(200, '{}')
        self.assertEqual(buyer_client.fetch_me('', transport=t)[0], buyer_client.OUTCOME_REFUSED)
        self.assertEqual(t.calls, [])

    def test_disallowed_host_is_refused_without_calling(self):
        t = _transport(200, '{}')
        outcome, _ = buyer_client.fetch_me('key', base_url='https://evil.example', transport=t)
        self.assertEqual(outcome, buyer_client.OUTCOME_REFUSED)
        self.assertEqual(t.calls, [])

    def test_http_scheme_is_refused(self):
        t = _transport(200, '{}')
        self.assertEqual(buyer_client.fetch_me('key', base_url='http://api.surplusintelligence.ai', transport=t)[0], buyer_client.OUTCOME_REFUSED)

    def test_401_is_refused(self):
        self.assertEqual(buyer_client.fetch_me('key', transport=_transport(401, ''))[0], buyer_client.OUTCOME_REFUSED)

    def test_500_non_json_and_exception_are_unreachable(self):
        self.assertEqual(buyer_client.fetch_me('key', transport=_transport(503, ''))[0], buyer_client.OUTCOME_UNREACHABLE)
        self.assertEqual(buyer_client.fetch_me('key', transport=_transport(200, '<html>'))[0], buyer_client.OUTCOME_UNREACHABLE)
        self.assertEqual(buyer_client.fetch_me('key', transport=_transport(200, '[1]'))[0], buyer_client.OUTCOME_UNREACHABLE)
        outcome, payload = buyer_client.fetch_me('key', transport=_transport(0, '', raise_exc=OSError('Bearer secret at url')))
        self.assertEqual((outcome, payload), (buyer_client.OUTCOME_UNREACHABLE, None))


class MicroTests(unittest.TestCase):
    def test_micro_to_usd_accepts_int_and_decimal_string(self):
        self.assertEqual(visor_math.micro_to_usd(2030000), 2.03)
        self.assertEqual(visor_math.micro_to_usd('85170000'), 85.17)

    def test_micro_to_usd_null_and_garbage_stay_none(self):
        for v in (None, '', 'lots', True, [], {}):
            self.assertIsNone(visor_math.micro_to_usd(v), v)

    def test_balance_reads_credit_balance(self):
        self.assertEqual(visor_math.balance_usd({'credit_balance_usdc': '123456789', 'balance_usdc': '0'}), 123.456789)
        self.assertIsNone(visor_math.balance_usd({}))
        self.assertIsNone(visor_math.balance_usd(None))


class RunwayTests(unittest.TestCase):
    def test_runway_days(self):
        self.assertEqual(visor_math.runway_days(100.0, 20_000_000), 5.0)

    def test_runway_none_when_pace_missing_or_zero(self):
        self.assertIsNone(visor_math.runway_days(100.0, None))
        self.assertIsNone(visor_math.runway_days(100.0, 0))
        self.assertIsNone(visor_math.runway_days(None, 20_000_000))


class HitRateTests(unittest.TestCase):
    def test_reads_over_prompt_when_prompt_includes_everything(self):
        self.assertAlmostEqual(visor_math.hit_rate({'prompt_tokens': 1000, 'cache_read_tokens': 400, 'cache_write_tokens': 100}), 40.0)

    def test_writes_count_as_misses_and_rate_never_exceeds_100(self):
        rate = visor_math.hit_rate({'prompt_tokens': 100, 'cache_read_tokens': 100, 'cache_write_tokens': 100})
        self.assertAlmostEqual(rate, 50.0)

    def test_hit_rate_none_without_prompt_tokens(self):
        self.assertIsNone(visor_math.hit_rate({'cache_read_tokens': 5}))
        self.assertIsNone(visor_math.hit_rate({'prompt_tokens': 0, 'cache_read_tokens': 0}))
        self.assertIsNone(visor_math.hit_rate(None))

    def test_malformed_cache_counts_give_none_not_zero(self):
        # F3 (code review 5, test review BUG 1): malformed must read n/a, never 0%.
        for field in ('cache_read_tokens', 'cache_write_tokens'):
            for bad in ('garbage', True, [], {}):
                with self.subTest(field=field, value=bad):
                    measures = {'prompt_tokens': 100, 'cache_read_tokens': 40, 'cache_write_tokens': 10}
                    measures[field] = bad
                    self.assertIsNone(visor_math.hit_rate(measures))

    def test_absent_cache_counts_count_as_zero(self):
        self.assertAlmostEqual(visor_math.hit_rate({'prompt_tokens': 100, 'cache_read_tokens': 40}), 40.0)
        self.assertAlmostEqual(visor_math.hit_rate({'prompt_tokens': 100}), 0.0)
        self.assertAlmostEqual(visor_math.hit_rate({'prompt_tokens': 100, 'cache_read_tokens': None, 'cache_write_tokens': None}), 0.0)


class ModelRowsTests(unittest.TestCase):
    OVERVIEW = {
        'by_model': {'top': [
            {'group': 'gemini-4-neon', 'share_pct': 60.0, 'measures': {
                'buyer_cost_micro': 2030000, 'direct_cost_micro': 4400000, 'cache_savings_micro': 500000,
                'prompt_tokens': 1000, 'cache_read_tokens': 618, 'cache_write_tokens': 0, 'requests': 63}},
            {'group': 'claude-haiku-5.5', 'measures': {'buyer_cost_micro': None, 'prompt_tokens': 0}},
            'garbage',
            {'measures': {}},
        ]},
    }

    def test_rows_convert_units_and_keep_nulls_as_none(self):
        rows = visor_math.model_rows(self.OVERVIEW)
        self.assertEqual([r['model'] for r in rows], ['gemini-4-neon', 'claude-haiku-5.5'])
        neon = rows[0]
        self.assertEqual(neon['cost_usd'], 2.03)
        self.assertEqual(neon['saved_usd'], 2.37)
        self.assertEqual(neon['cache_saved_usd'], 0.5)
        self.assertAlmostEqual(neon['hit_rate'], 61.8)
        self.assertEqual(neon['requests'], 63)
        self.assertIsNone(rows[1]['cost_usd'])
        self.assertIsNone(rows[1]['hit_rate'])

    def test_90d_has_no_rows(self):
        self.assertIsNone(visor_math.model_rows({'by_model': None}))
        self.assertIsNone(visor_math.model_rows({}))
        self.assertIsNone(visor_math.model_rows(None))


class SummaryTests(unittest.TestCase):
    def test_summary_from_overview(self):
        overview = {
            'avg_daily_spend_micro': 20_000_000,
            'totals': {'buyer_cost_micro': 10_000_000, 'savings_micro': 9_000_000, 'cache_savings_micro': 1_000_000,
                       'prompt_tokens': 1000, 'cache_read_tokens': 413, 'cache_write_tokens': 0},
            'kpis': {'prompt_cache_hit_pct': 41.3, 'savings_pct': 47.7, 'cache_hit_pct': 0},
        }
        s = visor_math.summary(overview, 100.0)
        self.assertEqual(s['spend_usd'], 10.0)
        self.assertEqual(s['pace_usd_per_day'], 20.0)
        self.assertEqual(s['runway_days'], 5.0)
        self.assertEqual(s['saved_usd'], 9.0)
        self.assertEqual(s['savings_pct'], 47.7)
        self.assertAlmostEqual(s['hit_rate'], 41.3)
        self.assertEqual(s['surplus_hit_pct'], 41.3)

    def test_summary_of_nothing_is_all_none(self):
        s = visor_math.summary(None, None)
        self.assertTrue(all(v is None for v in s.values()), s)


if __name__ == '__main__':
    unittest.main()
